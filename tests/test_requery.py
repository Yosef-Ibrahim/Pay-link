"""The recovery worker: re-query of Unknown payments, and orphaned holds."""

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

import paylink.models  # noqa: F401  (registers every table)
from paylink.config import Config
from paylink.events import EventBus, PaymentFailed
from paylink.modules.accounts_wallet.models import CustomerRecord
from paylink.modules.accounts_wallet.service import WalletService
from paylink.modules.biller_catalog.models import BillerRecord, BillerServiceRecord
from paylink.modules.biller_integration.contracts import PaymentOutcome, PaymentResult
from paylink.modules.biller_integration.errors import BillerTransportError
from paylink.modules.biller_integration.factory import BillerAdapterFactory
from paylink.modules.payment_processing.models import PaymentRecord
from paylink.modules.payment_processing.requery import RequeryService
from paylink.modules.payment_processing.service import NewPayment, PaymentService
from paylink.modules.payment_processing.settlement import ORPHANED_HOLD_REASON
from paylink.modules.payment_processing.states import PaymentState

NOW = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)
ONE_MINUTE = timedelta(minutes=1)


class SequenceAdapter:
    def __init__(self, pay_result: PaymentResult, query_results: list[PaymentResult]) -> None:
        self.pay_result = pay_result
        self.query_results = list(query_results)
        self.query_calls = 0

    async def inquire(self, request: object) -> object:
        raise NotImplementedError

    async def pay(self, request: object) -> PaymentResult:
        return self.pay_result

    async def query(self, biller_reference: str) -> PaymentResult:
        self.query_calls += 1
        if self.query_results:
            return self.query_results.pop(0)
        return PaymentResult(PaymentOutcome.UNKNOWN, biller_reference)


class FailingQueryAdapter(SequenceAdapter):
    async def query(self, biller_reference: str) -> PaymentResult:
        raise BillerTransportError("biller is down")


def _unknown_payment(
    session: Session,
    config: Config,
    query_results: list[PaymentResult],
    *,
    failing_query: bool = False,
) -> tuple[RequeryService, PaymentRecord, UUID, EventBus]:
    customer = CustomerRecord(verification_level="basic", status="active")
    session.add(customer)
    session.flush()
    wallets = WalletService(session)
    wallet = wallets.open_wallet(owner_type="customer", owner_id=customer.id)
    wallets.top_up(wallet.id, Decimal("500.00"))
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
    adapter: SequenceAdapter = (
        FailingQueryAdapter(PaymentResult(PaymentOutcome.UNKNOWN, None), query_results)
        if failing_query
        else SequenceAdapter(PaymentResult(PaymentOutcome.UNKNOWN, None), query_results)
    )
    bus = EventBus()
    factory = BillerAdapterFactory({"electroco": adapter})
    payment_service = PaymentService(
        session, config=config, adapters=factory, bus=bus, clock=lambda: NOW
    )
    asyncio.run(
        payment_service.create(
            NewPayment(
                customer_id=customer.id,
                service_id=service.id,
                amount=Decimal("100.00"),
                customer_inputs={},
            )
        )
    )
    payment = session.query(PaymentRecord).one()
    assert PaymentState(payment.state) is PaymentState.UNKNOWN
    requery = RequeryService(session, config=config, adapters=factory, bus=bus, clock=lambda: NOW)
    return requery, payment, wallet.id, bus


def test_nothing_is_requeried_before_the_first_offset(session: Session, config: Config) -> None:
    requery, _, _, _ = _unknown_payment(
        session, config, [PaymentResult(PaymentOutcome.COMPLETED, "E-1")]
    )

    assert asyncio.run(requery.run_due(NOW + timedelta(seconds=30))) == []


def test_unknown_is_requeried_after_one_minute_and_resolved(
    session: Session, config: Config
) -> None:
    requery, payment, wallet_id, _ = _unknown_payment(
        session, config, [PaymentResult(PaymentOutcome.COMPLETED, "E-1")]
    )

    outcomes = asyncio.run(requery.run_due(NOW + ONE_MINUTE))

    assert [outcome.state for outcome in outcomes] == [PaymentState.COMPLETED]
    balance = WalletService(session).balance(wallet_id)
    assert balance.total == Decimal("397.50")
    assert balance.held == Decimal("0.00")
    assert payment.state == PaymentState.COMPLETED


def test_requeries_follow_the_configured_offsets(session: Session, config: Config) -> None:
    requery, _, _, _ = _unknown_payment(
        session, config, [PaymentResult(PaymentOutcome.UNKNOWN, None)] * 5
    )

    assert len(asyncio.run(requery.run_due(NOW + ONE_MINUTE))) == 1
    assert asyncio.run(requery.run_due(NOW + timedelta(minutes=4))) == []
    assert len(asyncio.run(requery.run_due(NOW + timedelta(minutes=5)))) == 1
    assert len(asyncio.run(requery.run_due(NOW + timedelta(minutes=15)))) == 1
    assert asyncio.run(requery.run_due(NOW + timedelta(minutes=16))) == []


def test_a_refusal_on_requery_releases_the_hold(session: Session, config: Config) -> None:
    requery, payment, wallet_id, bus = _unknown_payment(
        session, config, [PaymentResult(PaymentOutcome.FAILED, None, "Bill not found")]
    )
    failed: list[PaymentFailed] = []
    bus.subscribe(PaymentFailed, failed.append)

    asyncio.run(requery.run_due(NOW + ONE_MINUTE))

    assert payment.state == PaymentState.REFUNDED
    balance = WalletService(session).balance(wallet_id)
    assert balance.total == Decimal("500.00")
    assert balance.held == Decimal("0.00")
    assert failed[0].reason == "Bill not found"


def test_a_biller_error_during_requery_keeps_the_payment_unknown(
    session: Session, config: Config
) -> None:
    requery, payment, wallet_id, _ = _unknown_payment(session, config, [], failing_query=True)

    outcomes = asyncio.run(requery.run_due(NOW + ONE_MINUTE))

    assert [outcome.state for outcome in outcomes] == [PaymentState.UNKNOWN]
    assert payment.state == PaymentState.UNKNOWN
    balance = WalletService(session).balance(wallet_id)
    assert balance.held == Decimal("102.50")


def test_requery_worker_is_a_registered_consumer() -> None:
    from paylink.worker import CONSUMERS

    assert "requery" in CONSUMERS


def test_worker_requery_tick_resolves_a_due_unknown_payment(
    session: Session, config: Config
) -> None:
    from paylink.modules.biller_integration.factory import BillerAdapterFactory
    from paylink.worker import requery_tick

    _, payment, wallet_id, _ = _unknown_payment(session, config, [])
    adapter = SequenceAdapter(
        PaymentResult(PaymentOutcome.UNKNOWN, None),
        [PaymentResult(PaymentOutcome.COMPLETED, "E-1")],
    )

    outcomes = requery_tick(
        session,
        config=config,
        adapters=BillerAdapterFactory({"electroco": adapter}),
        now=NOW + ONE_MINUTE,
    )

    assert [outcome.state for outcome in outcomes] == [PaymentState.COMPLETED]
    assert payment.state == PaymentState.COMPLETED
    assert WalletService(session).balance(wallet_id).held == Decimal("0.00")


def _held_payment(
    session: Session, config: Config, state: PaymentState, created_at: datetime = NOW
) -> tuple[RequeryService, PaymentRecord, UUID, EventBus, SequenceAdapter]:
    """A payment the process abandoned after the hold: money held, biller never asked."""
    customer = CustomerRecord(verification_level="basic", status="active")
    session.add(customer)
    session.flush()
    wallets = WalletService(session)
    wallet = wallets.open_wallet(owner_type="customer", owner_id=customer.id)
    wallets.top_up(wallet.id, Decimal("500.00"))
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
    payment = PaymentRecord(
        customer_id=customer.id,
        service_id=service.id,
        reference="PL-ORPHAN01",
        amount=Decimal("100.00"),
        fee=Decimal("2.50"),
        state=state,
        biller_key="electroco",
        created_at=created_at,
    )
    session.add(payment)
    session.flush()
    wallets.hold(wallet.id, Decimal("102.50"), payment_id=payment.id)
    session.commit()
    adapter = SequenceAdapter(PaymentResult(PaymentOutcome.UNKNOWN, None), [])
    bus = EventBus()
    requery = RequeryService(
        session,
        config=config,
        adapters=BillerAdapterFactory({"electroco": adapter}),
        bus=bus,
        clock=lambda: NOW,
    )
    return requery, payment, wallet.id, bus, adapter


def test_a_payment_stuck_in_funds_held_has_its_hold_released(
    session: Session, config: Config
) -> None:
    requery, payment, wallet_id, bus, adapter = _held_payment(
        session, config, PaymentState.FUNDS_HELD
    )
    failed: list[PaymentFailed] = []
    bus.subscribe(PaymentFailed, failed.append)

    outcomes = asyncio.run(requery.run_due(NOW + ONE_MINUTE))

    assert [(outcome.reference, outcome.state) for outcome in outcomes] == [
        ("PL-ORPHAN01", PaymentState.REFUNDED)
    ]
    assert payment.state == PaymentState.REFUNDED
    balance = WalletService(session).balance(wallet_id)
    assert balance.total == Decimal("500.00")
    assert balance.held == Decimal("0.00")
    assert adapter.query_calls == 0
    assert failed[0].reason == ORPHANED_HOLD_REASON


def test_a_hold_inside_the_grace_period_is_left_alone(session: Session, config: Config) -> None:
    requery, payment, wallet_id, _, _ = _held_payment(session, config, PaymentState.FUNDS_HELD)

    assert asyncio.run(requery.run_due(NOW + timedelta(seconds=30))) == []

    assert payment.state == PaymentState.FUNDS_HELD
    assert WalletService(session).balance(wallet_id).held == Decimal("102.50")


def test_a_payment_waiting_in_sent_to_biller_is_not_swept(session: Session, config: Config) -> None:
    """An asynchronous biller waits there for its callback, so it is not a stuck payment."""
    requery, payment, wallet_id, _, _ = _held_payment(session, config, PaymentState.SENT_TO_BILLER)

    assert asyncio.run(requery.run_due(NOW + timedelta(hours=1))) == []

    assert payment.state == PaymentState.SENT_TO_BILLER
    assert WalletService(session).balance(wallet_id).held == Decimal("102.50")


def test_worker_requery_tick_releases_an_orphaned_hold(session: Session, config: Config) -> None:
    from paylink.worker import requery_tick

    _, payment, wallet_id, _, adapter = _held_payment(session, config, PaymentState.FUNDS_HELD)

    outcomes = requery_tick(
        session,
        config=config,
        adapters=BillerAdapterFactory({"electroco": adapter}),
        now=NOW + ONE_MINUTE,
    )

    assert [outcome.state for outcome in outcomes] == [PaymentState.REFUNDED]
    assert payment.state == PaymentState.REFUNDED
    assert WalletService(session).balance(wallet_id).held == Decimal("0.00")
