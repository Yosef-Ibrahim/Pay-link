"""HTTP API tests: payments, callbacks, inquiries, refunds and reconciliation."""

from collections.abc import Iterator
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import paylink.models  # noqa: F401  (registers every table)
from paylink.audit import AuditRecord
from paylink.auth import make_principal_token
from paylink.config import Config
from paylink.database import Base, get_db_session
from paylink.deps import get_runtime
from paylink.main import app
from paylink.modules.biller_integration.contracts import (
    InquiryResult,
    PaymentOutcome,
    PaymentResult,
)
from paylink.modules.biller_integration.factory import BillerAdapterFactory
from paylink.modules.payment_processing.models import PaymentRecord
from paylink.runtime import Runtime

ADMIN_TOKEN = "test-admin-token"


class StubAdapter:
    def __init__(self) -> None:
        self.result = PaymentResult(PaymentOutcome.COMPLETED, "E-1")
        self.pay_calls = 0

    async def inquire(self, request: object) -> InquiryResult:
        return InquiryResult(Decimal("350.00"), "E-INQ")

    async def pay(self, request: object) -> PaymentResult:
        self.pay_calls += 1
        return self.result

    async def query(self, biller_reference: str) -> PaymentResult:
        return self.result


class RecordingSender:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    def send(self, recipient: str, body: str) -> None:
        self.sent.append((recipient, body))


@pytest.fixture
def api(config: Config, monkeypatch: pytest.MonkeyPatch) -> Iterator[SimpleNamespace]:
    monkeypatch.setenv("PAYLINK_ADMIN_TOKEN", ADMIN_TOKEN)
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    adapter = StubAdapter()
    runtime = Runtime(
        config=config,
        adapters=BillerAdapterFactory({"electroco": adapter}),
        senders={"sms": RecordingSender(), "push": RecordingSender()},
    )

    def override_session() -> Iterator[Session]:
        with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_session
    app.dependency_overrides[get_runtime] = lambda: runtime
    try:
        yield SimpleNamespace(
            client=TestClient(app), adapter=adapter, runtime=runtime, factory=factory
        )
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def _admin() -> dict[str, str]:
    return {"X-Admin-Token": ADMIN_TOKEN}


def _setup(api: SimpleNamespace) -> tuple[UUID, UUID, UUID]:
    client = api.client
    customer = client.post("/customers", json={}).json()
    wallet = client.post(
        "/wallets", json={"owner_type": "customer", "owner_id": customer["id"]}
    ).json()
    assert (
        client.post(f"/wallets/{wallet['id']}/top-ups", json={"amount": "500.00"}).status_code
        == 201
    )
    assert (
        client.post(
            "/admin/billers",
            headers=_admin(),
            json={"name": "ElectroCo", "adapter_key": "electroco"},
        ).status_code
        == 201
    )
    service = client.post(
        "/admin/billers/electroco/services",
        headers=_admin(),
        json={
            "name": "Electricity",
            "minimum_amount": "5.00",
            "maximum_amount": "10000.00",
            "required_inputs": [{"field_name": "meter_number", "data_type": "string"}],
        },
    ).json()
    return UUID(customer["id"]), UUID(wallet["id"]), UUID(service["id"])


def _payment(api: SimpleNamespace, ids: tuple[UUID, UUID, UUID], **extra: object):
    customer_id, _, service_id = ids
    body: dict[str, object] = {
        "customer_id": str(customer_id),
        "service_id": str(service_id),
        "amount": "100.00",
        "customer_inputs": {"meter_number": "12345"},
    }
    body.update(extra)
    return api.client.post("/payments", json=body)


def test_payment_endpoint_completes_and_moves_the_ledger(
    api: SimpleNamespace,
) -> None:
    ids = _setup(api)

    created = api.client.post(
        "/payments",
        headers={"Idempotency-Key": "flow-1"},
        json={
            "customer_id": str(ids[0]),
            "service_id": str(ids[2]),
            "amount": "100.00",
            "customer_inputs": {"meter_number": "12345"},
        },
    )

    assert created.status_code == 201
    body = created.json()
    assert body["state"] == "completed"
    assert body["fee"] == "2.50"
    assert api.client.get(f"/payments/{body['reference']}").json()["state"] == "completed"
    wallet = api.client.get(f"/wallets/{ids[1]}").json()
    assert wallet["total"] == "397.50"
    assert wallet["held"] == "0.00"
    ledger = api.client.get(f"/wallets/{ids[1]}/ledger").json()
    assert {entry["entry_type"] for entry in ledger} == {"top_up", "hold", "capture"}
    assert all({"created_at", "description"} <= set(entry) for entry in ledger)
    history = api.client.get(f"/payments/{body['reference']}/history").json()
    assert history["payment"]["state"] == "completed"
    assert len(history["attempts"]) == 1
    assert any("Payment completed" in item["reason"] for item in history["audit"])


def test_repeated_key_returns_the_first_result_and_new_data_is_409(
    api: SimpleNamespace,
) -> None:
    ids = _setup(api)
    headers = {"Idempotency-Key": "retry-1"}
    body = {
        "customer_id": str(ids[0]),
        "service_id": str(ids[2]),
        "amount": "100.00",
        "customer_inputs": {"meter_number": "12345"},
    }

    first = api.client.post("/payments", headers=headers, json=body)
    second = api.client.post("/payments", headers=headers, json=body)
    conflict = api.client.post("/payments", headers=headers, json={**body, "amount": "150.00"})

    assert first.status_code == 201
    assert second.json()["reference"] == first.json()["reference"]
    assert api.adapter.pay_calls == 1
    assert conflict.status_code == 409


def test_missing_required_input_is_422(api: SimpleNamespace) -> None:
    ids = _setup(api)

    response = api.client.post(
        "/payments",
        json={
            "customer_id": str(ids[0]),
            "service_id": str(ids[2]),
            "amount": "100.00",
            "customer_inputs": {},
        },
    )

    assert response.status_code == 422
    assert "meter_number" in response.json()["detail"]


def test_unknown_service_is_404(api: SimpleNamespace) -> None:
    ids = _setup(api)

    response = _payment(api, ids, service_id="00000000-0000-0000-0000-000000000000")

    assert response.status_code == 404


def test_payment_without_wallet_returns_404_not_500(api: SimpleNamespace) -> None:
    ids = _setup(api)
    customer_id = api.client.post("/customers", json={}).json()["id"]
    service_id = ids[2]

    response = api.client.post(
        "/payments",
        json={
            "customer_id": str(customer_id),
            "service_id": str(service_id),
            "amount": "100.00",
            "customer_inputs": {"meter_number": "12345"},
        },
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "Wallet not found"}


def test_callback_completes_once_and_ignores_the_repeat(api: SimpleNamespace) -> None:
    ids = _setup(api)
    api.adapter.result = PaymentResult(PaymentOutcome.ACCEPTED, "T-1")
    created = _payment(api, ids).json()
    assert created["state"] == "sent_to_biller"

    first = api.client.post(
        "/billers/electroco/callbacks", json={"reference": "T-1", "status": "paid"}
    )
    second = api.client.post(
        "/billers/electroco/callbacks", json={"reference": "T-1", "status": "paid"}
    )

    assert first.status_code == 200
    assert first.json()["state"] == "completed"
    assert second.json()["reason"] == "Duplicate callback ignored"
    assert api.client.get(f"/wallets/{ids[1]}").json()["held"] == "0.00"


def test_callback_with_unknown_status_is_422(api: SimpleNamespace) -> None:
    _setup(api)

    response = api.client.post(
        "/billers/electroco/callbacks", json={"reference": "T-1", "status": "maybe"}
    )

    assert response.status_code == 422


def test_inquiry_returns_amount_fee_and_total(api: SimpleNamespace) -> None:
    _setup(api)

    response = api.client.post(
        "/inquiries",
        json={"biller_key": "electroco", "customer_inputs": {"meter_number": "12345"}},
    )

    assert response.status_code == 200
    assert response.json() == {
        "amount": "350.00",
        "service_fee": "2.50",
        "total": "352.50",
        "biller_reference": "E-INQ",
    }


def test_refund_request_needs_review_and_credits_the_wallet(
    api: SimpleNamespace,
) -> None:
    ids = _setup(api)
    reference = _payment(api, ids).json()["reference"]

    requested = api.client.post(
        f"/payments/{reference}/refund-requests", json={"reason": "Paid twice"}
    )
    assert requested.status_code == 201
    request_id = requested.json()["id"]
    assert api.client.get(f"/wallets/{ids[1]}").json()["total"] == "397.50"

    reviewed = api.client.post(
        f"/admin/refund-requests/{request_id}/review",
        headers=_admin(),
        json={"approve": True, "reviewer": "support-1"},
    )

    assert reviewed.status_code == 200
    assert reviewed.json()["status"] == "approved"
    assert api.client.get(f"/wallets/{ids[1]}").json()["total"] == "500.00"


def test_reconciliation_endpoint_reports_differences(api: SimpleNamespace) -> None:
    ids = _setup(api)
    reference = _payment(api, ids).json()["reference"]

    matched = api.client.post(
        "/admin/reconciliation/runs",
        headers=_admin(),
        json={
            "biller_key": "electroco",
            "settlement_file": f"reference,status\n{reference},paid\n",
        },
    )
    flagged = api.client.post(
        "/admin/reconciliation/runs",
        headers=_admin(),
        json={
            "biller_key": "electroco",
            "settlement_file": "reference,status\nPL-MISSING,paid\n",
        },
    )

    assert matched.status_code == 201
    assert matched.json()["status"] == "matched"
    assert flagged.status_code == 201
    assert flagged.json()["status"] == "differences_found"
    assert len(flagged.json()["differences"]) == 1
    read = api.client.get(f"/admin/reconciliation/runs/{flagged.json()['id']}", headers=_admin())
    assert read.status_code == 200


def test_admin_routes_require_the_token(api: SimpleNamespace) -> None:
    response = api.client.post(
        "/admin/reconciliation/runs",
        json={"biller_key": "electroco", "settlement_file": "reference,status\n"},
    )

    assert response.status_code == 401


def test_health_is_still_ok(api: SimpleNamespace) -> None:
    assert api.client.get("/health").json() == {"status": "ok"}


def test_customer_verification_and_admin_block_controls(api: SimpleNamespace) -> None:
    client = api.client
    customer = client.post("/customers", json={}).json()

    upgraded = client.post(f"/customers/{customer['id']}/verification", json={"level": "verified"})
    blocked = client.post(
        f"/admin/customers/{customer['id']}/block",
        headers=_admin(),
        json={"blocked": True},
    )
    unblocked = client.post(
        f"/admin/customers/{customer['id']}/block",
        headers=_admin(),
        json={"blocked": False},
    )

    assert upgraded.status_code == 200
    assert upgraded.json()["verification_level"] == "verified"
    assert blocked.json()["status"] == "blocked"
    assert unblocked.json()["status"] == "active"
    assert client.get("/customers/00000000-0000-0000-0000-000000000000").status_code == 404


def test_wallet_routes_validate_owner_amount_and_missing_wallet(api: SimpleNamespace) -> None:
    client = api.client
    customer = client.post("/customers", json={}).json()
    body = {"owner_type": "customer", "owner_id": customer["id"]}
    first = client.post("/wallets", json=body)
    second = client.post("/wallets", json=body)
    wallet_id = first.json()["id"]
    missing = "00000000-0000-0000-0000-000000000000"

    assert first.status_code == 201
    assert second.json()["id"] == wallet_id
    assert (
        client.post("/wallets", json={"owner_type": "customer", "owner_id": missing}).status_code
        == 404
    )
    assert client.post(f"/wallets/{wallet_id}/top-ups", json={"amount": "0"}).status_code == 422
    assert client.get(f"/wallets/{missing}").status_code == 404
    assert client.get(f"/wallets/{missing}/ledger").status_code == 404
    assert client.post(f"/wallets/{missing}/top-ups", json={"amount": "10.00"}).status_code == 404


def test_admin_can_create_an_agent_and_open_its_wallet(api: SimpleNamespace) -> None:
    client = api.client
    unauthorized = client.post("/admin/agents")
    created = client.post("/admin/agents", headers=_admin())

    assert unauthorized.status_code == 401
    assert created.status_code == 201
    agent_id = created.json()["id"]
    assert created.json()["status"] == "active"
    wallet = client.post("/wallets", json={"owner_type": "agent", "owner_id": agent_id})
    assert wallet.status_code == 201
    assert wallet.json()["owner_type"] == "agent"
    read = client.get(f"/admin/agents/{agent_id}", headers=_admin())
    assert read.status_code == 200
    assert read.json()["id"] == agent_id


def test_rejected_payment_idempotency_key_returns_the_original_result(
    api: SimpleNamespace,
) -> None:
    ids = _setup(api)
    customer = api.client.post("/customers", json={}).json()
    api.client.post("/wallets", json={"owner_type": "customer", "owner_id": customer["id"]})
    body = {
        "customer_id": customer["id"],
        "service_id": str(ids[2]),
        "amount": "100.00",
        "customer_inputs": {"meter_number": "12345"},
    }
    headers = {"Idempotency-Key": "reject-1"}

    first = api.client.post("/payments", headers=headers, json=body)
    second = api.client.post("/payments", headers=headers, json=body)
    conflict = api.client.post("/payments", headers=headers, json={**body, "amount": "150.00"})

    assert first.status_code == 201
    assert first.json()["state"] == "rejected"
    assert second.status_code == 201
    assert second.json()["reference"] == first.json()["reference"]
    assert second.json()["state"] == "rejected"
    assert conflict.status_code == 409
    with api.factory() as session:
        assert len(list(session.scalars(select(PaymentRecord)))) == 1


def test_daily_totals_report_lists_fees_commissions_and_failures(
    api: SimpleNamespace,
) -> None:
    ids = _setup(api)
    customer_id, _, service_id = ids
    agent = api.client.post("/admin/agents", headers=_admin()).json()
    agent_wallet = api.client.post(
        "/wallets", json={"owner_type": "agent", "owner_id": agent["id"]}
    ).json()
    assert (
        api.client.post(
            f"/wallets/{agent_wallet['id']}/top-ups", json={"amount": "500.00"}
        ).status_code
        == 201
    )
    completed = api.client.post(
        "/payments",
        json={
            "customer_id": str(customer_id),
            "service_id": str(service_id),
            "amount": "100.00",
            "customer_inputs": {"meter_number": "12345"},
            "agent_id": agent["id"],
        },
    )
    assert completed.status_code == 201
    api.adapter.result = PaymentResult(PaymentOutcome.FAILED, "F-1", "Biller refused")
    failed = _payment(api, ids)
    assert failed.status_code == 201
    assert failed.json()["state"] == "refunded"
    today = datetime.now(UTC).date().isoformat()

    response = api.client.get(f"/admin/reports/daily?date={today}", headers=_admin())

    assert response.status_code == 200
    assert response.json() == {
        "date": today,
        "total_payments": 2,
        "completed_payments": 1,
        "failed_payments": 1,
        "unknown_payments": 0,
        "rejected_payments": 0,
        "fees_earned": "2.50",
        "commissions_paid": "1.00",
        "failures_by_biller": {"electroco": 1},
    }
    assert api.client.get(f"/admin/reports/daily?date={today}").status_code == 401


def test_admin_catalog_and_reconciliation_actions_are_audited(api: SimpleNamespace) -> None:
    ids = _setup(api)
    reference = _payment(api, ids).json()["reference"]
    response = api.client.post(
        "/admin/reconciliation/runs",
        headers=_admin(),
        json={
            "biller_key": "electroco",
            "settlement_file": f"reference,status\n{reference},paid\n",
        },
    )
    assert response.status_code == 201

    with api.factory() as session:
        reasons = list(session.scalars(select(AuditRecord.reason)))

    assert any(reason.startswith("Biller created: electroco") for reason in reasons)
    assert any(reason.startswith("Service created: electroco/") for reason in reasons)
    assert "Settlement run started: electroco" in reasons


def test_customer_authentication_and_transaction_ownership(
    api: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ids = _setup(api)
    monkeypatch.setenv("PAYLINK_CUSTOMER_TOKEN_SECRET", "test-customer-secret")
    customer_id, wallet_id, _ = ids
    token = make_principal_token(customer_id, "customer", secret="test-customer-secret")
    bearer = {"Authorization": f"Bearer {token}"}

    assert api.client.get(f"/customers/{customer_id}", headers=bearer).status_code == 200
    assert api.client.get(f"/wallets/{wallet_id}", headers=bearer).status_code == 200
    assert api.client.get("/payments/PL-NOT-FOUND", headers=bearer).status_code == 404

    other = api.client.post("/customers", json={}).json()
    assert (
        api.client.get(
            f"/customers/{other['id']}",
            headers=bearer,
        ).status_code
        == 403
    )
    assert api.client.get(f"/customers/{customer_id}").status_code == 401

    expired = make_principal_token(
        customer_id,
        "customer",
        secret="test-customer-secret",
        ttl_seconds=-1,
    )
    assert (
        api.client.get(
            f"/customers/{customer_id}",
            headers={"Authorization": f"Bearer {expired}"},
        ).status_code
        == 401
    )


def test_agent_refund_requires_relationship_and_rejects_invalid_amount(
    api: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ids = _setup(api)
    monkeypatch.setenv("PAYLINK_CUSTOMER_TOKEN_SECRET", "test-customer-secret")
    customer_id, _, service_id = ids

    agent_response = api.client.post(
        "/admin/agents",
        headers=_admin(),
    )
    assert agent_response.status_code == 201
    agent_id = UUID(agent_response.json()["id"])
    agent_wallet = api.client.post(
        "/wallets",
        json={"owner_type": "agent", "owner_id": str(agent_id)},
    ).json()
    assert (
        api.client.post(
            f"/wallets/{agent_wallet['id']}/top-ups",
            json={"amount": "500.00"},
        ).status_code
        == 201
    )

    agent_token = make_principal_token(
        agent_id,
        "agent",
        secret="test-customer-secret",
    )
    payment_response = api.client.post(
        "/payments",
        headers={"Authorization": f"Bearer {agent_token}"},
        json={
            "customer_id": str(customer_id),
            "service_id": str(service_id),
            "amount": "100.00",
            "customer_inputs": {"meter_number": "12345"},
            "agent_id": str(agent_id),
        },
    )
    assert payment_response.status_code == 201
    assert payment_response.json()["state"] == "completed"
    reference = payment_response.json()["reference"]

    invalid = api.client.post(
        f"/payments/{reference}/refund-requests",
        headers={"Authorization": f"Bearer {agent_token}"},
        json={"reason": "Too large", "agent_id": str(agent_id), "amount": "999999.00"},
    )
    assert invalid.status_code == 422

    partial = api.client.post(
        f"/payments/{reference}/refund-requests",
        headers={"Authorization": f"Bearer {agent_token}"},
        json={"reason": "Partial refund", "agent_id": str(agent_id), "amount": "50.00"},
    )
    assert partial.status_code == 201
    assert partial.json()["amount"] == "50.00"

    duplicate = api.client.post(
        f"/payments/{reference}/refund-requests",
        headers={"Authorization": f"Bearer {agent_token}"},
        json={"reason": "Duplicate", "agent_id": str(agent_id)},
    )
    assert duplicate.status_code == 409
