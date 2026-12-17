"""The five demo subcommands, run the way the discussion script runs them.

Every test goes through ``cli.main(["demo", ...])`` against the real app, so a
mode that stops at its first top-up fails here instead of in the lab.
"""

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import paylink.models  # noqa: F401  (registers every table)
from paylink import cli, demo
from paylink.config import Config
from paylink.database import Base, get_db_session
from paylink.deps import get_runtime
from paylink.main import app
from paylink.modules.biller_integration.contracts import (
    InquiryResult,
    PaymentOutcome,
    PaymentResult,
)
from paylink.modules.biller_integration.errors import BillerTransportError
from paylink.modules.biller_integration.factory import BillerAdapterFactory
from paylink.modules.biller_integration.resilience import (
    BillerCallGuard,
    CircuitBreaker,
    RetryPolicy,
)
from paylink.runtime import Runtime

ADMIN_TOKEN = "test-admin-token"
ADMIN = {"X-Admin-Token": ADMIN_TOKEN}


class DemoAdapter:
    """One mock biller for every demo: it answers, or it is down, on demand."""

    def __init__(self) -> None:
        self.down = False
        self.query_calls = 0

    async def inquire(self, request: object) -> InquiryResult:
        if self.down:
            raise BillerTransportError("biller is down")
        return InquiryResult(Decimal("350.00"), "E-INQ")

    async def pay(self, request: object) -> PaymentResult:
        if self.down:
            raise BillerTransportError("biller is down")
        return PaymentResult(PaymentOutcome.COMPLETED, "E-PAY")

    async def query(self, biller_reference: str) -> PaymentResult:
        self.query_calls += 1
        return PaymentResult(PaymentOutcome.COMPLETED, biller_reference)


class DemoClient:
    """``httpx.Client`` as the CLI uses it, backed by the app's TestClient."""

    def __init__(self, client: TestClient) -> None:
        self._client = client

    def __enter__(self) -> DemoClient:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def get(self, path: str, **kwargs: Any) -> Any:
        return self._client.get(path, **kwargs)

    def post(self, path: str, **kwargs: Any) -> Any:
        return self._client.post(path, **kwargs)


class FakeTime:
    """``time`` for the cool-down wait: the sleep is recorded, never taken."""

    def __init__(self) -> None:
        self.slept: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)

    def monotonic(self) -> float:
        return 0.0


async def _no_sleep(_seconds: float) -> None:
    return None


@pytest.fixture
def demo_api(config: Config, monkeypatch: pytest.MonkeyPatch) -> Iterator[SimpleNamespace]:
    monkeypatch.setenv("PAYLINK_ADMIN_TOKEN", ADMIN_TOKEN)
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    adapter = DemoAdapter()
    # The retry delays are the one thing the demos should not actually wait for.
    guard = BillerCallGuard(
        retry=RetryPolicy.from_config(config),
        breaker=CircuitBreaker.from_config(config),
        payment_retry_safe={"electroco": True},
        sleep=_no_sleep,
        random_source=lambda: 0.5,
    )
    runtime = Runtime(
        config=config,
        adapters=BillerAdapterFactory({"electroco": adapter}),
        senders={},
        biller_calls=guard,
    )

    def override_session() -> Iterator[Session]:
        with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_session
    app.dependency_overrides[get_runtime] = lambda: runtime
    client = TestClient(app)
    monkeypatch.setattr(cli.httpx, "Client", lambda base_url, timeout: DemoClient(client))
    try:
        client.post(
            "/admin/billers",
            headers=ADMIN,
            json={"name": "ElectroCo", "adapter_key": "electroco"},
        )
        client.post(
            "/admin/billers/electroco/services",
            headers=ADMIN,
            json={
                "name": "Electricity",
                "minimum_amount": "5.00",
                "maximum_amount": "10000.00",
                "required_inputs": [{"field_name": "meter_number", "data_type": "string"}],
            },
        )
        yield SimpleNamespace(client=client, adapter=adapter, runtime=runtime, factory=factory)
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def _run(mode: str, capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    code = cli.main(["--base-url", "http://api", "demo", mode, "--admin-token", ADMIN_TOKEN])
    return code, capsys.readouterr().out


def test_demo_auth_runs_every_check(
    demo_api: SimpleNamespace, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = _run("auth", capsys)

    assert code == 0
    assert "[MISMATCH]" not in output
    assert "alice reads bob's record" in output
    assert "alice tops up bob's wallet" in output


def test_demo_idempotency_tops_up_from_a_funding_source(
    demo_api: SimpleNamespace, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = _run("idempotency", capsys)

    assert code == 0
    assert "[MISMATCH]" not in output
    assert "a changed body is refused" in output
    # the ledger of the funded wallet: one hold and one capture, never a second charge
    assert "top_up" in output
    assert "hold" in output
    assert "capture" in output


def test_demo_breaker_fails_fast_and_keeps_the_holds(
    demo_api: SimpleNamespace, capsys: pytest.CaptureFixture[str]
) -> None:
    demo_api.adapter.down = True

    code, output = _run("breaker", capsys)

    assert code == 0
    assert "the biller is down" in output
    assert "fail fast" in output
    assert "state=unknown" in output


def test_demo_recover_completes_one_payment(
    demo_api: SimpleNamespace,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_time = FakeTime()
    monkeypatch.setattr(demo, "time", fake_time)

    code, output = _run("recover", capsys)

    assert code == 0
    assert fake_time.slept == [21]
    assert "state=completed" in output


def test_demo_funding_still_walks_every_outcome(
    demo_api: SimpleNamespace, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = _run("funding", capsys)

    assert code == 0
    assert "[MISMATCH]" not in output
    assert "the ledger reconciles" in output
