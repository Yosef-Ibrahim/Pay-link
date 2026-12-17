"""Regression tests for the security hardening patch.

Each test fails on the unpatched tree and passes with the patch in place: the
three routes that accepted unauthenticated calls, the double refund, the empty
Alembic metadata, the missing reconciliation package and the missing
``fee_rules`` model.
"""

from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from support import fund_wallet_id

import paylink.models  # noqa: F401  (registers every table)
from paylink.config import Config
from paylink.database import Base, get_db_session
from paylink.deps import get_runtime
from paylink.main import app
from paylink.modules.accounts_wallet.models import LedgerEntryRecord
from paylink.modules.biller_integration.contracts import (
    InquiryResult,
    PaymentOutcome,
    PaymentResult,
)
from paylink.modules.biller_integration.factory import BillerAdapterFactory
from paylink.runtime import Runtime

ADMIN_TOKEN = "test-admin-token"
REPOSITORY_ROOT = Path(__file__).resolve().parents[1]

EXPECTED_SCHEMA_TABLES = {
    "agents",
    "audit_records",
    "biller_services",
    "billers",
    "customers",
    "event_deliveries",
    "event_outbox",
    "fee_rules",
    "funding_sources",
    "funding_transactions",
    "idempotency_records",
    "ledger_entries",
    "notifications",
    "payment_attempts",
    "payments",
    "reconciliation_items",
    "reconciliation_watches",
    "refund_requests",
    "required_inputs",
    "settlement_runs",
    "wallets",
}

ENV_METADATA_SCRIPT = """
import contextlib
import importlib.util
import json
from pathlib import Path

from alembic import context
from alembic.config import Config

captured = {}
context.config = Config()
context.is_offline_mode = lambda: True
context.configure = lambda **kwargs: captured.update(kwargs)
context.begin_transaction = contextlib.nullcontext
context.run_migrations = lambda: None

spec = importlib.util.spec_from_file_location(
    "paylink_migrations_env", Path("migrations") / "env.py"
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
print(json.dumps(sorted(captured["target_metadata"].tables)))
"""


class StubAdapter:
    def __init__(self) -> None:
        self.result = PaymentResult(PaymentOutcome.COMPLETED, "E-1")

    async def inquire(self, request: object) -> InquiryResult:
        return InquiryResult(Decimal("350.00"), "E-INQ")

    async def pay(self, request: object) -> PaymentResult:
        return self.result

    async def query(self, biller_reference: str) -> PaymentResult:
        return self.result


@pytest.fixture
def api(config: Config, monkeypatch: pytest.MonkeyPatch) -> Iterator[SimpleNamespace]:
    monkeypatch.setenv("PAYLINK_ADMIN_TOKEN", ADMIN_TOKEN)
    monkeypatch.setenv("ELECTROCO_CALLBACK_SIGNING_SECRET", "test-electroco-callback-secret")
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


def _sign(biller_key: str, reference: str, status: str, message: str | None = None) -> str:
    from paylink.modules.biller_integration.callbacks import sign_callback

    secret = os.environ[f"{biller_key.upper()}_CALLBACK_SIGNING_SECRET"]
    return sign_callback(
        secret,
        biller_key=biller_key,
        reference=reference,
        status=status,
        message=message,
    )


def _customer_with_wallet(api: SimpleNamespace) -> tuple[UUID, UUID]:
    customer = api.client.post("/customers", json={"password": "test-password-1"}).json()
    wallet = api.client.post(
        "/wallets", headers=_admin(), json={"owner_type": "customer", "owner_id": customer["id"]}
    ).json()
    return UUID(customer["id"]), UUID(wallet["id"])


def _top_up(api: SimpleNamespace, wallet_id: UUID, amount: str = "500.00"):
    return fund_wallet_id(api.client, wallet_id, amount, headers=_admin())


def _catalog(api: SimpleNamespace) -> UUID:
    api.client.post(
        "/admin/billers",
        headers=_admin(),
        json={"name": "ElectroCo", "adapter_key": "electroco"},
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
    return UUID(service["id"])


def _payment(api: SimpleNamespace, customer_id: UUID, service_id: UUID):
    return api.client.post(
        "/payments",
        headers=_admin(),
        json={
            "customer_id": str(customer_id),
            "service_id": str(service_id),
            "amount": "100.00",
            "customer_inputs": {"meter_number": "12345"},
        },
    )


def test_wallet_top_up_requires_the_admin_token(api: SimpleNamespace) -> None:
    _, wallet_id = _customer_with_wallet(api)

    anonymous = api.client.post(f"/wallets/{wallet_id}/top-ups", json={"amount": "500.00"})
    authorized = _top_up(api, wallet_id)

    assert anonymous.status_code == 401
    assert authorized.status_code == 201
    assert authorized.json()["total"] == "500.00"


def test_verification_upgrade_requires_the_admin_token(api: SimpleNamespace) -> None:
    customer_id, _ = _customer_with_wallet(api)

    anonymous = api.client.post(
        f"/customers/{customer_id}/verification", json={"level": "verified"}
    )
    authorized = api.client.post(
        f"/customers/{customer_id}/verification",
        headers=_admin(),
        json={"level": "verified"},
    )

    assert anonymous.status_code == 401
    assert authorized.status_code == 200
    assert authorized.json()["verification_level"] == "verified"


def test_biller_callback_requires_a_valid_signature(api: SimpleNamespace) -> None:
    customer_id, wallet_id = _customer_with_wallet(api)
    assert _top_up(api, wallet_id).status_code == 201
    service_id = _catalog(api)
    api.adapter.result = PaymentResult(PaymentOutcome.ACCEPTED, "T-1")
    created = _payment(api, customer_id, service_id).json()
    assert created["state"] == "sent_to_biller"
    body = {"reference": "T-1", "status": "paid"}

    unsigned = api.client.post("/billers/electroco/callbacks", json=body)
    forged = api.client.post(
        "/billers/electroco/callbacks", headers={"X-Signature": "0" * 64}, json=body
    )
    signed = api.client.post(
        "/billers/electroco/callbacks",
        headers={"X-Signature": _sign("electroco", "T-1", "paid")},
        json=body,
    )

    assert unsigned.status_code == 401
    assert forged.status_code == 401
    assert signed.status_code == 200
    assert signed.json()["state"] == "completed"


def test_a_payment_cannot_be_refunded_twice(api: SimpleNamespace) -> None:
    customer_id, wallet_id = _customer_with_wallet(api)
    assert _top_up(api, wallet_id).status_code == 201
    service_id = _catalog(api)
    reference = _payment(api, customer_id, service_id).json()["reference"]

    first = api.client.post(
        f"/payments/{reference}/refund-requests",
        headers=_admin(),
        json={"reason": "Paid twice"},
    ).json()
    second = api.client.post(
        f"/payments/{reference}/refund-requests",
        headers=_admin(),
        json={"reason": "Duplicate request"},
    ).json()
    first_review = api.client.post(
        f"/admin/refund-requests/{first['id']}/review",
        headers=_admin(),
        json={"approve": True, "reviewer": "support-1"},
    )
    second_review = api.client.post(
        f"/admin/refund-requests/{second['id']}/review",
        headers=_admin(),
        json={"approve": True, "reviewer": "support-2"},
    )

    assert first_review.status_code == 200
    assert second_review.status_code == 409
    assert api.client.get(f"/wallets/{wallet_id}", headers=_admin()).json()["total"] == "500.00"
    with api.factory() as session:
        refunds = list(
            session.scalars(
                select(LedgerEntryRecord).where(LedgerEntryRecord.entry_type == "refund")
            )
        )
    assert len(refunds) == 1


def test_alembic_env_registers_every_model_table() -> None:
    environment = {
        **os.environ,
        "DATABASE_URL": "sqlite://",
        "PYTHONPATH": str(REPOSITORY_ROOT / "src"),
    }

    completed = subprocess.run(
        [sys.executable, "-c", ENV_METADATA_SCRIPT],
        cwd=REPOSITORY_ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    tables = json.loads(completed.stdout.strip().splitlines()[-1])
    assert set(tables) == EXPECTED_SCHEMA_TABLES


def test_reconciliation_module_is_a_regular_package() -> None:
    module = importlib.import_module("paylink.modules.reconciliation")

    assert module.__file__ is not None
    assert Path(module.__file__).name == "__init__.py"


def test_fee_rules_table_has_an_orm_model(session: Session) -> None:
    from paylink.modules.biller_catalog.models import (
        BillerRecord,
        BillerServiceRecord,
        FeeRuleRecord,
    )

    assert "fee_rules" in Base.metadata.tables
    assert "FeeRuleRecord" in paylink.models.__all__
    table = FeeRuleRecord.__table__
    assert set(table.columns.keys()) == {
        "id",
        "service_id",
        "rule_type",
        "configuration",
        "starts_at",
        "ends_at",
    }
    assert "ix_fee_rules_service_id" in {index.name for index in table.indexes}

    biller = BillerRecord(name="ElectroCo", adapter_key="electroco", active=True)
    service = BillerServiceRecord(
        name="Electricity",
        minimum_amount=Decimal("5.00"),
        maximum_amount=Decimal("10000.00"),
        active=True,
    )
    service.fee_rules.append(
        FeeRuleRecord(rule_type="fixed", configuration={"type": "fixed", "amount": "2.50"})
    )
    biller.services.append(service)
    session.add(biller)
    session.commit()

    stored = session.scalars(select(FeeRuleRecord)).one()
    assert stored.service_id == service.id
    assert stored.configuration == {"type": "fixed", "amount": "2.50"}
    assert stored.starts_at is None
    assert stored.ends_at is None
