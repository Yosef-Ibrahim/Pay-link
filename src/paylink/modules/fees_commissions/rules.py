"""Fee rules (Strategy pattern).

Each rule answers one question: what is the service fee for this amount?
A new rule is one new class here plus a config entry. No other module changes.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Any

from paylink.config import ConfigError
from paylink.money import money


class FeeRule(ABC):
    """One interchangeable fee calculation."""

    @abstractmethod
    def calculate(self, amount: Decimal) -> Decimal:
        """Return the service fee for ``amount``."""


class FixedFee(FeeRule):
    def __init__(self, amount: Decimal) -> None:
        self.amount = amount

    def calculate(self, amount: Decimal) -> Decimal:
        return money(self.amount)


class PercentageFee(FeeRule):
    def __init__(self, rate: Decimal, minimum: Decimal) -> None:
        self.rate = rate
        self.minimum = minimum

    def calculate(self, amount: Decimal) -> Decimal:
        return money(max(money(amount * self.rate), self.minimum))


class TieredFee(FeeRule):
    def __init__(self, tiers: Sequence[tuple[Decimal | None, Decimal]]) -> None:
        if not tiers:
            raise ConfigError("A tiered fee needs at least one tier")
        self.tiers = list(tiers)

    def calculate(self, amount: Decimal) -> Decimal:
        for up_to, fee in self.tiers:
            if up_to is None or amount <= up_to:
                return money(fee)
        raise ConfigError("The tiered fee has no tier for this amount")


def _decimal(spec: Mapping[str, Any], key: str) -> Decimal:
    if key not in spec:
        raise ConfigError(f"Fee rule is missing '{key}'")
    try:
        return Decimal(str(spec[key]))
    except (ArithmeticError, ValueError) as exc:
        raise ConfigError(f"Fee rule '{key}' must be a decimal number") from exc


def build_rule(spec: Mapping[str, Any]) -> FeeRule:
    """Build one rule from its config mapping."""
    rule_type = spec.get("type")
    if rule_type == "fixed":
        return FixedFee(_decimal(spec, "amount"))
    if rule_type == "percentage":
        return PercentageFee(_decimal(spec, "rate"), _decimal(spec, "minimum"))
    if rule_type == "tiered":
        raw_tiers = spec.get("tiers")
        if not isinstance(raw_tiers, Sequence) or isinstance(raw_tiers, (str, bytes)):
            raise ConfigError("A tiered fee needs a 'tiers' list")
        tiers: list[tuple[Decimal | None, Decimal]] = []
        for tier in raw_tiers:
            if not isinstance(tier, Mapping):
                raise ConfigError("Each fee tier must be a mapping")
            up_to = tier.get("up_to")
            tiers.append(
                (None if up_to is None else _decimal(tier, "up_to"), _decimal(tier, "amount"))
            )
        return TieredFee(tiers)
    raise ConfigError(f"Unknown fee rule type '{rule_type}'")
