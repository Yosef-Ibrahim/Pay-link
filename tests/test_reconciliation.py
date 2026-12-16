"""P4 reconciliation against a settlement file, including hard case 7."""

import asyncio
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

import paylink.models  # noqa: F401  (registers every table)
from paylink.config import Config
from paylink.events import EventBus
from paylink.modules.accounts_wallet.models import CustomerRecord
from paylink.modules.accounts_wallet.service import WalletService
from paylink.modules.biller_catalog.models import BillerRecord, BillerServiceRecord
from paylink.modules.biller_integration.contracts import PaymentOutcome, PaymentResult
from paylink.modules.biller_integration.factory import BillerAdapterFactory
from paylink.modules.payment_processing.models import PaymentRecord
from paylink.modules.payment_processing.service import NewPayment, PaymentService
from paylink.modules.payment_processing.states import PaymentState
from paylink.modules.reconciliation.models import ReconciliationItemRecord
from paylink.modules.reconciliation.service import ReconciliationService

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


def _payment(session: Session, config: Config, result: PaymentResult) -> PaymentRecord:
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
        bus=EventBus(),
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


def _items(session: Session, run_id: object) -> list[ReconciliationItemRecord]:
    return list(
        session.scalars(
            select(ReconciliationItemRecord).where(ReconciliationItemRecord.run_id == run_id)
        )
    )


def test_a_matching_file_reports_no_difference(session: Session, config: Config) -> None:
    payment = _payment(session, config, PaymentResult(PaymentOutcome.COMPLETED, "E-1"))
    csv = f"reference,status\n{payment.reference},paid\n"

    run = ReconciliationService(session, config=config).run("electroco", csv)

    assert run.status == "matched"
    assert _items(session, run.id) == []


def test_hard_case_7_file_paid_vs_paylink_failed_is_flagged(
    session: Session, config: Config
) -> None:
    payment = _payment(
        session, config, PaymentResult(PaymentOutcome.FAILED, "E-1", "Biller refused")
    )
    assert PaymentState(payment.state) is PaymentState.REFUNDED
    csv = f"reference,status\n{payment.reference},paid\n"

    run = ReconciliationService(session, config=config).run("electroco", csv)

    items = _items(session, run.id)
    assert run.status == "differences_found"
    assert len(items) == 1
    assert items[0].payment_id == payment.id
    assert "paid" in items[0].difference.lower()
    assert PaymentState(payment.state) is PaymentState.REFUNDED


def test_unknown_payment_listed_as_paid_becomes_completed(session: Session, config: Config) -> None:
    payment = _payment(session, config, PaymentResult(PaymentOutcome.UNKNOWN, None))
    csv = f"reference,status\n{payment.reference},paid\n"

    run = ReconciliationService(session, config=config).run("electroco", csv)

    assert run.status == "matched"
    assert PaymentState(payment.state) is PaymentState.COMPLETED


def test_a_file_payment_unknown_to_paylink_is_flagged(session: Session, config: Config) -> None:
    csv = "reference,status\nPL-UNKNOWN-REF,paid\n"

    run = ReconciliationService(session, config=config).run("electroco", csv)

    items = _items(session, run.id)
    assert len(items) == 1
    assert "not in PayLink" in items[0].difference


def test_a_headerless_file_is_still_read(session: Session, config: Config) -> None:
    payment = _payment(session, config, PaymentResult(PaymentOutcome.COMPLETED, "E-1"))

    run = ReconciliationService(session, config=config).run(
        "electroco", f"{payment.reference},paid\n"
    )

    assert run.status == "matched"


def test_an_unknown_settlement_status_is_flagged(session: Session, config: Config) -> None:
    payment = _payment(session, config, PaymentResult(PaymentOutcome.COMPLETED, "E-1"))

    run = ReconciliationService(session, config=config).run(
        "electroco", f"reference,status\n{payment.reference},pending\n"
    )

    items = _items(session, run.id)
    assert run.status == "differences_found"
    assert len(items) == 1
    assert "unknown status" in items[0].difference.lower()


def test_unknown_payment_listed_as_failed_is_refunded(session: Session, config: Config) -> None:
    payment = _payment(session, config, PaymentResult(PaymentOutcome.UNKNOWN, None))

    run = ReconciliationService(session, config=config).run(
        "electroco", f"reference,status\n{payment.reference},failed\n"
    )

    assert run.status == "matched"
    assert PaymentState(payment.state) is PaymentState.REFUNDED
