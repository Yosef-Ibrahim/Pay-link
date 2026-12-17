"""Admin configuration routes: adjust fee and limit values without a redeploy."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy.orm import Session

from paylink.audit import record_audit
from paylink.auth import require_admin_token
from paylink.config import Config, ConfigError, get_config, update_yaml_section
from paylink.database import get_db_session
from paylink.modules.fees_commissions.engine import FeeEngine
from paylink.modules.fees_commissions.rules import build_rule
from paylink.modules.payment_processing.fraud import FraudChain

router = APIRouter(prefix="/admin/config", tags=["configuration"])


def _money(value: Decimal, field: str) -> Decimal:
    if not value.is_finite() or value.as_tuple().exponent < -2:
        raise ValueError(f"{field} must be finite with at most 2 decimal places")
    if value < 0:
        raise ValueError(f"{field} must not be negative")
    return value


class SinglePaymentLimit(BaseModel):
    minimum: Decimal | None = None
    maximum: Decimal | None = None

    @field_validator("minimum", "maximum")
    @classmethod
    def validate_amount(cls, value: Decimal | None) -> Decimal | None:
        return None if value is None else _money(value, "single payment limit")


class DailyLimits(BaseModel):
    basic: Decimal | None = None
    verified: Decimal | None = None

    @field_validator("basic", "verified")
    @classmethod
    def validate_amount(cls, value: Decimal | None) -> Decimal | None:
        if value is None:
            return None
        _money(value, "daily limit")
        if value <= 0:
            raise ValueError("daily limit must be positive")
        return value


class LimitsUpdate(BaseModel):
    single_payment: SinglePaymentLimit | None = None
    daily: DailyLimits | None = None

    @model_validator(mode="after")
    def require_change(self) -> LimitsUpdate:
        if self.single_payment is None and self.daily is None:
            raise ValueError("Provide at least one limits section to update")
        return self


class FeesUpdate(BaseModel):
    rules: dict[str, dict[str, Any] | None] | None = None
    default: dict[str, Any] | None = None
    promotion: dict[str, Any] | None = None
    commission_rate: Decimal | None = None

    @model_validator(mode="after")
    def require_change(self) -> FeesUpdate:
        if (
            self.rules is None
            and self.default is None
            and self.promotion is None
            and self.commission_rate is None
        ):
            raise ValueError("Provide at least one fee setting to update")
        return self


class TimeoutUpdate(BaseModel):
    live_timeout_seconds: int | None = Field(default=None, ge=1, le=300)
    requery_minutes: list[int] | None = Field(default=None, min_length=1, max_length=10)

    @field_validator("requery_minutes")
    @classmethod
    def validate_requery(cls, value: list[int] | None) -> list[int] | None:
        if value is None:
            return None
        if any(minute < 1 or minute > 1440 for minute in value):
            raise ValueError("re-query offsets must be between 1 and 1440 minutes")
        if value != sorted(set(value)):
            raise ValueError("re-query offsets must be unique and ascending")
        return value


class FraudUpdate(BaseModel):
    max_payments: int | None = Field(default=None, ge=1, le=100)
    window_seconds: int | None = Field(default=None, ge=1, le=86400)
    block_minutes: int | None = Field(default=None, ge=0, le=10080)


class RuntimeUpdate(BaseModel):
    timeouts: TimeoutUpdate | None = None
    fraud: FraudUpdate | None = None

    @model_validator(mode="after")
    def require_change(self) -> RuntimeUpdate:
        if self.timeouts is None and self.fraud is None:
            raise ValueError("Provide the timeouts or the fraud section to update")
        return self


def _config_error(error: Exception) -> HTTPException:
    return HTTPException(status_code=422, detail=str(error))


@router.get("")
def read_config(_actor: str = Depends(require_admin_token)) -> dict[str, Any]:
    config = get_config()
    return {
        "fees": dict(config.section("fees")),
        "limits": dict(config.section("limits")),
        "biller": dict(config.section("biller")),
        "fraud": dict(config.section("fraud")),
        # No secret here: the JWT signing key lives in the environment only.
        "auth": dict(config.section("auth")),
        "resilience": dict(config.section("resilience")),
    }


@router.patch("/limits")
def update_limits(
    request: LimitsUpdate,
    _actor: str = Depends(require_admin_token),
    session: Session = Depends(get_db_session),
) -> dict[str, Any]:
    config = get_config()
    limits = deepcopy(dict(config.section("limits")))
    if request.single_payment is not None:
        single = dict(limits.get("single_payment", {}))
        if request.single_payment.minimum is not None:
            single["minimum"] = format(request.single_payment.minimum, "f")
        if request.single_payment.maximum is not None:
            single["maximum"] = format(request.single_payment.maximum, "f")
        limits["single_payment"] = single
    if request.daily is not None:
        daily = dict(limits.get("daily", {}))
        if request.daily.basic is not None:
            daily["basic"] = format(request.daily.basic, "f")
        if request.daily.verified is not None:
            daily["verified"] = format(request.daily.verified, "f")
        limits["daily"] = daily

    try:
        minimum = Decimal(str(limits["single_payment"]["minimum"]))
        maximum = Decimal(str(limits["single_payment"]["maximum"]))
        if maximum < minimum:
            raise ConfigError("single_payment.maximum must be at least single_payment.minimum")
        candidate = Config({**config.values, "limits": limits})
        FraudChain.from_config(candidate)
    except (ConfigError, KeyError, InvalidOperation) as error:
        raise _config_error(error) from error

    update_yaml_section("limits.yaml", "limits", limits)
    record_audit(session, actor="admin", reason="Limit configuration updated")
    session.commit()
    return dict(get_config().section("limits"))


@router.patch("/fees")
def update_fees(
    request: FeesUpdate,
    _actor: str = Depends(require_admin_token),
    session: Session = Depends(get_db_session),
) -> dict[str, Any]:
    config = get_config()
    fees = deepcopy(dict(config.section("fees")))
    if request.rules is not None:
        rules = dict(fees.get("rules", {}))
        for biller_key, spec in request.rules.items():
            if spec is None:
                rules.pop(biller_key, None)
            else:
                rules[biller_key] = spec
        fees["rules"] = rules
    if request.default is not None:
        fees["default"] = request.default
    if request.promotion is not None:
        fees["promotion"] = request.promotion
    if request.commission_rate is not None:
        rate = request.commission_rate
        if not rate.is_finite() or rate < 0 or rate > 1:
            raise _config_error(ConfigError("commission_rate must be between 0 and 1"))
        commission = dict(fees.get("commission", {}))
        commission["rate"] = format(rate, "f")
        fees["commission"] = commission

    try:
        for spec in [*dict(fees.get("rules", {})).values(), fees.get("default")]:
            if not isinstance(spec, dict):
                raise ConfigError("Every fee rule must be a mapping")
            rule = build_rule(spec)
            for sample in (Decimal("1.00"), Decimal("100.00"), Decimal("10000.00")):
                if rule.calculate(sample) < 0:
                    raise ConfigError("A fee rule must not calculate a negative fee")
        promotion = fees.get("promotion")
        if isinstance(promotion, dict):
            starts_at = datetime.fromisoformat(str(promotion.get("starts_at")))
            ends_at = datetime.fromisoformat(str(promotion.get("ends_at")))
            if ends_at < starts_at:
                raise ConfigError("Promotion ends_at must not be before starts_at")
            if Decimal(str(promotion.get("fee", "0.00"))) < 0:
                raise ConfigError("Promotion fee must not be negative")
        candidate = Config({**config.values, "fees": fees})
        FeeEngine(candidate)
    except (ConfigError, ArithmeticError, TypeError, ValueError, KeyError) as error:
        raise _config_error(error) from error

    update_yaml_section("fees.yaml", "fees", fees)
    record_audit(session, actor="admin", reason="Fee configuration updated")
    session.commit()
    return dict(get_config().section("fees"))


@router.patch("/runtime")
def update_runtime(
    request: RuntimeUpdate,
    _actor: str = Depends(require_admin_token),
    session: Session = Depends(get_db_session),
) -> dict[str, Any]:
    """Edit the biller timeouts and the fraud thresholds."""
    config = get_config()
    timeouts = deepcopy(dict(config.section("biller")))
    fraud = deepcopy(dict(config.section("fraud")))

    if request.timeouts is not None:
        if request.timeouts.live_timeout_seconds is not None:
            timeouts["live_timeout_seconds"] = request.timeouts.live_timeout_seconds
        if request.timeouts.requery_minutes is not None:
            timeouts["requery_minutes"] = list(request.timeouts.requery_minutes)
    if request.fraud is not None:
        velocity = dict(fraud.get("velocity", {}))
        for field in ("max_payments", "window_seconds", "block_minutes"):
            value = getattr(request.fraud, field)
            if value is not None:
                velocity[field] = value
        fraud["velocity"] = velocity

    try:
        candidate = Config({**config.values, "biller": timeouts, "fraud": fraud})
        if candidate.integer("biller.live_timeout_seconds") < 1:
            raise ConfigError("biller.live_timeout_seconds must be at least 1")
        FraudChain.from_config(candidate)
    except (ConfigError, KeyError, TypeError, ValueError) as error:
        raise _config_error(error) from error

    try:
        if request.timeouts is not None:
            update_yaml_section("timeouts.yaml", "biller", timeouts)
        if request.fraud is not None:
            update_yaml_section("fraud.yaml", "fraud", fraud)
    except ConfigError as error:
        raise _config_error(error) from error

    record_audit(session, actor="admin", reason="Runtime configuration updated")
    session.commit()
    loaded = get_config()
    return {
        "biller": dict(loaded.section("biller")),
        "fraud": dict(loaded.section("fraud")),
    }
