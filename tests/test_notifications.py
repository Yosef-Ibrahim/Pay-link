"""TDD feature 3: notifications with retry (P4), including hard case 5."""

import asyncio
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

import paylink.models  # noqa: F401  (registers every table)
from paylink.config import Config
from paylink.events import EventBus, PaymentCompleted
from paylink.modules.accounts_wallet.models import CustomerRecord
from paylink.modules.accounts_wallet.service import WalletService
from paylink.modules.biller_catalog.models import BillerRecord, BillerServiceRecord
from paylink.modules.biller_integration.contracts import PaymentOutcome, PaymentResult
from paylink.modules.biller_integration.factory import BillerAdapterFactory
from paylink.modules.notifications.models import NotificationRecord
from paylink.modules.notifications.service import NotificationService
from paylink.modules.payment_processing.models import PaymentRecord
from paylink.modules.payment_processing.service import NewPayment, PaymentService
from paylink.modules.payment_processing.states import PaymentState

NOW = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)


class RecordingSender:
    def __init__(self, fail_times: int = 0) -> None:
        self.fail_times = fail_times
        self.calls = 0
        self.sent: list[tuple[str, str]] = []

    def send(self, recipient: str, body: str) -> None:
        self.calls += 1
        if self.calls <= self.fail_times:
            raise RuntimeError("Provider is down")
        self.sent.append((recipient, body))


class FixedAdapter:
    def __init__(self, result: PaymentResult) -> None:
        self.result = result

    async def inquire(self, request: object) -> object:
        raise NotImplementedError

    async def pay(self, request: object) -> PaymentResult:
        return self.result

    async def query(self, biller_reference: str) -> PaymentResult:
        return self.result


def _run_payment(
    session: Session,
    config: Config,
    result: PaymentResult,
    senders: dict[str, RecordingSender],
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
    bus = EventBus()
    NotificationService(session, config=config, senders=senders, bus=bus).register()
    payment_service = PaymentService(
        session,
        config=config,
        adapters=BillerAdapterFactory({"electroco": FixedAdapter(result)}),
        bus=bus,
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


def test_completed_payment_queues_sms_and_push(session: Session, config: Config) -> None:
    senders = {"sms": RecordingSender(), "push": RecordingSender()}

    payment = _run_payment(session, config, PaymentResult(PaymentOutcome.COMPLETED, "E-1"), senders)

    notifications = session.scalars(
        select(NotificationRecord).where(NotificationRecord.payment_id == payment.id)
    ).all()
    assert {record.channel for record in notifications} == {"sms", "push"}
    assert all(record.status == "delivered" for record in notifications)
    assert len(senders["sms"].sent) == 1
    assert payment.reference in senders["sms"].sent[0][1]


def test_failed_payment_message_contains_the_reason(session: Session, config: Config) -> None:
    senders = {"sms": RecordingSender(), "push": RecordingSender()}

    _run_payment(
        session,
        config,
        PaymentResult(PaymentOutcome.FAILED, "A-1", "Payment exceeds bill amount"),
        senders,
    )

    assert "Payment exceeds bill amount" in senders["sms"].sent[0][1]


def test_unknown_payment_tells_the_customer_it_is_being_processed(
    session: Session, config: Config
) -> None:
    senders = {"sms": RecordingSender(), "push": RecordingSender()}

    _run_payment(session, config, PaymentResult(PaymentOutcome.UNKNOWN, None), senders)

    assert "being processed" in senders["sms"].sent[0][1]


def test_hard_case_5_sms_down_never_stops_the_payment(session: Session, config: Config) -> None:
    senders = {"sms": RecordingSender(fail_times=99), "push": RecordingSender()}

    payment = _run_payment(session, config, PaymentResult(PaymentOutcome.COMPLETED, "E-1"), senders)

    assert PaymentState(payment.state) is PaymentState.COMPLETED
    sms = session.scalar(
        select(NotificationRecord).where(
            NotificationRecord.payment_id == payment.id,
            NotificationRecord.channel == "sms",
        )
    )
    push = session.scalar(
        select(NotificationRecord).where(
            NotificationRecord.payment_id == payment.id,
            NotificationRecord.channel == "push",
        )
    )
    assert sms is not None and push is not None
    assert sms.status == "undelivered"
    assert sms.retry_count == 3
    assert senders["sms"].calls == 4
    assert push.status == "delivered"


def test_a_transient_failure_is_retried_and_delivered(session: Session, config: Config) -> None:
    senders = {"sms": RecordingSender(fail_times=2), "push": RecordingSender()}

    payment = _run_payment(session, config, PaymentResult(PaymentOutcome.COMPLETED, "E-1"), senders)

    sms = session.scalar(
        select(NotificationRecord).where(
            NotificationRecord.payment_id == payment.id,
            NotificationRecord.channel == "sms",
        )
    )
    assert sms is not None
    assert sms.status == "delivered"
    assert sms.retry_count == 2
    assert senders["sms"].calls == 3


def test_templates_and_retry_count_come_from_config(session: Session, config: Config) -> None:
    values = dict(config.values)
    values["notifications"] = {
        "channels": ["sms"],
        "max_retries": 1,
        "templates": {
            "completed": "DONE {reference} {amount}",
            "failed": "FAILED {reference} {reason}",
            "unknown": "PENDING {reference}",
        },
    }
    custom = Config(values)
    senders = {"sms": RecordingSender(fail_times=99)}

    payment = _run_payment(session, custom, PaymentResult(PaymentOutcome.COMPLETED, "E-1"), senders)

    sms = session.scalar(
        select(NotificationRecord).where(NotificationRecord.payment_id == payment.id)
    )
    assert sms is not None
    assert sms.body == f"DONE {payment.reference} 100.00"
    assert sms.retry_count == 1
    assert sms.status == "undelivered"


def test_a_repeated_event_does_not_create_duplicate_notifications(
    session: Session, config: Config
) -> None:
    senders = {"sms": RecordingSender(), "push": RecordingSender()}
    payment = _run_payment(session, config, PaymentResult(PaymentOutcome.COMPLETED, "E-1"), senders)
    service = NotificationService(session, config=config, senders=senders, bus=EventBus())

    service.handle(
        PaymentCompleted(
            reference=payment.reference,
            customer_id=payment.customer_id,
            amount=payment.amount,
            fee=payment.fee,
        )
    )

    rows = session.scalars(
        select(NotificationRecord).where(NotificationRecord.payment_id == payment.id)
    ).all()
    assert len(rows) == 2
    assert len(senders["sms"].sent) == 1
