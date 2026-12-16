"""Fee engine: quote a service fee, apply the promotion, compute the commission."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from paylink.config import Config, ConfigError
from paylink.modules.fees_commissions.rules import FeeRule, build_rule
from paylink.money import money, require_money


@dataclass(frozen=True)
class FeeQuote:
    service_fee: Decimal
    total: Decimal
    rule_name: str
    promotion_applied: bool


@dataclass(frozen=True)
class _Promotion:
    biller_key: str
    starts_at: datetime
    ends_at: datetime
    fee: Decimal

    def applies(self, biller_key: str, at: datetime) -> bool:
        return biller_key == self.biller_key and self.starts_at <= at <= self.ends_at


def _moment(value: Any) -> datetime:
    if not isinstance(value, str):
        raise ConfigError("Promotion dates must be ISO-8601 text")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ConfigError(f"Promotion date '{value}' is not ISO-8601") from exc
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _promotion(spec: Mapping[str, Any]) -> _Promotion:
    return _Promotion(
        biller_key=str(spec.get("biller_key", "")),
        starts_at=_moment(spec.get("starts_at")),
        ends_at=_moment(spec.get("ends_at")),
        fee=Decimal(str(spec.get("fee", "0.00"))),
    )


class FeeEngine:
    """Strategy context: pick the rule for a biller and apply it."""

    def __init__(self, config: Config) -> None:
        fees = config.section("fees")
        rules = fees.get("rules", {})
        if not isinstance(rules, Mapping):
            raise ConfigError("'fees.rules' must be a mapping")
        self._rules: dict[str, FeeRule] = {
            str(key): build_rule(spec) for key, spec in rules.items()
        }
        self._default = build_rule(fees.get("default", {"type": "fixed", "amount": "0.00"}))
        promotion = fees.get("promotion")
        self._promotion = _promotion(promotion) if isinstance(promotion, Mapping) else None
        commission = fees.get("commission", {})
        if not isinstance(commission, Mapping):
            raise ConfigError("'fees.commission' must be a mapping")
        self._commission_rate = Decimal(str(commission.get("rate", "0.00")))

    def rule_names(self) -> list[str]:
        return sorted(self._rules)

    def quote(
        self,
        biller_key: str,
        amount: Decimal,
        at: datetime | None = None,
    ) -> FeeQuote:
        require_money(amount, "amount")
        if amount < 0:
            raise ValueError("amount must not be negative")
        moment = at or datetime.now(UTC)
        rule = self._rules.get(biller_key)
        service_fee = (rule or self._default).calculate(amount)
        promotion_applied = False
        if self._promotion is not None and self._promotion.applies(biller_key, moment):
            service_fee = money(self._promotion.fee)
            promotion_applied = True
        return FeeQuote(
            service_fee=service_fee,
            total=money(amount + service_fee),
            rule_name=biller_key if rule is not None else "default",
            promotion_applied=promotion_applied,
        )

    def commission(self, service_fee: Decimal) -> Decimal:
        require_money(service_fee, "service_fee")
        return money(service_fee * self._commission_rate)
