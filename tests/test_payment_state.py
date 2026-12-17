"""TDD feature 2: the payment state machine (P3)."""

import itertools

import pytest

from paylink.modules.payment_processing.states import (
    TRANSITIONS,
    IllegalTransition,
    PaymentEvent,
    PaymentState,
    next_state,
)


def test_the_documented_happy_path_is_allowed() -> None:
    assert next_state(PaymentState.INITIATED, PaymentEvent.FUNDS_HELD) is PaymentState.FUNDS_HELD
    assert (
        next_state(PaymentState.FUNDS_HELD, PaymentEvent.SENT_TO_BILLER)
        is PaymentState.SENT_TO_BILLER
    )
    assert (
        next_state(PaymentState.SENT_TO_BILLER, PaymentEvent.BILLER_COMPLETED)
        is PaymentState.COMPLETED
    )


def test_a_timeout_moves_the_payment_to_unknown() -> None:
    assert (
        next_state(PaymentState.SENT_TO_BILLER, PaymentEvent.BILLER_TIMEOUT) is PaymentState.UNKNOWN
    )


def test_unknown_is_resolved_later_by_confirmation_or_refusal() -> None:
    assert next_state(PaymentState.UNKNOWN, PaymentEvent.BILLER_CONFIRMED) is PaymentState.COMPLETED
    assert next_state(PaymentState.UNKNOWN, PaymentEvent.BILLER_REFUSED) is PaymentState.FAILED


def test_a_failed_payment_releases_its_hold() -> None:
    assert next_state(PaymentState.FAILED, PaymentEvent.RELEASE_FUNDS) is PaymentState.REFUNDED


def test_a_hold_can_be_released_before_the_biller_is_ever_called() -> None:
    assert next_state(PaymentState.FUNDS_HELD, PaymentEvent.RELEASE_FUNDS) is PaymentState.REFUNDED


def test_no_transition_outside_the_table_is_accepted() -> None:
    for state, event in itertools.product(PaymentState, PaymentEvent):
        if (state, event) in TRANSITIONS:
            assert next_state(state, event) is TRANSITIONS[(state, event)]
        else:
            with pytest.raises(IllegalTransition):
                next_state(state, event)


def test_terminal_states_accept_no_event() -> None:
    for terminal in (PaymentState.COMPLETED, PaymentState.REJECTED, PaymentState.REFUNDED):
        assert not [pair for pair in TRANSITIONS if pair[0] is terminal]


def test_an_illegal_transition_names_both_sides() -> None:
    with pytest.raises(IllegalTransition) as error:
        next_state(PaymentState.COMPLETED, PaymentEvent.BILLER_TIMEOUT)

    assert "completed" in str(error.value)
    assert "biller_timeout" in str(error.value)
