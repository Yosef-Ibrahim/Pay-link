"""Admin configuration routes: adjust fee and limit values without a redeploy."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy.orm import Session

from paylink.api_docs import error_responses
from paylink.audit import record_audit
from paylink.auth import Principal, require_admin
from paylink.config import Config, ConfigError, get_config, update_yaml_section
from paylink.database import get_db_session
from paylink.modules.fees_commissions.engine import FeeEngine
from paylink.modules.fees_commissions.rules import build_rule
from paylink.modules.payment_processing.fraud import FraudChain

router = APIRouter(prefix="/admin/config", tags=["Admin"])


def _money(value: Decimal, field: str) -> Decimal:
    if not value.is_finite() or value.as_tuple().exponent < -2:
        raise ValueError(f"{field} must be finite with at most 2 decimal places")
    if value < 0:
        raise ValueError(f"{field} must not be negative")
    return value


class SinglePaymentLimit(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={"examples": [{"minimum": "5.00", "maximum": "10000.00"}]}
    )
    minimum: Decimal | None = Field(
        default=None, description="Minimum single payment in EGP.", examples=["5.00"]
    )
    maximum: Decimal | None = Field(
        default=None, description="Maximum single payment in EGP.", examples=["10000.00"]
    )

    @field_validator("minimum", "maximum")
    @classmethod
    def validate_amount(cls, value: Decimal | None) -> Decimal | None:
        return None if value is None else _money(value, "single payment limit")


class DailyLimits(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={"examples": [{"basic": "5000.00", "verified": "30000.00"}]}
    )
    basic: Decimal | None = Field(
        default=None, description="Daily limit for basic accounts.", examples=["5000.00"]
    )
    verified: Decimal | None = Field(
        default=None, description="Daily limit for verified accounts.", examples=["30000.00"]
    )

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
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "single_payment": {"minimum": "5.00", "maximum": "10000.00"},
                    "daily": {"basic": "5000.00", "verified": "30000.00"},
                }
            ]
        }
    )
    single_payment: SinglePaymentLimit | None = Field(
        default=None, description="Single payment range update."
    )
    daily: DailyLimits | None = Field(default=None, description="Daily limit update.")

    @model_validator(mode="after")
    def require_change(self) -> LimitsUpdate:
        if self.single_payment is None and self.daily is None:
            raise ValueError("Provide at least one limits section to update")
        return self


class FeesUpdate(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "rules": {"electroco": {"type": "fixed", "amount": "2.50"}},
                    "commission_rate": "0.40",
                }
            ]
        }
    )
    rules: dict[str, dict[str, Any] | None] | None = Field(
        default=None,
        description="Fee rule updates keyed by biller adapter key. Null removes a rule.",
    )
    default: dict[str, Any] | None = Field(
        default=None, description="Default fee rule for unknown billers."
    )
    promotion: dict[str, Any] | None = Field(
        default=None, description="Promotion settings (biller, UTC window, fee)."
    )
    commission_rate: Decimal | None = Field(
        default=None, description="Agent commission rate between 0 and 1.", examples=["0.40"]
    )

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


class ConfigResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "fees": {"rules": {"electroco": {"type": "fixed", "amount": "2.50"}}},
                    "limits": {
                        "single_payment": {"minimum": "5.00", "maximum": "10000.00"},
                        "daily": {"basic": "5000.00", "verified": "30000.00"},
                    },
                }
            ]
        }
    )
    fees: dict[str, Any] = Field(description="Current fee configuration.")
    limits: dict[str, Any] = Field(description="Current payment limit configuration.")


class LimitsResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "single_payment": {"minimum": "5.00", "maximum": "10000.00"},
                    "daily": {"basic": "5000.00", "verified": "30000.00"},
                }
            ]
        }
    )
    single_payment: dict[str, Any] = Field(description="Current single payment range.")
    daily: dict[str, Any] = Field(description="Current daily limits by level.")


class FeesResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "rules": {"electroco": {"type": "fixed", "amount": "2.50"}},
                    "default": {"type": "fixed", "amount": "0.00"},
                    "promotion": {
                        "biller_key": "aquaco",
                        "starts_at": "2026-12-01T00:00:00+00:00",
                        "ends_at": "2026-12-31T23:59:59+00:00",
                        "fee": "0.00",
                    },
                    "commission": {"rate": "0.40"},
                }
            ]
        }
    )
    rules: dict[str, Any] = Field(default_factory=dict, description="Fee rules per biller.")
    default: dict[str, Any] = Field(default_factory=dict, description="Default fee rule.")
    promotion: dict[str, Any] | None = Field(default=None, description="Active promotion.")
    commission: dict[str, Any] = Field(default_factory=dict, description="Commission settings.")


def _config_error(error: Exception) -> HTTPException:
    return HTTPException(status_code=422, detail=str(error))


@router.get(
    "",
    response_model=ConfigResponse,
    summary="[Admin only] Read fee and limit configuration",
    description=(
        "Admin-only endpoint. Returns the current fee rules and payment limits from /config."
    ),
    operation_id="admin_read_config",
    responses=error_responses(401, 403),
)
def read_config(_principal: Principal = Depends(require_admin)) -> ConfigResponse:
    config = get_config()
    return ConfigResponse(
        fees=dict(config.section("fees")),
        limits=dict(config.section("limits")),
    )


@router.patch(
    "/limits",
    response_model=LimitsResponse,
    summary="[Admin only] Update payment limits",
    description=(
        "Admin-only endpoint. Validates the new limits, writes limits.yaml atomically, "
        "reloads the runtime and writes an audit record. Invalid or reversed ranges return 422."
    ),
    operation_id="admin_update_limits",
    responses=error_responses(401, 403, 422),
)
def update_limits(
    request: LimitsUpdate,
    _principal: Principal = Depends(require_admin),
    session: Session = Depends(get_db_session),
) -> LimitsResponse:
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
    return LimitsResponse(**dict(get_config().section("limits")))


@router.patch(
    "/fees",
    response_model=FeesResponse,
    summary="[Admin only] Update fee rules",
    description=(
        "Admin-only endpoint. Validates fee rules, promotion dates and commission rate, "
        "writes fees.yaml atomically, reloads the runtime and writes an audit record. "
        "Invalid rules return 422."
    ),
    operation_id="admin_update_fees",
    responses=error_responses(401, 403, 422),
)
def update_fees(
    request: FeesUpdate,
    _principal: Principal = Depends(require_admin),
    session: Session = Depends(get_db_session),
) -> FeesResponse:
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
    return FeesResponse(**dict(get_config().section("fees")))
