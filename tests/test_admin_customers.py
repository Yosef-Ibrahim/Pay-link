"""The customers screen of the operations console."""

from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

from sqlalchemy import select

import paylink.models  # noqa: F401  (registers every table)
from paylink.audit import AuditRecord
from paylink.modules.accounts_wallet.models import CustomerRecord, WalletRecord
from paylink.modules.accounts_wallet.service import WalletService
from paylink.modules.biller_catalog.models import (
    BillerRecord,
    BillerServiceRecord,
    RequiredInputRecord,
)
from paylink.modules.payment_processing.models import PaymentRecord

ADMIN_TOKEN = "test-admin-token"


def _admin() -> dict[str, str]:
    return {"X-Admin-Token": ADMIN_TOKEN}


def _seed_catalog(session) -> BillerServiceRecord:
    biller = BillerRecord(name="ElectroCo", adapter_key="electroco", active=True)
    service = BillerServiceRecord(
        name="Electricity",
        minimum_amount=Decimal("5.00"),
        maximum_amount=Decimal("10000.00"),
        active=True,
        required_inputs=[RequiredInputRecord(field_name="meter_number", data_type="string")],
    )
    biller.services.append(service)
    session.add(biller)
    session.commit()
    return service


def _seed_customer(
    session, *, level: str = "basic", status: str = "active", top_up: str | None = None
) -> CustomerRecord:
    customer = CustomerRecord(verification_level=level, status=status)
    session.add(customer)
    session.flush()
    if top_up is not None:
        wallet = WalletService(session).open_wallet(owner_type="customer", owner_id=customer.id)
        WalletService(session).top_up(wallet.id, Decimal(top_up))
    session.commit()
    return customer


def _seed_payment(
    session,
    service: BillerServiceRecord,
    customer: CustomerRecord,
    *,
    reference: str,
    state: str = "completed",
    amount: str = "100.00",
    fee: str = "2.50",
) -> PaymentRecord:
    payment = PaymentRecord(
        customer_id=customer.id,
        service_id=service.id,
        reference=reference,
        amount=Decimal(amount),
        fee=Decimal(fee),
        state=state,
        biller_key="electroco",
        created_at=datetime.now(UTC),
    )
    session.add(payment)
    session.commit()
    return payment


def test_customer_routes_are_closed_without_the_admin_token(
    console_api: SimpleNamespace,
) -> None:
    client = console_api.client
    unknown = uuid4()

    assert client.get("/admin/customers").status_code == 401
    assert client.post("/admin/customers", json={}).status_code == 401
    assert client.get(f"/admin/customers/{unknown}").status_code == 401
    assert client.post(f"/admin/customers/{unknown}/verification").status_code == 401
    assert client.post(f"/admin/customers/{unknown}/wallets").status_code == 401
    assert (
        client.post(f"/admin/customers/{unknown}/block", json={"blocked": True}).status_code == 401
    )


def test_customers_page_lists_balances_and_payment_counts(console_api: SimpleNamespace) -> None:
    with console_api.factory() as session:
        service = _seed_catalog(session)
        funded = _seed_customer(session, top_up="200.00")
        _seed_payment(session, service, funded, reference="PL-CUST-A", amount="100.00")
        empty = _seed_customer(session, level="verified")

    response = console_api.client.get("/admin/customers", headers=_admin())

    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 2
    assert payload["by_status"] == {"active": 2}
    assert payload["by_verification"] == {"basic": 1, "verified": 1}

    rows = {row["id"]: row for row in payload["items"]}
    funded_row = rows[str(funded.id)]
    assert funded_row["wallet_id"] is not None
    assert Decimal(funded_row["wallet_total"]) == Decimal("200.00")
    assert Decimal(funded_row["wallet_available"]) == Decimal("200.00")
    assert funded_row["payments_count"] == 1
    assert Decimal(funded_row["payments_total"]) == Decimal("100.00")

    empty_row = rows[str(empty.id)]
    assert empty_row["wallet_id"] is None
    assert Decimal(empty_row["wallet_available"]) == Decimal("0.00")
    assert empty_row["payments_count"] == 0
    assert empty_row["verification_level"] == "verified"

    paged = console_api.client.get(
        "/admin/customers", params={"limit": 1, "offset": 1}, headers=_admin()
    ).json()
    assert paged["total"] == 2
    assert len(paged["items"]) == 1


def test_customers_page_searches_by_id_and_filters(console_api: SimpleNamespace) -> None:
    with console_api.factory() as session:
        first = _seed_customer(session)
        second = _seed_customer(session, level="verified", status="blocked")

    by_prefix = console_api.client.get(
        "/admin/customers", params={"query": str(first.id)[:8]}, headers=_admin()
    ).json()
    assert [row["id"] for row in by_prefix["items"]] == [str(first.id)]

    with_dashes = console_api.client.get(
        "/admin/customers", params={"query": str(second.id)}, headers=_admin()
    ).json()
    assert [row["id"] for row in with_dashes["items"]] == [str(second.id)]

    no_match = console_api.client.get(
        "/admin/customers", params={"query": "zzz"}, headers=_admin()
    ).json()
    assert no_match["total"] == 0
    assert no_match["items"] == []

    blocked = console_api.client.get(
        "/admin/customers", params={"status": "blocked"}, headers=_admin()
    ).json()
    assert [row["id"] for row in blocked["items"]] == [str(second.id)]
    assert blocked["by_status"] == {"blocked": 1}

    verified = console_api.client.get(
        "/admin/customers", params={"verification": "verified"}, headers=_admin()
    ).json()
    assert [row["id"] for row in verified["items"]] == [str(second.id)]

    rejected = console_api.client.get(
        "/admin/customers", params={"status": "deleted"}, headers=_admin()
    )
    assert rejected.status_code == 422


def test_create_customer_from_the_console(console_api: SimpleNamespace) -> None:
    created = console_api.client.post(
        "/admin/customers", headers=_admin(), json={"verification_level": "verified"}
    )

    assert created.status_code == 201
    payload = created.json()
    assert payload["verification_level"] == "verified"
    assert payload["status"] == "active"
    assert payload["blocked_until"] is None

    with console_api.factory() as session:
        audit = session.scalars(
            select(AuditRecord).where(AuditRecord.reason.like("Customer created%"))
        ).all()
        assert len(audit) == 1
        assert audit[0].actor == "admin"

    listed = console_api.client.get("/admin/customers", headers=_admin()).json()
    assert listed["total"] == 1
    assert listed["items"][0]["id"] == payload["id"]

    invalid = console_api.client.post(
        "/admin/customers", headers=_admin(), json={"verification_level": "gold"}
    )
    assert invalid.status_code == 422


def test_customer_detail_shows_wallets_payments_and_events(console_api: SimpleNamespace) -> None:
    with console_api.factory() as session:
        service = _seed_catalog(session)
        customer = _seed_customer(session, top_up="500.00")
        _seed_payment(session, service, customer, reference="PL-DETAIL", amount="120.00")
        _seed_payment(
            session, service, customer, reference="PL-DETAIL-2", state="failed", amount="30.00"
        )

    response = console_api.client.get(f"/admin/customers/{customer.id}", headers=_admin())

    assert response.status_code == 200
    payload = response.json()
    assert payload["id"] == str(customer.id)
    assert payload["verification_level"] == "basic"
    assert payload["status"] == "active"

    assert len(payload["wallets"]) == 1
    wallet = payload["wallets"][0]
    assert Decimal(wallet["available"]) == Decimal("500.00")
    assert wallet["open_holds"] == 0
    assert Decimal(wallet["open_hold_amount"]) == Decimal("0.00")

    assert payload["payments_total"] == 2
    assert {row["reference"] for row in payload["payments"]} == {"PL-DETAIL", "PL-DETAIL-2"}
    assert payload["payments"][0]["biller_name"] == "ElectroCo"
    assert payload["payments"][0]["service_name"] == "Electricity"
    assert Decimal(payload["billed_total"]) == Decimal("150.00")
    assert Decimal(payload["fee_total"]) == Decimal("5.00")
    assert payload["by_state"] == {"completed": 1, "failed": 1}

    reasons = [event["reason"] for event in payload["events"]]
    assert any(reason.startswith("Wallet top-up") for reason in reasons)

    missing = console_api.client.get(f"/admin/customers/{uuid4()}", headers=_admin())
    assert missing.status_code == 404


def test_customer_can_be_blocked_and_unblocked(console_api: SimpleNamespace) -> None:
    with console_api.factory() as session:
        customer = _seed_customer(session)

    blocked = console_api.client.post(
        f"/admin/customers/{customer.id}/block", headers=_admin(), json={"blocked": True}
    )
    assert blocked.status_code == 200
    assert blocked.json()["status"] == "blocked"

    listed = console_api.client.get(
        "/admin/customers", params={"status": "blocked"}, headers=_admin()
    ).json()
    assert [row["id"] for row in listed["items"]] == [str(customer.id)]

    unblocked = console_api.client.post(
        f"/admin/customers/{customer.id}/block", headers=_admin(), json={"blocked": False}
    )
    assert unblocked.status_code == 200
    assert unblocked.json()["status"] == "active"

    detail = console_api.client.get(f"/admin/customers/{customer.id}", headers=_admin()).json()
    assert detail["status"] == "active"
    assert detail["blocked_until"] is None

    with console_api.factory() as session:
        reasons = session.scalars(
            select(AuditRecord.reason).where(
                AuditRecord.reason.in_(["Account blocked", "Account unblocked"])
            )
        ).all()
        assert sorted(reasons) == ["Account blocked", "Account unblocked"]


def test_customer_verification_can_be_upgraded(console_api: SimpleNamespace) -> None:
    with console_api.factory() as session:
        customer = _seed_customer(session)

    upgraded = console_api.client.post(
        f"/admin/customers/{customer.id}/verification", headers=_admin()
    )
    assert upgraded.status_code == 200
    assert upgraded.json()["verification_level"] == "verified"

    again = console_api.client.post(
        f"/admin/customers/{customer.id}/verification", headers=_admin()
    )
    assert again.status_code == 200
    assert again.json()["verification_level"] == "verified"

    with console_api.factory() as session:
        upgrades = session.scalars(
            select(AuditRecord).where(AuditRecord.reason == "Verification upgraded to verified")
        ).all()
        assert len(upgrades) == 1

    assert (
        console_api.client.post(
            f"/admin/customers/{uuid4()}/verification", headers=_admin()
        ).status_code
        == 404
    )


def test_wallet_can_be_opened_from_the_console(console_api: SimpleNamespace) -> None:
    with console_api.factory() as session:
        customer = _seed_customer(session)

    opened = console_api.client.post(f"/admin/customers/{customer.id}/wallets", headers=_admin())

    assert opened.status_code == 201
    payload = opened.json()
    assert Decimal(payload["total"]) == Decimal("0.00")
    assert payload["currency"] == "EGP"

    again = console_api.client.post(f"/admin/customers/{customer.id}/wallets", headers=_admin())
    assert again.status_code == 201
    assert again.json()["id"] == payload["id"]

    with console_api.factory() as session:
        wallets = session.scalars(
            select(WalletRecord).where(WalletRecord.owner_id == customer.id)
        ).all()
        assert len(wallets) == 1

    assert (
        console_api.client.post(f"/admin/customers/{uuid4()}/wallets", headers=_admin()).status_code
        == 404
    )
