"""Idempotency keys on payment creation: one key, one charge.

The customer sends ``Idempotency-Key``. A retry after a network drop must find
the first response again, not a second payment and not a second debit.
"""

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal
from types import SimpleNamespace
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from support import fund_wallet

import paylink.models  # noqa: F401  (registers every table)
from paylink.config import Config
from paylink.database import Base, get_db_session
from paylink.deps import get_runtime
from paylink.main import app
from paylink.modules.accounts_wallet.models import LedgerEntryRecord, WalletRecord
from paylink.modules.biller_integration.contracts import (
    InquiryResult,
    PaymentOutcome,
    PaymentResult,
)
from paylink.modules.biller_integration.factory import BillerAdapterFactory
from paylink.modules.payment_processing.models import IdempotencyRecord, PaymentRecord
from paylink.runtime import Runtime

ADMIN_TOKEN = "test-admin-token"
PASSWORD = "customer-password-1"
KEY = "transfer-retry-0001"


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
        senders={},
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


def _customer(api: SimpleNamespace, amount: str = "500.00") -> tuple[str, str, dict[str, str]]:
    """A registered customer with a funded wallet and its bearer headers."""
    registered = api.client.post("/customers", json={"password": PASSWORD}).json()
    wallet = api.client.post(
        "/wallets",
        headers=_admin(),
        json={"owner_type": "customer", "owner_id": registered["id"]},
    ).json()
    assert fund_wallet(api.client, wallet, amount, headers=_admin()).status_code == 201
    headers = {"Authorization": f"Bearer {registered['access_token']}"}
    return registered["id"], wallet["id"], headers


def _service(api: SimpleNamespace) -> str:
    api.client.post(
        "/admin/billers", headers=_admin(), json={"name": "ElectroCo", "adapter_key": "electroco"}
    )
    service = api.client.post(
        "/admin/billers/electroco/services",
        headers=_admin(),
        json={
            "name": "Electricity",
            "minimum_amount": "5.00",
            "maximum_amount": "10000.00",
            "required_inputs": [{"field_name": "meter_number", "data_type": "string"}],
        },
    ).json()
    return service["id"]


def _body(customer_id: str, service_id: str, amount: str = "100.00") -> dict:
    return {
        "customer_id": customer_id,
        "service_id": service_id,
        "amount": amount,
        "customer_inputs": {"meter_number": "12345"},
    }


def _debits(api: SimpleNamespace, wallet_id: str) -> list[LedgerEntryRecord]:
    with api.factory() as session:
        return list(
            session.scalars(
                select(LedgerEntryRecord).where(
                    LedgerEntryRecord.wallet_id == UUID(wallet_id),
                    LedgerEntryRecord.entry_type.in_(("hold", "capture")),
                )
            )
        )


def test_the_same_key_and_body_posts_one_payment_and_one_debit(api: SimpleNamespace) -> None:
    customer_id, wallet_id, headers = _customer(api)
    service_id = _service(api)
    body = _body(customer_id, service_id)

    first = api.client.post("/payments", headers={**headers, "Idempotency-Key": KEY}, json=body)
    second = api.client.post("/payments", headers={**headers, "Idempotency-Key": KEY}, json=body)

    assert first.status_code == 201
    assert second.status_code == 201
    assert second.json() == first.json()
    assert second.json()["reference"] == first.json()["reference"]
    assert second.json()["id"] == first.json()["id"]
    assert second.json()["state"] == "completed"
    assert api.adapter.pay_calls == 1
    with api.factory() as session:
        assert session.scalar(select(func.count()).select_from(PaymentRecord)) == 1
    entries = _debits(api, wallet_id)
    assert sorted(entry.entry_type for entry in entries) == ["capture", "hold"]
    assert sum(entry.amount for entry in entries if entry.entry_type == "hold") == Decimal("102.50")
    wallet = api.client.get(f"/wallets/{wallet_id}", headers=headers).json()
    assert wallet["total"] == "397.50"


def test_the_same_key_with_a_changed_body_is_a_conflict(api: SimpleNamespace) -> None:
    customer_id, wallet_id, headers = _customer(api)
    service_id = _service(api)
    body = _body(customer_id, service_id)

    first = api.client.post("/payments", headers={**headers, "Idempotency-Key": KEY}, json=body)
    changed = api.client.post(
        "/payments",
        headers={**headers, "Idempotency-Key": KEY},
        json={**body, "amount": "150.00"},
    )
    other_meter = api.client.post(
        "/payments",
        headers={**headers, "Idempotency-Key": KEY},
        json={**body, "customer_inputs": {"meter_number": "99999"}},
    )

    assert first.status_code == 201
    assert changed.status_code == 409
    assert "different data" in changed.json()["detail"]
    assert other_meter.status_code == 409
    assert api.adapter.pay_calls == 1
    assert api.client.get(f"/wallets/{wallet_id}", headers=headers).json()["total"] == "397.50"


def test_the_key_is_scoped_to_the_customer_that_sent_it(api: SimpleNamespace) -> None:
    alice, alice_wallet, alice_headers = _customer(api)
    bob, bob_wallet, bob_headers = _customer(api)
    service_id = _service(api)

    alice_payment = api.client.post(
        "/payments",
        headers={**alice_headers, "Idempotency-Key": KEY},
        json=_body(alice, service_id),
    )
    bob_payment = api.client.post(
        "/payments", headers={**bob_headers, "Idempotency-Key": KEY}, json=_body(bob, service_id)
    )

    assert alice_payment.status_code == 201
    assert bob_payment.status_code == 201
    assert alice_payment.json()["reference"] != bob_payment.json()["reference"]
    with api.factory() as session:
        keys = sorted(record.key for record in session.scalars(select(IdempotencyRecord)))
        assert session.scalar(select(func.count()).select_from(PaymentRecord)) == 2
        for wallet_id in (alice_wallet, bob_wallet):
            assert (
                session.scalar(
                    select(func.count())
                    .select_from(WalletRecord)
                    .where(WalletRecord.id == UUID(wallet_id))
                )
                == 1
            )
    assert keys == sorted([f"{alice}:{KEY}", f"{bob}:{KEY}"])


def test_a_replayed_rejection_returns_the_original_reason(api: SimpleNamespace) -> None:
    registered = api.client.post("/customers", json={"password": PASSWORD}).json()
    wallet = api.client.post(
        "/wallets",
        headers=_admin(),
        json={"owner_type": "customer", "owner_id": registered["id"]},
    ).json()
    service_id = _service(api)
    headers = {
        "Authorization": f"Bearer {registered['access_token']}",
        "Idempotency-Key": KEY,
    }
    body = _body(registered["id"], service_id)

    first = api.client.post("/payments", headers=headers, json=body)
    second = api.client.post("/payments", headers=headers, json=body)

    assert first.status_code == 201
    assert first.json()["state"] == "rejected"
    assert first.json()["reason"] == "Insufficient funds"
    assert second.json()["state"] == "rejected"
    assert second.json()["reason"] == "Insufficient funds"
    assert second.json()["reference"] == first.json()["reference"]
    assert api.adapter.pay_calls == 0
    assert api.client.get(f"/wallets/{wallet['id']}", headers=_admin()).json()["total"] == "0.00"


def test_an_empty_idempotency_key_is_refused(api: SimpleNamespace) -> None:
    customer_id, _, headers = _customer(api)
    service_id = _service(api)

    response = api.client.post(
        "/payments", headers={**headers, "Idempotency-Key": ""}, json=_body(customer_id, service_id)
    )

    assert response.status_code == 422


def test_without_a_key_two_posts_are_two_payments(api: SimpleNamespace) -> None:
    """Documents the contract: the protection comes from the header."""
    customer_id, _, headers = _customer(api)
    service_id = _service(api)
    body = _body(customer_id, service_id)

    first = api.client.post("/payments", headers=headers, json=body)
    second = api.client.post("/payments", headers=headers, json=body)

    assert first.json()["reference"] != second.json()["reference"]
    assert api.adapter.pay_calls == 2
    with api.factory() as session:
        assert session.scalar(select(func.count()).select_from(PaymentRecord)) == 2
