"""TDD feature 1: the fee engine (P1, Strategy pattern)."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from paylink.config import Config, ConfigError
from paylink.modules.fees_commissions.engine import FeeEngine

INSIDE_PROMOTION = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
OUTSIDE_PROMOTION = datetime(2027, 1, 1, 0, 0, tzinfo=UTC)


@pytest.fixture
def engine(config: Config) -> FeeEngine:
    return FeeEngine(config)


def test_fixed_fee_for_electricity(engine: FeeEngine) -> None:
    quote = engine.quote("electroco", Decimal("350.00"), at=INSIDE_PROMOTION)

    assert quote.service_fee == Decimal("2.50")
    assert quote.total == Decimal("352.50")
    assert quote.promotion_applied is False


def test_percentage_fee_applies_the_configured_minimum(engine: FeeEngine) -> None:
    small = engine.quote("topupnet", Decimal("20.00"), at=INSIDE_PROMOTION)
    large = engine.quote("topupnet", Decimal("100.00"), at=INSIDE_PROMOTION)

    assert small.service_fee == Decimal("1.00")
    assert large.service_fee == Decimal("1.50")


def test_percentage_fee_rounds_half_up_to_two_places(engine: FeeEngine) -> None:
    # 67.00 * 0.015 = 1.005: half-up gives 1.01, half-even would give 1.00.
    quote = engine.quote("topupnet", Decimal("67.00"), at=INSIDE_PROMOTION)

    assert quote.service_fee == Decimal("1.01")


def test_tiered_fee_switches_at_the_configured_boundary(engine: FeeEngine) -> None:
    at_boundary = engine.quote("internet", Decimal("200.00"), at=INSIDE_PROMOTION)
    above_boundary = engine.quote("internet", Decimal("200.01"), at=INSIDE_PROMOTION)

    assert at_boundary.service_fee == Decimal("2.00")
    assert above_boundary.service_fee == Decimal("4.00")


def test_promotion_zeroes_one_chosen_biller_inside_its_window(engine: FeeEngine) -> None:
    inside = engine.quote("aquaco", Decimal("100.00"), at=INSIDE_PROMOTION)
    outside = engine.quote("aquaco", Decimal("100.00"), at=OUTSIDE_PROMOTION)
    other_biller = engine.quote("electroco", Decimal("100.00"), at=INSIDE_PROMOTION)

    assert inside.service_fee == Decimal("0.00")
    assert inside.promotion_applied is True
    assert outside.service_fee == Decimal("2.50")
    assert other_biller.service_fee == Decimal("2.50")


def test_agent_commission_is_forty_percent_of_the_fee(engine: FeeEngine) -> None:
    assert engine.commission(Decimal("2.50")) == Decimal("1.00")
    assert engine.commission(Decimal("0.00")) == Decimal("0.00")


def test_unknown_biller_falls_back_to_the_configured_default(engine: FeeEngine) -> None:
    quote = engine.quote("brand-new-biller", Decimal("100.00"), at=INSIDE_PROMOTION)

    assert quote.service_fee == Decimal("0.00")


def test_new_fee_rule_is_a_config_change_only() -> None:
    config = Config(
        {
            "fees": {
                "rules": {"newbiller": {"type": "fixed", "amount": "7.00"}},
                "default": {"type": "fixed", "amount": "0.00"},
                "promotion": {
                    "biller_key": "aquaco",
                    "starts_at": "2026-12-01T00:00:00+00:00",
                    "ends_at": "2026-12-31T23:59:59+00:00",
                    "fee": "0.00",
                },
                "commission": {"rate": "0.40"},
            }
        }
    )

    quote = FeeEngine(config).quote("newbiller", Decimal("10.00"), at=INSIDE_PROMOTION)

    assert quote.service_fee == Decimal("7.00")


def test_unknown_rule_type_is_rejected_at_load_time() -> None:
    config = Config(
        {
            "fees": {
                "rules": {"weird": {"type": "magic"}},
                "default": {"type": "fixed", "amount": "0.00"},
                "promotion": {
                    "biller_key": "aquaco",
                    "starts_at": "2026-12-01T00:00:00+00:00",
                    "ends_at": "2026-12-31T23:59:59+00:00",
                    "fee": "0.00",
                },
                "commission": {"rate": "0.40"},
            }
        }
    )

    with pytest.raises(ConfigError):
        FeeEngine(config).quote("weird", Decimal("10.00"), at=INSIDE_PROMOTION)


def test_every_configured_rule_is_built_at_startup(config: Config) -> None:
    engine = FeeEngine(config)

    assert set(engine.rule_names()) >= {"electroco", "aquaco", "topupnet", "internet"}


def test_negative_or_invalid_amount_is_rejected(engine: FeeEngine) -> None:
    with pytest.raises(ValueError):
        engine.quote("electroco", Decimal("-1.00"), at=INSIDE_PROMOTION)
    with pytest.raises(ValueError):
        engine.quote("electroco", Decimal("1.005"), at=INSIDE_PROMOTION)
    with pytest.raises(ValueError):
        engine.commission(Decimal("NaN"))


def test_invalid_promotion_date_is_rejected() -> None:
    config = Config(
        {
            "fees": {
                "rules": {},
                "default": {"type": "fixed", "amount": "0.00"},
                "promotion": {
                    "biller_key": "aquaco",
                    "starts_at": "not-a-date",
                    "ends_at": "2026-12-31T23:59:59+00:00",
                    "fee": "0.00",
                },
                "commission": {"rate": "0.40"},
            }
        }
    )

    with pytest.raises(ConfigError):
        FeeEngine(config)
