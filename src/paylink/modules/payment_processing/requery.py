"""The recovery worker: re-query Unknown payments, recover orphaned holds.

Re-querying is the configured part: a payment in Unknown is asked about after
1, 5 and 15 minutes (``biller.requery_minutes``). The same pass also looks for a
payment left in ``funds_held``, which no other worker looks at: see
``recover_orphaned_holds``.
"""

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
from paylink.modules.biller_integration.resilience import BillerCallGuard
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
        biller_calls: BillerCallGuard | None = None,
    ) -> None:
        self._session = session
        self._adapters = adapters
        # A re-query is read-only, so it is retried; while the breaker is open it
        # fails fast and the payment simply stays Unknown for the next offset.
        self._biller_calls = biller_calls or BillerCallGuard.from_config(config)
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

    def orphan_grace(self) -> timedelta:
        """How long a payment may sit in ``funds_held`` before it is orphaned.

        The two commits that stand between the hold and the biller call happen
        within milliseconds of each other, so the first re-query offset is
        already far longer than any live payment needs.
        """
        return self._offsets[0] if self._offsets else timedelta(minutes=1)

    def recover_orphaned_holds(self, now: datetime | None = None) -> list[RequeryOutcome]:
        """Release the hold of a payment abandoned between the hold and the send.

        ``funds_held`` is committed, then ``sent_to_biller`` is committed, then
        the biller is called. A payment still in ``funds_held`` after the grace
        period was left there by a process that died before the send, so the
        biller was never called and the hold can be given back.

        ``sent_to_biller`` is deliberately not swept: an asynchronous biller
        (TopUpNet) answers "accepted" and the payment waits there for a callback,
        so a worker cannot tell a crashed send from a pending one. Those are
        resolved by the callback or a settlement file.
        """
        moment = _aware(now or self._clock())
        grace = self.orphan_grace()
        payments = self._session.scalars(
            select(PaymentRecord).where(PaymentRecord.state == PaymentState.FUNDS_HELD)
        ).all()
        recovered: list[RequeryOutcome] = []
        for payment in payments:
            if _aware(payment.created_at) + grace > moment:
                continue
            logger.warning(
                "Payment %s was left in funds_held; releasing its hold", payment.reference
            )
            self._outcomes.release_orphaned_hold(payment)
            self._session.commit()
            recovered.append(RequeryOutcome(payment.reference, PaymentState(payment.state)))
        return recovered

    async def run_due(self, now: datetime | None = None) -> list[RequeryOutcome]:
        moment = _aware(now or self._clock())
        outcomes = self.recover_orphaned_holds(moment)
        payments = self._session.scalars(
            select(PaymentRecord).where(PaymentRecord.state == PaymentState.UNKNOWN)
        ).all()
        for payment in payments:
            due = self.next_due(payment)
            if due is None or moment < due:
                continue
            adapter = self._adapters.create(payment.biller_key)
            reference = payment.biller_reference or payment.reference
            try:
                result = await self._biller_calls.query(
                    payment.biller_key, lambda: adapter.query(reference)
                )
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
