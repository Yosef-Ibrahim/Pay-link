"""Biller resilience: bounded retry with backoff and jitter, plus a breaker.

The important property is the one that protects money: a payment call that may
already have moved money is never retried unless the biller contract says it is
idempotent by reference.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from support import fund_wallet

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
from paylink.modules.biller_integration.errors import (
    BillerProtocolError,
    BillerTransportError,
    BillerUnavailableError,
)
from paylink.modules.biller_integration.factory import BillerAdapterFactory
from paylink.modules.biller_integration.resilience import (
    CLOSED,
    HALF_OPEN,
    OPEN,
    BillerCallGuard,
    CircuitBreaker,
    CircuitOpenError,
    RetryPolicy,
    is_retryable,
)
from paylink.modules.payment_processing.models import PaymentRecord
from paylink.runtime import Runtime

ADMIN_TOKEN = "test-admin-token"
PASSWORD = "customer-password-1"


class FakeClock:
    """A clock the test moves by hand, for the breaker cool-down."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FakeSleep:
    """Records the delays the retry policy asked for, and never really waits."""

    def __init__(self) -> None:
        self.delays: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.delays.append(seconds)


class ScriptedAdapter:
    """An adapter whose first ``failures`` payment calls raise, then succeed."""

    def __init__(self) -> None:
        self.result = PaymentResult(PaymentOutcome.COMPLETED, "E-1")
        self.pay_calls = 0
        self.inquiry_calls = 0
        self.failures = 0
        self.error: Exception = BillerUnavailableError("Biller could not be reached")
        self.inquiry_error: Exception | None = None
        self.inquiry_failures = 0

    async def inquire(self, request: object) -> InquiryResult:
        self.inquiry_calls += 1
        if self.inquiry_error is not None and self.inquiry_calls <= self.inquiry_failures:
            raise self.inquiry_error
        return InquiryResult(Decimal("350.00"), "E-INQ")

    async def pay(self, request: object) -> PaymentResult:
        self.pay_calls += 1
        if self.pay_calls <= self.failures:
            raise self.error
        return self.result

    async def query(self, biller_reference: str) -> PaymentResult:
        return self.result


def _policy(**overrides: object) -> RetryPolicy:
    defaults: dict[str, object] = {
        "max_attempts": 3,
        "base_delay_ms": 200,
        "max_delay_ms": 2000,
        "jitter_ratio": 0.5,
        "retryable_statuses": frozenset({429, 500, 502, 503, 504}),
    }
    defaults.update(overrides)
    return RetryPolicy(**defaults)  # type: ignore[arg-type]


def _breaker(clock: FakeClock | None = None, **overrides: object) -> CircuitBreaker:
    defaults: dict[str, object] = {
        "failure_threshold": 3,
        "open_seconds": 20.0,
        "half_open_max_calls": 1,
        "half_open_successes": 1,
    }
    defaults.update(overrides)
    return CircuitBreaker(clock=(clock or FakeClock()), **defaults)  # type: ignore[arg-type]


# --------------------------------------------------------------------------- #
# the policy itself
# --------------------------------------------------------------------------- #


def test_backoff_doubles_and_stays_inside_the_jitter_band() -> None:
    policy = _policy()

    earliest = [policy.delay_seconds(attempt, lambda: 0.0) for attempt in (1, 2, 3, 4)]
    latest = [policy.delay_seconds(attempt, lambda: 1.0) for attempt in (1, 2, 3, 4)]

    assert earliest == [0.1, 0.2, 0.4, 0.8]
    assert latest == [0.3, 0.6, 1.2, 2.0]  # capped at max_delay_ms
    assert earliest[0] < policy.delay_seconds(1, lambda: 0.5) < latest[0]


def test_only_the_documented_failures_are_retryable() -> None:
    policy = _policy()

    assert is_retryable(BillerUnavailableError("refused"), policy)
    assert is_retryable(BillerTransportError("dropped"), policy)
    assert is_retryable(BillerProtocolError("HTTP 503", status_code=503), policy)
    assert is_retryable(BillerProtocolError("HTTP 429", status_code=429), policy)
    assert not is_retryable(BillerProtocolError("HTTP 422", status_code=422), policy)
    assert not is_retryable(BillerProtocolError("no status"), policy)
    assert not is_retryable(CircuitOpenError("open"), policy)


def test_the_breaker_opens_then_half_opens_then_closes() -> None:
    clock = FakeClock()
    breaker = _breaker(clock, failure_threshold=2, open_seconds=10)

    breaker.record_failure("electroco")
    assert breaker.state("electroco") == CLOSED
    breaker.record_failure("electroco")
    assert breaker.state("electroco") == OPEN
    assert not breaker.allow("electroco")

    clock.advance(10)
    assert breaker.state("electroco") == HALF_OPEN
    assert breaker.allow("electroco")  # the probe
    assert not breaker.allow("electroco")  # only one probe at a time

    breaker.record_success("electroco")
    assert breaker.state("electroco") == CLOSED
    assert breaker.allow("electroco")


def test_a_failed_probe_reopens_the_breaker_for_another_cool_down() -> None:
    clock = FakeClock()
    breaker = _breaker(clock, failure_threshold=1, open_seconds=10)

    breaker.record_failure("aquaco")
    clock.advance(10)
    assert breaker.allow("aquaco")
    breaker.record_failure("aquaco")

    assert breaker.state("aquaco") == OPEN
    assert not breaker.allow("aquaco")
    clock.advance(10)
    assert breaker.state("aquaco") == HALF_OPEN


def test_the_guard_retries_a_read_only_call_and_reports_the_delays() -> None:
    sleep = FakeSleep()
    guard = BillerCallGuard(
        retry=_policy(),
        breaker=_breaker(),
        payment_retry_safe={"electroco": True},
        sleep=sleep,
        random_source=lambda: 0.5,
    )
    adapter = ScriptedAdapter()
    adapter.inquiry_error = BillerTransportError("answer never came")
    adapter.inquiry_failures = 1

    result = asyncio.run(guard.inquire("electroco", lambda: adapter.inquire(object())))

    assert result.amount == Decimal("350.00")
    assert adapter.inquiry_calls == 2
    assert len(sleep.delays) == 1
    assert 0.1 <= sleep.delays[0] <= 0.3


def test_the_guard_stops_after_max_attempts_and_counts_one_failure() -> None:
    sleep = FakeSleep()
    clock = FakeClock()
    guard = BillerCallGuard(
        retry=_policy(max_attempts=3),
        breaker=_breaker(clock, failure_threshold=1),
        payment_retry_safe={"electroco": True},
        sleep=sleep,
        random_source=lambda: 0.5,
    )
    adapter = ScriptedAdapter()
    adapter.inquiry_error = BillerUnavailableError("refused")
    adapter.inquiry_failures = 99

    with pytest.raises(BillerUnavailableError):
        asyncio.run(guard.inquire("electroco", lambda: adapter.inquire(object())))

    assert adapter.inquiry_calls == 3
    assert len(sleep.delays) == 2
    assert guard.breaker_state("electroco") == OPEN


def test_a_payment_is_retried_when_the_biller_contract_is_idempotent() -> None:
    guard = BillerCallGuard(
        retry=_policy(),
        breaker=_breaker(),
        payment_retry_safe={"electroco": True},
        sleep=FakeSleep(),
        random_source=lambda: 0.5,
    )
    adapter = ScriptedAdapter()
    adapter.failures = 2

    result = asyncio.run(guard.pay("electroco", lambda: adapter.pay(object())))

    assert result.outcome is PaymentOutcome.COMPLETED
    assert adapter.pay_calls == 3


def test_a_payment_is_not_retried_when_the_contract_is_not_idempotent() -> None:
    guard = BillerCallGuard(
        retry=_policy(),
        breaker=_breaker(),
        payment_retry_safe={"aquaco": False},
        sleep=FakeSleep(),
        random_source=lambda: 0.5,
    )
    adapter = ScriptedAdapter()
    adapter.failures = 2
    adapter.error = BillerTransportError("answer never came")

    with pytest.raises(BillerTransportError):
        asyncio.run(guard.pay("aquaco", lambda: adapter.pay(object())))

    assert adapter.pay_calls == 1


def test_a_refused_connection_is_retried_even_for_a_payment() -> None:
    """The request never left, so nothing can have moved: always safe."""
    guard = BillerCallGuard(
        retry=_policy(),
        breaker=_breaker(),
        payment_retry_safe={"aquaco": False},
        sleep=FakeSleep(),
        random_source=lambda: 0.5,
    )
    adapter = ScriptedAdapter()
    adapter.failures = 1
    adapter.error = BillerUnavailableError("connection refused")

    result = asyncio.run(guard.pay("aquaco", lambda: adapter.pay(object())))

    assert result.outcome is PaymentOutcome.COMPLETED
    assert adapter.pay_calls == 2


def test_an_unknown_outcome_is_never_retried_and_counts_as_a_failure() -> None:
    guard = BillerCallGuard(
        retry=_policy(),
        breaker=_breaker(failure_threshold=1),
        payment_retry_safe={"electroco": True},
        sleep=FakeSleep(),
        random_source=lambda: 0.5,
    )
    adapter = ScriptedAdapter()
    adapter.result = PaymentResult(PaymentOutcome.UNKNOWN, None)

    result = asyncio.run(guard.pay("electroco", lambda: adapter.pay(object())))

    assert result.outcome is PaymentOutcome.UNKNOWN
    assert adapter.pay_calls == 1
    assert guard.breaker_state("electroco") == OPEN


# --------------------------------------------------------------------------- #
# the same behaviour through the running API
# --------------------------------------------------------------------------- #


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
    adapter = ScriptedAdapter()
    sleep = FakeSleep()
    clock = FakeClock()
    guard = BillerCallGuard(
        retry=RetryPolicy.from_config(config),
        breaker=CircuitBreaker.from_config(config, clock=clock),
        payment_retry_safe={"electroco": True, "aquaco": False},
        sleep=sleep,
        random_source=lambda: 0.5,
    )
    runtime = Runtime(
        config=config,
        adapters=BillerAdapterFactory({"electroco": adapter, "aquaco": adapter}),
        senders={},
        biller_calls=guard,
    )

    def override_session() -> Iterator[Session]:
        with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_session
    app.dependency_overrides[get_runtime] = lambda: runtime
    try:
        yield SimpleNamespace(
            client=TestClient(app),
            adapter=adapter,
            runtime=runtime,
            factory=factory,
            guard=guard,
            sleep=sleep,
            clock=clock,
        )
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def _admin() -> dict[str, str]:
    return {"X-Admin-Token": ADMIN_TOKEN}


def _customer_with_wallet(api: SimpleNamespace) -> tuple[str, str, dict[str, str]]:
    registered = api.client.post("/customers", json={"password": PASSWORD}).json()
    wallet = api.client.post(
        "/wallets",
        headers=_admin(),
        json={"owner_type": "customer", "owner_id": registered["id"]},
    ).json()
    assert fund_wallet(api.client, wallet, "500.00", headers=_admin()).status_code == 201
    return (
        registered["id"],
        wallet["id"],
        {"Authorization": f"Bearer {registered['access_token']}"},
    )


def _service(api: SimpleNamespace, adapter_key: str = "electroco") -> str:
    api.client.post(
        "/admin/billers",
        headers=_admin(),
        json={"name": adapter_key.title(), "adapter_key": adapter_key},
    )
    service = api.client.post(
        f"/admin/billers/{adapter_key}/services",
        headers=_admin(),
        json={
            "name": "Bill",
            "minimum_amount": "5.00",
            "maximum_amount": "10000.00",
            "required_inputs": [{"field_name": "meter_number", "data_type": "string"}],
        },
    ).json()
    return service["id"]


def _pay(api: SimpleNamespace, customer_id: str, service_id: str, headers: dict[str, str]):
    return api.client.post(
        "/payments",
        headers=headers,
        json={
            "customer_id": customer_id,
            "service_id": service_id,
            "amount": "100.00",
            "customer_inputs": {"meter_number": "12345"},
        },
    )


def test_a_payment_that_hits_a_refused_connection_is_retried_in_the_app(
    api: SimpleNamespace,
) -> None:
    customer_id, wallet_id, headers = _customer_with_wallet(api)
    service_id = _service(api)
    api.adapter.failures = 1
    api.adapter.error = BillerUnavailableError("connection refused")

    response = _pay(api, customer_id, service_id, headers)

    assert response.status_code == 201
    assert response.json()["state"] == "completed"
    assert api.adapter.pay_calls == 2
    assert len(api.sleep.delays) == 1
    assert api.client.get(f"/wallets/{wallet_id}", headers=headers).json()["total"] == "397.50"


def test_the_breaker_opens_and_the_next_payments_fail_fast(api: SimpleNamespace) -> None:
    customer_id, wallet_id, headers = _customer_with_wallet(api)
    service_id = _service(api)
    api.adapter.failures = 99
    api.adapter.error = BillerUnavailableError("biller is down")
    threshold = 3

    answers = [_pay(api, customer_id, service_id, headers) for _ in range(threshold + 1)]

    assert all(answer.status_code == 201 for answer in answers)
    assert [answer.json()["state"] for answer in answers] == ["unknown"] * (threshold + 1)
    assert answers[-1].json()["reason"] == ("Biller is failing fast: the circuit breaker is open")
    assert api.guard.breaker_state("electroco") == OPEN
    # The fourth payment never reached the adapter: three calls, three attempts each.
    assert api.adapter.pay_calls == threshold * 3
    # Every one of the four payments is Unknown, so its money stays held until
    # the re-query worker hears from the biller again.
    assert api.client.get(f"/wallets/{wallet_id}", headers=headers).json()["held"] == "410.00"
    assert api.client.get(f"/wallets/{wallet_id}", headers=headers).json()["available"] == "90.00"
    with api.factory() as session:
        assert len(list(session.scalars(select(PaymentRecord)))) == threshold + 1
        wallet_entries = list(
            session.scalars(
                select(LedgerEntryRecord).where(LedgerEntryRecord.wallet_id.is_not(None))
            )
        )
        assert len(wallet_entries) == 1 + threshold + 1


def test_the_breaker_half_opens_after_the_cool_down_and_closes_on_a_good_answer(
    api: SimpleNamespace,
) -> None:
    customer_id, _, headers = _customer_with_wallet(api)
    service_id = _service(api)
    api.adapter.failures = 99
    api.adapter.error = BillerUnavailableError("biller is down")
    for _ in range(3):
        _pay(api, customer_id, service_id, headers)
    assert api.guard.breaker_state("electroco") == OPEN
    calls_while_open = api.adapter.pay_calls

    api.clock.advance(20)  # open_seconds from config/resilience.yaml
    api.adapter.failures = 0
    recovered = _pay(api, customer_id, service_id, headers)

    assert api.guard.breaker_state("electroco") == CLOSED
    assert recovered.json()["state"] == "completed"
    assert api.adapter.pay_calls == calls_while_open + 1


def test_an_inquiry_is_retried_but_a_4xx_is_not(api: SimpleNamespace) -> None:
    _customer_with_wallet(api)
    _service(api)
    api.adapter.inquiry_error = BillerTransportError("answer never came")
    api.adapter.inquiry_failures = 1

    retried = api.client.post(
        "/inquiries",
        json={"biller_key": "electroco", "customer_inputs": {"meter_number": "12345"}},
    )
    assert retried.status_code == 200
    assert api.adapter.inquiry_calls == 2

    api.adapter.inquiry_error = BillerProtocolError("Biller returned HTTP 422", status_code=422)
    api.adapter.inquiry_failures = 99
    refused = api.client.post(
        "/inquiries",
        json={"biller_key": "electroco", "customer_inputs": {"meter_number": "12345"}},
    )
    assert refused.status_code == 502
    assert api.adapter.inquiry_calls == 3  # one attempt, no retry


def test_the_breaker_open_answer_for_an_inquiry_is_503(api: SimpleNamespace) -> None:
    _customer_with_wallet(api)
    _service(api)
    api.adapter.inquiry_error = BillerUnavailableError("biller is down")
    api.adapter.inquiry_failures = 99
    for _ in range(3):
        api.client.post(
            "/inquiries",
            json={"biller_key": "electroco", "customer_inputs": {"meter_number": "12345"}},
        )
    calls = api.adapter.inquiry_calls

    open_circuit = api.client.post(
        "/inquiries",
        json={"biller_key": "electroco", "customer_inputs": {"meter_number": "12345"}},
    )

    assert open_circuit.status_code == 503
    assert "circuit" in open_circuit.json()["detail"]
    assert api.adapter.inquiry_calls == calls


def test_the_numbers_come_from_the_configuration(api: SimpleNamespace, config: Config) -> None:
    retry = RetryPolicy.from_config(config)
    breaker = CircuitBreaker.from_config(config)

    assert retry.max_attempts == 3
    assert retry.base_delay_ms == 200
    assert retry.max_delay_ms == 2000
    assert retry.retryable_statuses == frozenset({429, 500, 502, 503, 504})
    assert breaker.state("electroco") == CLOSED
    assert config.value("resilience.circuit_breaker.open_seconds") == 20
    assert config.value("billers.electroco.payment_retry_safe") is True
    assert config.value("billers.aquaco.payment_retry_safe") is False
