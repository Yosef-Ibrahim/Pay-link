"""Reconciliation against a nightly settlement file (P4).

A payment that PayLink has as failed (or refunded) but the biller file lists
as paid is a difference for support to review. PayLink does not change the
payment or the ledger for that case.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from paylink.audit import record_audit
from paylink.config import Config
from paylink.events import EventBus
from paylink.modules.accounts_wallet.service import WalletService
from paylink.modules.biller_integration.contracts import PaymentOutcome, PaymentResult
from paylink.modules.fees_commissions.engine import FeeEngine
from paylink.modules.payment_processing.models import PaymentRecord
from paylink.modules.payment_processing.service import Clock, utc_now
from paylink.modules.payment_processing.settlement import OutcomeApplier
from paylink.modules.payment_processing.states import PaymentState
from paylink.modules.reconciliation.models import (
    ReconciliationItemRecord,
    ReconciliationWatchRecord,
    SettlementRunRecord,
)

logger = logging.getLogger(__name__)

FAILED_STATES = (PaymentState.FAILED, PaymentState.REFUNDED)


@dataclass(frozen=True)
class SettlementLine:
    reference: str
    status: str


def parse_settlement_file(text: str) -> list[SettlementLine]:
    """Read ``reference,status`` lines. A ``reference,status`` header is skipped."""
    lines: list[SettlementLine] = []
    for raw in text.splitlines():
        row = raw.strip()
        if not row:
            continue
        parts = [part.strip() for part in row.split(",")]
        if len(parts) < 2:
            raise ValueError(f"Settlement line is not 'reference,status': {raw!r}")
        if parts[0].lower() == "reference":
            continue
        lines.append(SettlementLine(parts[0], parts[1].lower()))
    return lines


class ReconciliationService:
    def __init__(
        self,
        session: Session,
        *,
        config: Config,
        bus: EventBus | None = None,
        clock: Clock = utc_now,
    ) -> None:
        self._session = session
        self._paid = {
            str(status).lower() for status in config.sequence("reconciliation.paid_statuses")
        }
        self._failed = {
            str(status).lower() for status in config.sequence("reconciliation.failed_statuses")
        }
        self._clock = clock
        self._outcomes = OutcomeApplier(
            session,
            fees=FeeEngine(config),
            wallets=WalletService(session),
            bus=bus or EventBus(),
        )

    def run(
        self,
        biller_key: str,
        settlement_text: str,
        run_date: datetime | None = None,
    ) -> SettlementRunRecord:
        run = SettlementRunRecord(
            biller_key=biller_key,
            run_date=run_date or self._clock(),
            status="matched",
        )
        self._session.add(run)
        self._session.flush()
        differences = 0
        for line in parse_settlement_file(settlement_text):
            payment = self._session.scalar(
                select(PaymentRecord).where(
                    PaymentRecord.reference == line.reference,
                    PaymentRecord.biller_key == biller_key,
                )
            )
            if payment is None:
                self._flag(
                    run,
                    None,
                    f"Payment {line.reference} is in the settlement file but not in PayLink",
                )
                differences += 1
                continue
            self._resolve_watch(payment, run)
            difference = self._compare(payment, line.status)
            if difference is not None:
                self._flag(run, payment, difference)
                differences += 1
        if differences:
            run.status = "differences_found"
        self._session.commit()
        return run

    def _resolve_watch(self, payment: PaymentRecord, run: SettlementRunRecord) -> None:
        watch = self._session.scalar(
            select(ReconciliationWatchRecord).where(
                ReconciliationWatchRecord.payment_id == payment.id,
                ReconciliationWatchRecord.status == "waiting",
            )
        )
        if watch is not None:
            watch.status = "resolved"
            watch.resolved_at = self._clock()
            watch.settlement_run_id = run.id

    def _compare(self, payment: PaymentRecord, status: str) -> str | None:
        state = PaymentState(payment.state)
        if status in self._paid:
            if state in FAILED_STATES:
                return (
                    f"PayLink has the payment as {state.value} but the biller "
                    f"settlement file says paid"
                )
            if state is PaymentState.UNKNOWN:
                self._outcomes.apply(
                    payment,
                    PaymentResult(
                        PaymentOutcome.COMPLETED,
                        payment.biller_reference,
                        "Confirmed by the settlement file",
                    ),
                )
            return None
        if status in self._failed:
            if state is PaymentState.COMPLETED:
                return (
                    "PayLink has the payment as completed but the biller "
                    "settlement file says failed"
                )
            if state is PaymentState.UNKNOWN:
                self._outcomes.apply(
                    payment,
                    PaymentResult(
                        PaymentOutcome.FAILED,
                        payment.biller_reference,
                        "Refused by the settlement file",
                    ),
                )
            return None
        return f"The settlement file has an unknown status '{status}'"

    def _flag(
        self,
        run: SettlementRunRecord,
        payment: PaymentRecord | None,
        difference: str,
    ) -> None:
        self._session.add(
            ReconciliationItemRecord(
                run_id=run.id,
                payment_id=None if payment is None else payment.id,
                difference=difference[:500],
            )
        )
        if payment is not None:
            record_audit(
                self._session,
                actor="reconciliation",
                reason=f"Difference flagged: {difference}"[:500],
                payment_id=payment.id,
            )
