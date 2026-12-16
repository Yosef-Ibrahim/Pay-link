"""P3 payment flow tests, including hard cases 1, 2, 3 and 6."""

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import paylink.models  # noqa: F401  (registers every table)
from paylink.audit import AuditRecord
from paylink.config import Config
from paylink.events import EventBus, PaymentCompleted, PaymentFailed, PaymentUnknown
from paylink.modules.accounts_wallet.models import AgentRecord, CustomerRecord
from paylink.modules.accounts_wallet.service import WalletService
from paylink.modules.biller_catalog.models import BillerRecord, BillerServiceRecord
from paylink.modules.biller_integration.contracts import PaymentOutcome, PaymentResult
from paylink.modules.biller_integration.errors import BillerTransportError
from paylink.modules.biller_integration.factory import BillerAdapterFactory
from paylink.modules.payment_processing.idempotency import IdempotencyConflict
from paylink.modules.payment_processing.models import PaymentRecord
from paylink.modules.payment_processing.service import (
    CustomerNotFound,
    NewPayment,
    PaymentService,
    ServiceNotAvailable,
)
from paylink.modules.payment_processing.states import PaymentState

NOW = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)


class StubAdapter:
    def __init__(self, result: PaymentResult) -> None:
        self.result = result
        self.pay_calls = 0
        self.query_calls = 0

    async def inquire(self, request: object) -> object:
        raise NotImplementedError

    async def pay(self, request: object) -> PaymentResult:
        self.pay_calls += 1
        return self.result

    async def query(self, biller_reference: str) -> PaymentResult:
        self.query_calls += 1
        return self.result


@dataclass
class Seeded:
    customer_id: UUID
    wallet_id: UUID
    service_id: UUID
    adapter: StubAdapter
    bus: EventBus
    service: PaymentService


def _seed(
    session: Session,
    config: Config,
    result: PaymentResult,
    *,
    balance: Decimal = Decimal("500.00"),
) -> Seeded:
    customer = CustomerRecord(verification_level="basic", status="active")
    session.add(customer)
    session.flush()
    wallets = WalletService(session)
    wallet = wallets.open_wallet(owner_type="customer", owner_id=customer.id)
    wallets.top_up(wallet.id, balance)
    biller = BillerRecord(name="ElectroCo", adapter_key="electroco", active=True)
    session.add(biller)
    session.flush()
    service = BillerServiceRecord(
        biller_id=biller.id,
        name="Electricity",
        minimum_amount=Decimal("5.00"),
        maximum_amount=Decimal("10000.00"),
        active=True,
    )
    session.add(service)
    session.flush()
    adapter = StubAdapter(result)
    bus = EventBus()
    payment_service = PaymentService(
        session,
        config=config,
        adapters=BillerAdapterFactory({"electroco": adapter}),
        bus=bus,
        clock=lambda: NOW,
    )
    return Seeded(customer.id, wallet.id, service.id, adapter, bus, payment_service)


def _new(seeded: Seeded, amount: str = "100.00", **extra: object) -> NewPayment:
    return NewPayment(
        customer_id=seeded.customer_id,
        service_id=seeded.service_id,
        amount=Decimal(amount),
        customer_inputs={},
        **extra,  # type: ignore[arg-type]
    )


def _balance(session: Session, seeded: Seeded):
    return WalletService(session).balance(seeded.wallet_id)


def test_completed_payment_captures_the_hold(session: Session, config: Config) -> None:
    seeded = _seed(session, config, PaymentResult(PaymentOutcome.COMPLETED, "E-1"))

    view = asyncio.run(seeded.service.create(_new(seeded)))

    assert view.state is PaymentState.COMPLETED
    assert view.fee == Decimal("2.50")
    assert view.biller_reference == "E-1"
    assert _balance(session, seeded).total == Decimal("397.50")
    assert _balance(session, seeded).held == Decimal("0.00")


def test_completed_payment_publishes_the_completed_event(session: Session, config: Config) -> None:
    seeded = _seed(session, config, PaymentResult(PaymentOutcome.COMPLETED, "E-1"))
    seen: list[PaymentCompleted] = []
    seeded.bus.subscribe(PaymentCompleted, seen.append)

    asyncio.run(seeded.service.create(_new(seeded)))

    assert len(seen) == 1
    assert seen[0].fee == Decimal("2.50")


def test_hard_case_1_same_key_twice_is_one_charge(session: Session, config: Config) -> None:
    seeded = _seed(session, config, PaymentResult(PaymentOutcome.COMPLETED, "E-1"))
    request = _new(seeded, idempotency_key="retry-key")

    first = asyncio.run(seeded.service.create(request))
    second = asyncio.run(seeded.service.create(request))

    assert second.reference == first.reference
    assert second.state is PaymentState.COMPLETED
    assert seeded.adapter.pay_calls == 1
    assert session.scalar(select(func.count()).select_from(PaymentRecord)) == 1
    assert _balance(session, seeded).total == Decimal("397.50")


def test_same_key_with_different_data_is_a_conflict(session: Session, config: Config) -> None:
    seeded = _seed(session, config, PaymentResult(PaymentOutcome.COMPLETED, "E-1"))
    asyncio.run(seeded.service.create(_new(seeded, idempotency_key="conflict-key")))

    try:
        asyncio.run(seeded.service.create(_new(seeded, "150.00", idempotency_key="conflict-key")))
    except IdempotencyConflict:
        pass
    else:
        raise AssertionError("A reused key with new data must be a conflict")
    assert seeded.adapter.pay_calls == 1


def test_hard_case_2_slow_biller_keeps_money_held(session: Session, config: Config) -> None:
    seeded = _seed(session, config, PaymentResult(PaymentOutcome.UNKNOWN, None))
    told: list[PaymentUnknown] = []
    seeded.bus.subscribe(PaymentUnknown, told.append)

    view = asyncio.run(seeded.service.create(_new(seeded)))

    assert view.state is PaymentState.UNKNOWN
    balance = _balance(session, seeded)
    assert balance.held == Decimal("102.50")
    assert balance.available == Decimal("397.50")
    assert len(told) == 1


def test_hard_case_3_refusal_releases_the_hold(session: Session, config: Config) -> None:
    seeded = _seed(
        session,
        config,
        PaymentResult(PaymentOutcome.FAILED, "A-1", "Payment exceeds bill amount"),
    )
    failed: list[PaymentFailed] = []
    seeded.bus.subscribe(PaymentFailed, failed.append)

    view = asyncio.run(seeded.service.create(_new(seeded)))

    assert view.state is PaymentState.REFUNDED
    balance = _balance(session, seeded)
    assert balance.total == Decimal("500.00")
    assert balance.held == Decimal("0.00")
    assert failed[0].reason == "Payment exceeds bill amount"


def test_insufficient_funds_rejects_without_a_biller_call(session: Session, config: Config) -> None:
    seeded = _seed(
        session,
        config,
        PaymentResult(PaymentOutcome.COMPLETED, "E-1"),
        balance=Decimal("50.00"),
    )

    view = asyncio.run(seeded.service.create(_new(seeded)))

    assert view.state is PaymentState.REJECTED
    assert "Insufficient funds" in (view.reason or "")
    assert seeded.adapter.pay_calls == 0


def test_amount_below_the_minimum_is_rejected(session: Session, config: Config) -> None:
    seeded = _seed(session, config, PaymentResult(PaymentOutcome.COMPLETED, "E-1"))

    view = asyncio.run(seeded.service.create(_new(seeded, "4.99")))

    assert view.state is PaymentState.REJECTED
    assert "minimum" in (view.reason or "")
    assert _balance(session, seeded).held == Decimal("0.00")


def test_velocity_blocks_the_sixth_payment_for_ten_minutes(
    session: Session, config: Config
) -> None:
    seeded = _seed(session, config, PaymentResult(PaymentOutcome.COMPLETED, "E-1"))
    for _ in range(5):
        assert asyncio.run(seeded.service.create(_new(seeded, "5.00"))).state is (
            PaymentState.COMPLETED
        )

    view = asyncio.run(seeded.service.create(_new(seeded, "5.00")))

    assert view.state is PaymentState.REJECTED
    assert "velocity" in (view.reason or "").lower()
    customer = session.get(CustomerRecord, seeded.customer_id)
    assert customer is not None
    assert customer.blocked_until is not None
    assert customer.blocked_until.replace(tzinfo=UTC) == NOW + timedelta(minutes=10)


def test_hard_case_6_duplicate_callback_completes_once(session: Session, config: Config) -> None:
    seeded = _seed(session, config, PaymentResult(PaymentOutcome.ACCEPTED, "T-1"))

    view = asyncio.run(seeded.service.create(_new(seeded)))
    assert view.state is PaymentState.SENT_TO_BILLER
    assert _balance(session, seeded).held == Decimal("102.50")

    first = seeded.service.handle_callback(
        biller_key="electroco",
        biller_reference="T-1",
        outcome=PaymentOutcome.COMPLETED,
    )
    second = seeded.service.handle_callback(
        biller_key="electroco",
        biller_reference="T-1",
        outcome=PaymentOutcome.COMPLETED,
    )

    assert first.state is PaymentState.COMPLETED
    assert second.state is PaymentState.COMPLETED
    assert _balance(session, seeded).total == Decimal("397.50")
    assert _balance(session, seeded).held == Decimal("0.00")
    duplicates = session.scalars(
        select(AuditRecord).where(AuditRecord.reason.like("Duplicate callback ignored%"))
    ).all()
    assert len(duplicates) == 1


def test_agent_payment_credits_forty_percent_commission(session: Session, config: Config) -> None:
    seeded = _seed(session, config, PaymentResult(PaymentOutcome.COMPLETED, "E-1"))
    agent = AgentRecord(status="active")
    session.add(agent)
    session.flush()
    wallets = WalletService(session)
    agent_wallet = wallets.open_wallet(owner_type="agent", owner_id=agent.id)
    wallets.top_up(agent_wallet.id, Decimal("500.00"))

    view = asyncio.run(seeded.service.create(_new(seeded, agent_id=agent.id)))

    assert view.state is PaymentState.COMPLETED
    balance = wallets.balance(agent_wallet.id)
    assert balance.total == Decimal("398.50")
    assert balance.held == Decimal("0.00")


def test_biller_error_becomes_unknown_and_keeps_the_hold(session: Session, config: Config) -> None:
    class FailingAdapter(StubAdapter):
        async def pay(self, request: object) -> PaymentResult:
            raise BillerTransportError("biller is down")

    seeded = _seed(session, config, PaymentResult(PaymentOutcome.COMPLETED, "E-1"))
    failing = PaymentService(
        session,
        config=config,
        adapters=BillerAdapterFactory({"electroco": FailingAdapter(seeded.adapter.result)}),
        bus=EventBus(),
        clock=lambda: NOW,
    )

    view = asyncio.run(failing.create(_new(seeded)))

    assert view.state is PaymentState.UNKNOWN
    assert view.reason == "Biller response could not be read"
    assert _balance(session, seeded).held == Decimal("102.50")


def test_unknown_customer_and_inactive_service_are_rejected(
    session: Session, config: Config
) -> None:
    seeded = _seed(session, config, PaymentResult(PaymentOutcome.COMPLETED, "E-1"))

    with pytest.raises(CustomerNotFound):
        asyncio.run(
            seeded.service.create(
                NewPayment(
                    customer_id=uuid4(),
                    service_id=seeded.service_id,
                    amount=Decimal("100.00"),
                    customer_inputs={},
                )
            )
        )

    service = session.get(BillerServiceRecord, seeded.service_id)
    assert service is not None
    service.active = False
    session.flush()
    with pytest.raises(ServiceNotAvailable):
        asyncio.run(seeded.service.create(_new(seeded)))
