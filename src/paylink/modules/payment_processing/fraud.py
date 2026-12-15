"""Fraud checks as a chain of responsibility.

Each check looks at one rule. The chain stops at the first rejection.
Every limit comes from /config.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Protocol
from uuid import UUID

from paylink.config import Config


@dataclass(frozen=True)
class PaymentContext:
    customer_id: UUID
    wallet_id: UUID
    amount: Decimal
    fee: Decimal
    verification_level: str
    now: datetime
    payments_in_window: int
    daily_total: Decimal
    account_blocked_until: datetime | None
    account_status: str = "active"


@dataclass(frozen=True)
class FraudRejection:
    reason: str
    block_minutes: int = 0


class FraudCheck(Protocol):
    def check(self, context: PaymentContext) -> FraudRejection | None: ...


class BlockedAccountCheck:
    def check(self, context: PaymentContext) -> FraudRejection | None:
        if context.account_status == "blocked":
            return FraudRejection("Account is blocked")
        if context.account_blocked_until and context.account_blocked_until > context.now:
            return FraudRejection("Account is blocked")
        return None


class SinglePaymentLimitCheck:
    def __init__(self, minimum: Decimal, maximum: Decimal) -> None:
        self.minimum = minimum
        self.maximum = maximum

    @classmethod
    def from_config(cls, config: Config) -> SinglePaymentLimitCheck:
        return cls(
            minimum=config.decimal("limits.single_payment.minimum"),
            maximum=config.decimal("limits.single_payment.maximum"),
        )

    def check(self, context: PaymentContext) -> FraudRejection | None:
        if context.amount < self.minimum:
            return FraudRejection(
                f"Amount is below the single payment minimum of {self.minimum} EGP"
            )
        if context.amount > self.maximum:
            return FraudRejection(
                f"Amount is above the single payment maximum of {self.maximum} EGP"
            )
        return None


class DailyLimitCheck:
    def __init__(self, limits: Mapping[str, Decimal]) -> None:
        self.limits = dict(limits)

    @classmethod
    def from_config(cls, config: Config) -> DailyLimitCheck:
        daily = config.section("limits.daily")
        return cls({str(level): Decimal(str(limit)) for level, limit in daily.items()})

    def check(self, context: PaymentContext) -> FraudRejection | None:
        limit = self.limits.get(context.verification_level)
        if limit is None:
            raise ValueError(
                f"No daily limit is configured for verification level "
                f"'{context.verification_level}'"
            )
        if context.daily_total + context.amount > limit:
            return FraudRejection(
                f"Daily limit of {limit} EGP would be exceeded for a "
                f"{context.verification_level} account"
            )
        return None


class VelocityCheck:
    """Blocks an account that sends more than the allowed payments in the window."""

    def __init__(self, max_payments: int, window_seconds: int, block_minutes: int) -> None:
        self.max_payments = max_payments
        self.window_seconds = window_seconds
        self.block_minutes = block_minutes

    @classmethod
    def from_config(cls, config: Config) -> VelocityCheck:
        return cls(
            max_payments=config.integer("fraud.velocity.max_payments"),
            window_seconds=config.integer("fraud.velocity.window_seconds"),
            block_minutes=config.integer("fraud.velocity.block_minutes"),
        )

    def check(self, context: PaymentContext) -> FraudRejection | None:
        # payments_in_window includes the payment that is being submitted now.
        if context.payments_in_window > self.max_payments:
            return FraudRejection(
                f"Velocity rule: more than {self.max_payments} payments in "
                f"{self.window_seconds} seconds",
                block_minutes=self.block_minutes,
            )
        return None


class FraudChain:
    """Run each check in order and return the first rejection."""

    def __init__(self, checks: Sequence[FraudCheck]) -> None:
        self._checks = list(checks)

    @classmethod
    def from_config(cls, config: Config) -> FraudChain:
        return cls(
            [
                BlockedAccountCheck(),
                SinglePaymentLimitCheck.from_config(config),
                DailyLimitCheck.from_config(config),
                VelocityCheck.from_config(config),
            ]
        )

    def evaluate(self, context: PaymentContext) -> FraudRejection | None:
        for check in self._checks:
            rejection = check.check(context)
            if rejection is not None:
                return rejection
        return None
