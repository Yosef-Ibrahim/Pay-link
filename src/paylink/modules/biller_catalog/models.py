from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from paylink.database import Base


class BillerRecord(Base):
    __tablename__ = "billers"

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    adapter_key: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False)
    services: Mapped[list[BillerServiceRecord]] = relationship(
        back_populates="biller", cascade="save-update, merge"
    )


class BillerServiceRecord(Base):
    __tablename__ = "biller_services"
    __table_args__ = (
        CheckConstraint("minimum_amount >= 0", name="ck_biller_services_minimum_amount"),
        CheckConstraint(
            "maximum_amount >= minimum_amount",
            name="ck_biller_services_amount_range",
        ),
        UniqueConstraint("biller_id", "name", name="uq_biller_services_biller_name"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    biller_id: Mapped[UUID] = mapped_column(
        Uuid(), ForeignKey("billers.id", ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    minimum_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    maximum_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False)
    biller: Mapped[BillerRecord] = relationship(back_populates="services")
    required_inputs: Mapped[list[RequiredInputRecord]] = relationship(
        back_populates="service", cascade="all, delete-orphan"
    )
    fee_rules: Mapped[list[FeeRuleRecord]] = relationship(
        back_populates="service", cascade="all, delete-orphan"
    )


class RequiredInputRecord(Base):
    __tablename__ = "required_inputs"
    __table_args__ = (
        UniqueConstraint("service_id", "field_name", name="uq_required_inputs_service_field"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    service_id: Mapped[UUID] = mapped_column(
        Uuid(), ForeignKey("biller_services.id", ondelete="RESTRICT"), nullable=False
    )
    field_name: Mapped[str] = mapped_column(String(120), nullable=False)
    data_type: Mapped[str] = mapped_column(String(32), nullable=False)
    service: Mapped[BillerServiceRecord] = relationship(back_populates="required_inputs")


class FeeRuleRecord(Base):
    """A stored fee rule for one biller service.

    The rule itself (fixed, percentage or tiered) stays a Strategy object built
    from the ``configuration`` mapping; this table keeps the rule next to the
    service it belongs to, with the window in which it applies.
    """

    __tablename__ = "fee_rules"
    __table_args__ = (
        CheckConstraint(
            "starts_at IS NULL OR ends_at IS NULL OR starts_at <= ends_at",
            name="ck_fee_rules_date_range",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    service_id: Mapped[UUID] = mapped_column(
        Uuid(),
        ForeignKey("biller_services.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    rule_type: Mapped[str] = mapped_column(String(32), nullable=False)
    configuration: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    service: Mapped[BillerServiceRecord] = relationship(back_populates="fee_rules")
