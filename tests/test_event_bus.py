"""Event-bus evolution: PostgreSQL outbox, worker consumers and watches."""

import asyncio
import threading
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

import paylink.models  # noqa: F401  (registers every table)
from paylink.config import Config
from paylink.events import (
    PaymentCompleted,
    event_from_payload,
    event_payload,
)
from paylink.modules.accounts_wallet.models import CustomerRecord
from paylink.modules.accounts_wallet.service import WalletService
from paylink.modules.biller_catalog.models import BillerRecord, BillerServiceRecord
from paylink.modules.biller_integration.contracts import PaymentOutcome, PaymentResult
from paylink.modules.biller_integration.factory import BillerAdapterFactory
from paylink.modules.notifications.models import NotificationRecord
from paylink.modules.payment_processing.models import PaymentRecord
from paylink.modules.payment_processing.service import NewPayment, PaymentService
from paylink.modules.reconciliation.models import ReconciliationWatchRecord
from paylink.modules.reconciliation.service import ReconciliationService
from paylink.outbox import EventDeliveryRecord, EventOutboxRecord, OutboxPublisher
from paylink.worker import (
    build_handler,
    notification_handler,
    process_pending,
    reconciliation_handler,
    run_loop,
)

NOW = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)


class FixedAdapter:
    def __init__(self, result: PaymentResult) -> None:
        self.result = result

    async def inquire(self, request: object) -> object:
        raise NotImplementedError

    async def pay(self, request: object) -> PaymentResult:
        return self.result

    async def query(self, biller_reference: str) -> PaymentResult:
        return self.result


class RecordingSender:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    def send(self, recipient: str, body: str) -> None:
        self.sent.append((recipient, body))


def _payment_with_outbox(
    session: Session,
    config: Config,
    result: PaymentResult,
) -> PaymentRecord:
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
    payment_service = PaymentService(
        session,
        config=config,
        adapters=BillerAdapterFactory({"electroco": FixedAdapter(result)}),
        bus=OutboxPublisher(session),
        clock=lambda: NOW,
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
    return session.query(PaymentRecord).one()


def _events(session: Session) -> list[EventOutboxRecord]:
    return list(session.scalars(select(EventOutboxRecord).order_by(EventOutboxRecord.id)))


def test_payment_event_commits_with_the_payment_in_the_outbox(
    session: Session, config: Config
) -> None:
    payment = _payment_with_outbox(session, config, PaymentResult(PaymentOutcome.COMPLETED, "E-1"))

    events = _events(session)
    assert len(events) == 1
    assert events[0].event_type == "PaymentCompleted"
    assert payment.reference in events[0].payload
    assert session.scalar(select(func.count()).select_from(NotificationRecord)) == 0


def test_notification_worker_delivers_each_event_only_once(
    session: Session, config: Config
) -> None:
    _payment_with_outbox(session, config, PaymentResult(PaymentOutcome.COMPLETED, "E-1"))
    senders = {"sms": RecordingSender(), "push": RecordingSender()}

    first = process_pending(
        session, "notifications", notification_handler(config, senders), limit=20
    )
    second = process_pending(
        session, "notifications", notification_handler(config, senders), limit=20
    )

    assert first == 1
    assert second == 0
    notifications = list(session.scalars(select(NotificationRecord)))
    assert {record.channel for record in notifications} == {"sms", "push"}
    assert all(record.status == "delivered" for record in notifications)
    assert len(senders["sms"].sent) == 1
    deliveries = list(session.scalars(select(EventDeliveryRecord)))
    assert len(deliveries) == 1
    assert deliveries[0].consumer == "notifications"


def test_reconciliation_worker_watches_unknown_and_settlement_resolves_it(
    session: Session, config: Config
) -> None:
    payment = _payment_with_outbox(session, config, PaymentResult(PaymentOutcome.UNKNOWN, None))
    assert payment.reference in _events(session)[0].payload

    processed = process_pending(session, "reconciliation", reconciliation_handler(), limit=20)
    watch = session.scalar(select(ReconciliationWatchRecord))
    assert processed == 1
    assert watch is not None
    assert watch.payment_id == payment.id
    assert watch.status == "waiting"

    csv = f"reference,status\n{payment.reference},paid\n"
    run = ReconciliationService(session, config=config, bus=OutboxPublisher(session)).run(
        "electroco", csv
    )

    assert watch.status == "resolved"
    assert watch.settlement_run_id == run.id
    assert watch.resolved_at is not None
    completed = [event for event in _events(session) if event.event_type == "PaymentCompleted"]
    assert len(completed) == 1


def test_a_failing_handler_leaves_the_event_pending_for_retry(
    session: Session, config: Config
) -> None:
    _payment_with_outbox(session, config, PaymentResult(PaymentOutcome.COMPLETED, "E-1"))
    attempts = {"count": 0}

    def flaky_handler(db: Session, _event: object) -> None:
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise RuntimeError("temporary failure")

    first = process_pending(session, "notifications", flaky_handler, limit=20)
    assert first == 0
    assert session.scalar(select(func.count()).select_from(EventDeliveryRecord)) == 0

    second = process_pending(session, "notifications", flaky_handler, limit=20)
    assert second == 1
    assert attempts["count"] == 2
    assert session.scalar(select(func.count()).select_from(EventDeliveryRecord)) == 1


def test_event_payload_round_trip() -> None:
    event = PaymentCompleted(
        reference="PL-ABC",
        customer_id=uuid4(),
        amount=Decimal("100.00"),
        fee=Decimal("2.50"),
    )

    rebuilt = event_from_payload("PaymentCompleted", event_payload(event))

    assert rebuilt == event


def test_unknown_event_type_is_rejected() -> None:
    with pytest.raises(ValueError, match="Unknown event type"):
        event_from_payload("UnknownEvent", {})


def test_build_handler_returns_a_consumer_and_rejects_unknown(config: Config) -> None:
    assert callable(build_handler("notifications", config))
    assert callable(build_handler("reconciliation", config))
    with pytest.raises(ValueError):
        build_handler("unknown", config)


def test_run_loop_processes_pending_events_and_stops(
    session_factory: sessionmaker[Session], config: Config
) -> None:
    with session_factory() as session:
        _payment_with_outbox(session, config, PaymentResult(PaymentOutcome.COMPLETED, "E-1"))
    stop = threading.Event()
    seen: list[str] = []

    def handler(_db: Session, event: PaymentCompleted) -> None:
        seen.append(event.reference)
        stop.set()

    run_loop(
        "notifications",
        session_factory,
        handler,
        poll_interval=0.01,
        batch_size=5,
        stop=stop,
    )

    assert len(seen) == 1
