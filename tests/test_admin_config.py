"""FR-24: admins adjust fees and limits without a redeploy."""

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

import paylink.models  # noqa: F401  (registers every table)
from paylink import deps
from paylink.audit import AuditRecord
from paylink.auth import make_principal_token
from paylink.config import clear_config_cache, get_config
from paylink.database import Base, get_db_session
from paylink.main import app
from paylink.modules.fees_commissions.engine import FeeEngine
from paylink.modules.payment_processing.fraud import FraudChain, PaymentContext

ADMIN_ID = UUID("00000000-0000-0000-0000-0000000000ad")


def _admin() -> dict[str, str]:
    return {"Authorization": "Bearer " + make_principal_token(ADMIN_ID, "admin")}


@pytest.fixture
def admin_api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[SimpleNamespace]:
    source = Path(__file__).resolve().parents[1] / "config"
    target = tmp_path / "config"
    source.mkdir(exist_ok=True)
    target.mkdir()
    for path in source.glob("*.yaml"):
        (target / path.name).write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setenv("PAYLINK_CONFIG_DIR", str(target))
    clear_config_cache()
    deps.reset_runtime()
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_session() -> Iterator[Session]:
        with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_session
    try:
        yield SimpleNamespace(client=TestClient(app), factory=factory, config_dir=target)
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
        clear_config_cache()
        deps.reset_runtime()


def test_admin_can_update_limits_without_a_restart(admin_api: SimpleNamespace) -> None:
    response = admin_api.client.patch(
        "/admin/config/limits",
        headers=_admin(),
        json={
            "single_payment": {"minimum": "10.00", "maximum": "500.00"},
            "daily": {"basic": "2500.00", "verified": "20000.00"},
        },
    )

    assert response.status_code == 200
    loaded = get_config()
    assert loaded.decimal("limits.single_payment.minimum") == Decimal("10.00")
    assert loaded.decimal("limits.single_payment.maximum") == Decimal("500.00")
    assert loaded.decimal("limits.daily.basic") == Decimal("2500.00")
    assert "500.00" in (admin_api.config_dir / "limits.yaml").read_text(encoding="utf-8")

    context = PaymentContext(
        customer_id=__import__("uuid").uuid4(),
        wallet_id=__import__("uuid").uuid4(),
        amount=Decimal("5.00"),
        fee=Decimal("0.00"),
        verification_level="basic",
        now=__import__("datetime").datetime.now(__import__("datetime").UTC),
        payments_in_window=1,
        daily_total=Decimal("0.00"),
        account_blocked_until=None,
    )
    rejection = FraudChain.from_config(loaded).evaluate(context)
    assert rejection is not None and "minimum of 10.00" in rejection.reason

    with admin_api.factory() as session:
        reasons = list(session.scalars(select(AuditRecord.reason)))
    assert "Limit configuration updated" in reasons


def test_admin_can_update_fee_rules_and_runtime_reloads(admin_api: SimpleNamespace) -> None:
    before = deps.get_runtime()
    response = admin_api.client.patch(
        "/admin/config/fees",
        headers=_admin(),
        json={
            "rules": {"electroco": {"type": "fixed", "amount": "3.00"}},
            "commission_rate": "0.50",
            "promotion": {
                "biller_key": "aquaco",
                "starts_at": "2026-12-01T00:00:00+00:00",
                "ends_at": "2026-12-31T23:59:59+00:00",
                "fee": "0.00",
            },
        },
    )

    assert response.status_code == 200
    assert response.json()["rules"]["electroco"] == {"type": "fixed", "amount": "3.00"}
    after = deps.get_runtime()
    assert after is not before
    engine = FeeEngine(after.config)
    quote = engine.quote("electroco", Decimal("100.00"))
    assert quote.service_fee == Decimal("3.00")
    assert engine.commission(Decimal("10.00")) == Decimal("5.00")
    with admin_api.factory() as session:
        reasons = list(session.scalars(select(AuditRecord.reason)))
    assert "Fee configuration updated" in reasons


def test_config_endpoints_require_admin_and_reject_invalid_values(
    admin_api: SimpleNamespace,
) -> None:
    client = admin_api.client
    assert client.get("/admin/config").status_code == 401
    invalid_limits = client.patch(
        "/admin/config/limits",
        headers=_admin(),
        json={"single_payment": {"minimum": "100.00", "maximum": "50.00"}},
    )
    invalid_fee = client.patch(
        "/admin/config/fees",
        headers=_admin(),
        json={"rules": {"electroco": {"type": "fixed", "amount": "-1.00"}}},
    )

    assert invalid_limits.status_code == 422
    assert invalid_fee.status_code == 422
    assert client.get("/admin/config", headers=_admin()).status_code == 200
