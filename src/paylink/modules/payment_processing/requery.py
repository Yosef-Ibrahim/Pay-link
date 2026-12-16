"""Re-query payments in Unknown after 1, 5 and 15 minutes (from /config)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from paylink.config import Config
from paylink.events import EventBus
from paylink.modules.accounts_wallet.service import WalletService
from paylink.modules.biller_integration.contracts import PaymentOutcome, PaymentResult
from paylink.modules.biller_integration.errors import BillerIntegrationError
from paylink.modules.biller_integration.factory import BillerAdapterFactory
from paylink.modules.fees_commissions.engine import FeeEngine
from paylink.modules.payment_processing.models import PaymentAttemptRecord, PaymentRecord
from paylink.modules.payment_processing.service import Clock, utc_now
from paylink.modules.payment_processing.settlement import OutcomeApplier
from paylink.modules.payment_processing.states import PaymentState

logger = logging.getLogger(__name__)

UNKNOWN_RESULT = PaymentOutcome.UNKNOWN.value
QUERY_PREFIX = "query_"


@dataclass(frozen=True)
class RequeryOutcome:
    reference: str
    state: PaymentState


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


class RequeryService:
    def __init__(
        self,
        session: Session,
        *,
        config: Config,
        adapters: BillerAdapterFactory,
        bus: EventBus,
        clock: Clock = utc_now,
    ) -> None:
        self._session = session
        self._adapters = adapters
        self._offsets = [
            timedelta(minutes=int(minutes)) for minutes in config.sequence("biller.requery_minutes")
        ]
        self._clock = clock
        self._outcomes = OutcomeApplier(
            session, fees=FeeEngine(config), wallets=WalletService(session), bus=bus
        )

    def _attempts(self, payment: PaymentRecord) -> list[PaymentAttemptRecord]:
        return list(
            self._session.scalars(
                select(PaymentAttemptRecord)
                .where(PaymentAttemptRecord.payment_id == payment.id)
                .order_by(PaymentAttemptRecord.attempted_at, PaymentAttemptRecord.id)
            )
        )

    def next_due(self, payment: PaymentRecord) -> datetime | None:
        attempts = self._attempts(payment)
        unknown_at = next((a for a in attempts if a.result == UNKNOWN_RESULT), None)
        if unknown_at is None:
            return None
        already_queried = sum(1 for a in attempts if a.result.startswith(QUERY_PREFIX))
        if already_queried >= len(self._offsets):
            return None
        return _aware(unknown_at.attempted_at) + self._offsets[already_queried]

    async def run_due(self, now: datetime | None = None) -> list[RequeryOutcome]:
        moment = _aware(now or self._clock())
        payments = self._session.scalars(
            select(PaymentRecord).where(PaymentRecord.state == PaymentState.UNKNOWN)
        ).all()
        outcomes: list[RequeryOutcome] = []
        for payment in payments:
            due = self.next_due(payment)
            if due is None or moment < due:
                continue
            adapter = self._adapters.create(payment.biller_key)
            try:
                result = await adapter.query(payment.biller_reference or payment.reference)
            except BillerIntegrationError:
                logger.exception("Re-query failed for %s", payment.reference)
                result = PaymentResult(PaymentOutcome.UNKNOWN, payment.biller_reference)
            self._session.add(
                PaymentAttemptRecord(
                    payment_id=payment.id,
                    biller_reference=payment.biller_reference,
                    result=f"{QUERY_PREFIX}{result.outcome.value}",
                    attempted_at=moment,
                )
            )
            self._outcomes.apply(payment, result)
            self._session.commit()
            outcomes.append(RequeryOutcome(payment.reference, PaymentState(payment.state)))
        return outcomes
