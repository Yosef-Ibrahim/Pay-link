"""The admin console routes behind the operations dashboard (frontend/)."""

from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.orm import Session

import paylink.models  # noqa: F401  (registers every table)
from paylink.config import get_config
from paylink.modules.accounts_wallet.models import CustomerRecord
from paylink.modules.accounts_wallet.service import WalletService
from paylink.modules.biller_catalog.models import (
    BillerRecord,
    BillerServiceRecord,
    RequiredInputRecord,
)
from paylink.modules.notifications.models import NotificationRecord
from paylink.modules.payment_processing.models import PaymentRecord

ADMIN_TOKEN = "test-admin-token"


def _admin() -> dict[str, str]:
    return {"X-Admin-Token": ADMIN_TOKEN}


def _seed_catalog(session: Session) -> BillerServiceRecord:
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


def _seed_payment(
    session: Session,
    service: BillerServiceRecord,
    *,
    reference: str,
    state: str = "completed",
    amount: str = "100.00",
    fee: str = "2.50",
) -> PaymentRecord:
    customer = CustomerRecord(verification_level="verified", status="active")
    session.add(customer)
    session.flush()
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


def test_console_routes_are_closed_without_the_admin_token(console_api: SimpleNamespace) -> None:
    client = console_api.client
    for path in (
        "/admin/payments",
        "/admin/wallets",
        "/admin/billers",
        "/admin/database/tables",
        "/admin/notifications",
    ):
        assert client.get(path).status_code == 401, path


def test_payments_page_filters_and_summarises(console_api: SimpleNamespace) -> None:
    with console_api.factory() as session:
        service = _seed_catalog(session)
        _seed_payment(session, service, reference="PL-ONE", state="completed", amount="100.00")
        _seed_payment(session, service, reference="PL-TWO", state="failed", amount="50.00")

    response = console_api.client.get("/admin/payments", headers=_admin())

    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 2
    assert payload["by_state"] == {"completed": 1, "failed": 1}
    assert Decimal(payload["total_amount"]) == Decimal("150.00")
    assert {row["reference"] for row in payload["items"]} == {"PL-ONE", "PL-TWO"}
    assert payload["items"][0]["biller_name"] == "ElectroCo"
    assert payload["items"][0]["service_name"] == "Electricity"

    filtered = console_api.client.get(
        "/admin/payments", params={"state": "failed"}, headers=_admin()
    ).json()
    assert filtered["total"] == 1
    assert filtered["items"][0]["reference"] == "PL-TWO"

    searched = console_api.client.get(
        "/admin/payments", params={"reference": "one"}, headers=_admin()
    ).json()
    assert searched["total"] == 1
    assert searched["items"][0]["reference"] == "PL-ONE"


def test_wallets_page_reports_balance_and_open_holds(console_api: SimpleNamespace) -> None:
    with console_api.factory() as session:
        service = _seed_catalog(session)
        payment = _seed_payment(session, service, reference="PL-HOLD", state="funds_held")
        wallet = WalletService(session).open_wallet(
            owner_type="customer", owner_id=payment.customer_id
        )
        wallets = WalletService(session)
        wallets.top_up(wallet.id, Decimal("200.00"))
        wallets.hold(wallet.id, Decimal("102.50"), payment_id=payment.id)
        session.commit()

    response = console_api.client.get("/admin/wallets", headers=_admin())

    assert response.status_code == 200
    row = response.json()["items"][0]
    assert Decimal(row["total"]) == Decimal("200.00")
    assert Decimal(row["held"]) == Decimal("102.50")
    assert Decimal(row["available"]) == Decimal("97.50")
    assert row["holds"][0]["reference"] == "PL-HOLD"
    assert Decimal(row["holds"][0]["amount"]) == Decimal("102.50")


def test_database_browser_lists_tables_and_pages_rows(console_api: SimpleNamespace) -> None:
    with console_api.factory() as session:
        service = _seed_catalog(session)
        _seed_payment(session, service, reference="PL-DB", amount="42.00")

    tables = console_api.client.get("/admin/database/tables", headers=_admin())
    assert tables.status_code == 200
    names = {table["name"] for table in tables.json()}
    assert {"payments", "wallets", "billers"} <= names
    assert "alembic_version" not in names

    page = console_api.client.get(
        "/admin/database/tables/payments", params={"limit": 10}, headers=_admin()
    )
    assert page.status_code == 200
    payload = page.json()
    assert payload["total"] == 1
    assert [column["name"] for column in payload["columns"]][:3] == [
        "id",
        "customer_id",
        "agent_id",
    ]
    assert "PL-DB" in payload["rows"][0]

    missing = console_api.client.get("/admin/database/tables/secrets", headers=_admin())
    assert missing.status_code == 404


def test_delete_biller_refuses_while_payments_reference_it(console_api: SimpleNamespace) -> None:
    with console_api.factory() as session:
        service = _seed_catalog(session)
        _seed_payment(session, service, reference="PL-KEEP")

    refused = console_api.client.delete("/admin/billers/electroco", headers=_admin())

    assert refused.status_code == 409
    assert "cannot be deleted" in refused.json()["detail"]


def test_delete_biller_removes_its_services_when_unused(console_api: SimpleNamespace) -> None:
    with console_api.factory() as session:
        _seed_catalog(session)

    deleted = console_api.client.delete("/admin/billers/electroco", headers=_admin())

    assert deleted.status_code == 204
    with console_api.factory() as session:
        assert session.scalars(select(BillerRecord)).all() == []
        assert session.scalars(select(BillerServiceRecord)).all() == []
        assert session.scalars(select(RequiredInputRecord)).all() == []
    assert (
        console_api.client.delete("/admin/billers/electroco", headers=_admin()).status_code == 404
    )


def test_notification_log_can_be_read_and_pruned(console_api: SimpleNamespace) -> None:
    with console_api.factory() as session:
        service = _seed_catalog(session)
        payment = _seed_payment(session, service, reference="PL-NOTIFY")
        record = NotificationRecord(
            payment_id=payment.id,
            channel="sms",
            status="sent",
            retry_count=0,
            body="Payment PL-NOTIFY is complete.",
        )
        session.add(record)
        session.commit()
        notification_id = str(record.id)

    listed = console_api.client.get("/admin/notifications", headers=_admin())
    assert listed.status_code == 200
    payload = listed.json()
    assert payload["total"] == 1
    assert payload["items"][0]["payment_reference"] == "PL-NOTIFY"
    assert payload["channels"] == ["sms", "push"]
    assert "completed" in payload["templates"]

    assert (
        console_api.client.delete(
            f"/admin/notifications/{notification_id}", headers=_admin()
        ).status_code
        == 204
    )
    assert console_api.client.get("/admin/notifications", headers=_admin()).json()["total"] == 0
    assert (
        console_api.client.delete(
            f"/admin/notifications/{notification_id}", headers=_admin()
        ).status_code
        == 404
    )


def test_notification_template_can_be_added_and_removed(console_api: SimpleNamespace) -> None:
    created = console_api.client.post(
        "/admin/notifications/templates",
        headers=_admin(),
        json={"key": "refunded", "body": "Payment {reference} was refunded."},
    )

    assert created.status_code == 201
    assert created.json()["refunded"] == "Payment {reference} was refunded."
    saved = (console_api.config_dir / "notifications.yaml").read_text(encoding="utf-8")
    assert "refunded" in saved
    assert get_config().section("notifications.templates")["refunded"]

    rejected = console_api.client.post(
        "/admin/notifications/templates",
        headers=_admin(),
        json={"key": "Bad Key!", "body": "nope"},
    )
    assert rejected.status_code == 422

    removed = console_api.client.delete("/admin/notifications/templates/refunded", headers=_admin())
    assert removed.status_code == 204
    assert "refunded" not in get_config().section("notifications.templates")


def test_runtime_timeouts_and_fraud_thresholds_can_be_edited(console_api: SimpleNamespace) -> None:
    response = console_api.client.patch(
        "/admin/config/runtime",
        headers=_admin(),
        json={
            "timeouts": {"live_timeout_seconds": 7, "requery_minutes": [2, 6, 20]},
            "fraud": {"max_payments": 3, "window_seconds": 45, "block_minutes": 5},
        },
    )

    assert response.status_code == 200
    assert response.json()["biller"]["live_timeout_seconds"] == 7
    assert response.json()["fraud"]["velocity"]["max_payments"] == 3
    assert "20" in (console_api.config_dir / "timeouts.yaml").read_text(encoding="utf-8")
    assert get_config().integer("fraud.velocity.window_seconds") == 45

    invalid = console_api.client.patch(
        "/admin/config/runtime",
        headers=_admin(),
        json={"timeouts": {"requery_minutes": [5, 1]}},
    )
    assert invalid.status_code == 422

    empty = console_api.client.patch("/admin/config/runtime", headers=_admin(), json={})
    assert empty.status_code == 422
