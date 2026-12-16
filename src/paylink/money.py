"""Exact money helpers. Money is never a float."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

MONEY = Decimal("0.01")


def money(value: Decimal) -> Decimal:
    """Round to two decimal places, half up."""
    return value.quantize(MONEY, rounding=ROUND_HALF_UP)


def require_money(value: Decimal, field: str) -> Decimal:
    """Reject non-finite values and values with more than two decimal places."""
    if not value.is_finite():
        raise ValueError(f"{field} must be a finite amount")
    if value.as_tuple().exponent < -2:
        raise ValueError(f"{field} must have at most two decimal places")
    return value


def require_positive_money(value: Decimal, field: str) -> Decimal:
    require_money(value, field)
    if value <= 0:
        raise ValueError(f"{field} must be greater than zero")
    return value
