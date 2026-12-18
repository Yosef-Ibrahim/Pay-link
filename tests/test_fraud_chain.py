"""P3 fraud checks as a chain of rules."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from paylink.config import Config
from paylink.modules.payment_processing.fraud import (
    BlockedAccountCheck,
    DailyLimitCheck,
    FraudChain,
    PaymentContext,
    SinglePaymentLimitCheck,
    VelocityCheck,
)

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)


def _context(**overrides: object) -> PaymentContext:
    values: dict[str, object] = {
        "customer_id": uuid4(),
        "wallet_id": uuid4(),
        "amount": Decimal("100.00"),
        "fee": Decimal("2.50"),
        "verification_level": "basic",
        "now": NOW,
        "payments_in_window": 0,
        "daily_total": Decimal("0.00"),
        "account_blocked_until": None,
    }
    values.update(overrides)
    return PaymentContext(**values)  # type: ignore[arg-type]


def test_single_payment_limits_come_from_config(config: Config) -> None:
    check = SinglePaymentLimitCheck.from_config(config)

    assert check.check(_context(amount=Decimal("4.99"))) is not None
    assert check.check(_context(amount=Decimal("5.00"))) is None
    assert check.check(_context(amount=Decimal("10000.00"))) is None
    assert check.check(_context(amount=Decimal("10000.01"))) is not None


def test_daily_limit_depends_on_the_verification_level(config: Config) -> None:
    check = DailyLimitCheck.from_config(config)

    basic = _context(verification_level="basic", daily_total=Decimal("4950.00"))
    verified = _context(verification_level="verified", daily_total=Decimal("4950.00"))

    assert check.check(basic) is not None
    assert check.check(verified) is None


def test_exact_daily_limit_boundaries_are_inclusive(config: Config) -> None:
    check = DailyLimitCheck.from_config(config)

    assert (
        check.check(
            _context(
                verification_level="basic", amount=Decimal("50.00"), daily_total=Decimal("4950.00")
            )
        )
        is None
    )
    assert (
        check.check(
            _context(
                verification_level="basic", amount=Decimal("50.01"), daily_total=Decimal("4950.00")
            )
        )
        is not None
    )
    assert (
        check.check(
            _context(
                verification_level="verified",
                amount=Decimal("30000.00"),
                daily_total=Decimal("0.00"),
            )
        )
        is None
    )
    assert (
        check.check(
            _context(
                verification_level="verified",
                amount=Decimal("30000.01"),
                daily_total=Decimal("0.00"),
            )
        )
        is not None
    )


def test_velocity_blocks_the_sixth_payment_for_ten_minutes(config: Config) -> None:
    check = VelocityCheck.from_config(config)

    assert check.check(_context(payments_in_window=5)) is None
    rejection = check.check(_context(payments_in_window=6))

    assert rejection is not None
    assert rejection.block_minutes == 10
    assert "velocity" in rejection.reason.lower()


def test_a_blocked_account_is_rejected(config: Config) -> None:
    check = BlockedAccountCheck()

    assert check.check(_context(account_blocked_until=NOW + timedelta(minutes=1))) is not None
    assert check.check(_context(account_blocked_until=NOW - timedelta(minutes=1))) is None
    assert check.check(_context(account_status="blocked")) is not None


def test_the_chain_returns_the_first_rejection(config: Config) -> None:
    chain = FraudChain.from_config(config)
    context = _context(amount=Decimal("1.00"), payments_in_window=9)

    rejection = chain.evaluate(context)

    assert rejection is not None
    assert "amount" in rejection.reason.lower()


def test_the_chain_passes_a_clean_payment(config: Config) -> None:
    assert FraudChain.from_config(config).evaluate(_context()) is None


def test_the_chain_runs_checks_in_order() -> None:
    calls: list[str] = []

    class Recorder:
        def __init__(self, name: str) -> None:
            self.name = name

        def check(self, context: PaymentContext) -> None:
            calls.append(self.name)
            return None

    chain = FraudChain([Recorder("first"), Recorder("second")])  # type: ignore[list-item]
    chain.evaluate(_context())

    assert calls == ["first", "second"]


def test_an_unknown_verification_level_is_rejected(config: Config) -> None:
    with pytest.raises(ValueError):
        DailyLimitCheck.from_config(config).check(_context(verification_level="platinum"))
