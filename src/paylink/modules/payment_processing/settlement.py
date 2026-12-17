"""Apply a biller outcome to a payment.

Shared by the first payment call, the unknown re-queries, the callbacks and
the recovery of a hold whose payment never reached the biller.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from paylink.audit import record_audit
from paylink.events import EventBus, PaymentCompleted, PaymentFailed, PaymentUnknown
from paylink.modules.accounts_wallet.service import WalletService
from paylink.modules.biller_integration.contracts import PaymentOutcome, PaymentResult
from paylink.modules.fees_commissions.engine import FeeEngine
from paylink.modules.payment_processing.models import PaymentRecord
from paylink.modules.payment_processing.states import (
    PaymentEvent,
    PaymentState,
    next_state,
)

ORPHANED_HOLD_REASON = (
    "Payment never reached the biller: the process stopped after the hold, so the hold was released"
)

_FIRST_CALL = {
    PaymentOutcome.COMPLETED: PaymentEvent.BILLER_COMPLETED,
    PaymentOutcome.FAILED: PaymentEvent.BILLER_FAILED,
    PaymentOutcome.UNKNOWN: PaymentEvent.BILLER_TIMEOUT,
}
_LATER = {
    PaymentOutcome.COMPLETED: PaymentEvent.BILLER_CONFIRMED,
    PaymentOutcome.FAILED: PaymentEvent.BILLER_REFUSED,
}


def event_for(state: PaymentState, outcome: PaymentOutcome) -> PaymentEvent | None:
    if state is PaymentState.SENT_TO_BILLER:
        return _FIRST_CALL.get(outcome)
    if state is PaymentState.UNKNOWN:
        return _LATER.get(outcome)
    return None


class OutcomeApplier:
    """Move a payment to its next state and keep the ledger and events in step."""

    def __init__(
        self,
        session: Session,
        *,
        fees: FeeEngine,
        wallets: WalletService,
        bus: EventBus,
    ) -> None:
        self._session = session
        self._fees = fees
        self._wallets = wallets
        self._bus = bus

    def apply(self, payment: PaymentRecord, result: PaymentResult) -> None:
        if result.biller_reference:
            payment.biller_reference = result.biller_reference
        state = PaymentState(payment.state)
        event = event_for(state, result.outcome)
        if event is None:
            return
        payment.state = next_state(state, event)
        if payment.state is PaymentState.COMPLETED:
            self._complete(payment)
        elif payment.state is PaymentState.FAILED:
            self._fail(payment, result.reason or "Biller refused the payment")
        elif payment.state is PaymentState.UNKNOWN:
            record_audit(
                self._session,
                actor="system",
                reason="Biller did not answer in time; payment is Unknown",
                payment_id=payment.id,
            )
            self._bus.publish(
                PaymentUnknown(
                    reference=payment.reference,
                    customer_id=payment.customer_id,
                    amount=payment.amount,
                )
            )

    def release_orphaned_hold(self, payment: PaymentRecord) -> None:
        """Give back a hold on a payment that never reached the biller.

        ``sent_to_biller`` is committed before every biller call, so a payment
        still in ``funds_held`` was abandoned by the process that held it: no
        call can have gone out, and the money can be released without asking
        the biller anything.
        """
        wallet_id = self._wallet_id(payment)
        self._wallets.release(wallet_id, payment.amount + payment.fee, payment_id=payment.id)
        payment.state = next_state(PaymentState.FUNDS_HELD, PaymentEvent.RELEASE_FUNDS)
        record_audit(
            self._session,
            actor="system",
            reason=ORPHANED_HOLD_REASON,
            payment_id=payment.id,
        )
        self._bus.publish(
            PaymentFailed(
                reference=payment.reference,
                customer_id=payment.customer_id,
                amount=payment.amount,
                reason=ORPHANED_HOLD_REASON,
            )
        )

    def _wallet_id(self, payment: PaymentRecord) -> UUID:
        owner_type = "agent" if payment.agent_id else "customer"
        owner_id = payment.agent_id or payment.customer_id
        return self._wallets.wallet_for_owner(owner_type, owner_id).id

    def _complete(self, payment: PaymentRecord) -> None:
        wallet_id = self._wallet_id(payment)
        self._wallets.capture(wallet_id, payment.amount + payment.fee, payment_id=payment.id)
        if payment.agent_id:
            commission = self._fees.commission(payment.fee)
            if commission > 0:
                agent_wallet = self._wallets.wallet_for_owner("agent", payment.agent_id).id
                self._wallets.credit_commission(agent_wallet, commission, payment_id=payment.id)
        record_audit(
            self._session,
            actor="system",
            reason="Payment completed",
            payment_id=payment.id,
        )
        self._bus.publish(
            PaymentCompleted(
                reference=payment.reference,
                customer_id=payment.customer_id,
                amount=payment.amount,
                fee=payment.fee,
            )
        )

    def _fail(self, payment: PaymentRecord, reason: str) -> None:
        wallet_id = self._wallet_id(payment)
        self._wallets.release(wallet_id, payment.amount + payment.fee, payment_id=payment.id)
        payment.state = next_state(PaymentState.FAILED, PaymentEvent.RELEASE_FUNDS)
        record_audit(
            self._session,
            actor="system",
            reason=f"Payment failed; hold released: {reason}"[:500],
            payment_id=payment.id,
        )
        self._bus.publish(
            PaymentFailed(
                reference=payment.reference,
                customer_id=payment.customer_id,
                amount=payment.amount,
                reason=reason,
            )
        )
