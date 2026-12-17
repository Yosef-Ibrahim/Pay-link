"""Payment state machine with one explicit transition table.

Only pairs in ``TRANSITIONS`` are accepted. Every other pair raises
``IllegalTransition``. Nothing else in the code changes a payment state.
"""

from __future__ import annotations

from enum import StrEnum


class PaymentState(StrEnum):
    INITIATED = "initiated"
    FUNDS_HELD = "funds_held"
    SENT_TO_BILLER = "sent_to_biller"
    COMPLETED = "completed"
    FAILED = "failed"
    UNKNOWN = "unknown"
    REJECTED = "rejected"
    REFUNDED = "refunded"


class PaymentEvent(StrEnum):
    FUNDS_HELD = "funds_held"
    REJECT = "reject"
    SENT_TO_BILLER = "sent_to_biller"
    BILLER_COMPLETED = "biller_completed"
    BILLER_FAILED = "biller_failed"
    BILLER_TIMEOUT = "biller_timeout"
    BILLER_CONFIRMED = "biller_confirmed"
    BILLER_REFUSED = "biller_refused"
    RELEASE_FUNDS = "release_funds"


class IllegalTransition(Exception):
    """The event is not allowed in the current payment state."""


TRANSITIONS: dict[tuple[PaymentState, PaymentEvent], PaymentState] = {
    (PaymentState.INITIATED, PaymentEvent.FUNDS_HELD): PaymentState.FUNDS_HELD,
    (PaymentState.INITIATED, PaymentEvent.REJECT): PaymentState.REJECTED,
    (PaymentState.FUNDS_HELD, PaymentEvent.SENT_TO_BILLER): PaymentState.SENT_TO_BILLER,
    # The process stopped between the hold and the send: the biller was never
    # called, so the hold can be given back.
    (PaymentState.FUNDS_HELD, PaymentEvent.RELEASE_FUNDS): PaymentState.REFUNDED,
    (PaymentState.SENT_TO_BILLER, PaymentEvent.BILLER_COMPLETED): PaymentState.COMPLETED,
    (PaymentState.SENT_TO_BILLER, PaymentEvent.BILLER_FAILED): PaymentState.FAILED,
    (PaymentState.SENT_TO_BILLER, PaymentEvent.BILLER_TIMEOUT): PaymentState.UNKNOWN,
    (PaymentState.UNKNOWN, PaymentEvent.BILLER_CONFIRMED): PaymentState.COMPLETED,
    (PaymentState.UNKNOWN, PaymentEvent.BILLER_REFUSED): PaymentState.FAILED,
    (PaymentState.FAILED, PaymentEvent.RELEASE_FUNDS): PaymentState.REFUNDED,
}


def next_state(current: PaymentState, event: PaymentEvent) -> PaymentState:
    """Return the next state, or raise ``IllegalTransition``."""
    try:
        return TRANSITIONS[(current, event)]
    except KeyError as exc:
        raise IllegalTransition(
            f"Transition '{current.value}' --{event.value}--> is not in the table"
        ) from exc
