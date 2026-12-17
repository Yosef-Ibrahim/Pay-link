from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from paylink.database import Base


class PaymentRecord(Base):
    __tablename__ = "payments"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_payments_amount_positive"),
        CheckConstraint("fee >= 0", name="ck_payments_fee_nonnegative"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    customer_id: Mapped[UUID] = mapped_column(
        Uuid(), ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False
    )
    agent_id: Mapped[UUID | None] = mapped_column(
        Uuid(), ForeignKey("agents.id", ondelete="RESTRICT"), nullable=True
    )
    service_id: Mapped[UUID] = mapped_column(
        Uuid(), ForeignKey("biller_services.id", ondelete="RESTRICT"), nullable=False
    )
    reference: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    fee: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    state: Mapped[str] = mapped_column(String(32), nullable=False)
    biller_key: Mapped[str] = mapped_column(String(80), nullable=False, server_default="")
    biller_reference: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class PaymentAttemptRecord(Base):
    __tablename__ = "payment_attempts"

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    payment_id: Mapped[UUID] = mapped_column(
        Uuid(), ForeignKey("payments.id", ondelete="RESTRICT"), nullable=False
    )
    biller_reference: Mapped[str | None] = mapped_column(String(120), nullable=True)
    result: Mapped[str] = mapped_column(String(32), nullable=False)
    attempted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class IdempotencyRecord(Base):
    __tablename__ = "idempotency_records"
    __table_args__ = (UniqueConstraint("key", name="uq_idempotency_records_key"),)

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    payment_id: Mapped[UUID] = mapped_column(
        Uuid(), ForeignKey("payments.id", ondelete="RESTRICT"), nullable=False
    )
    key: Mapped[str] = mapped_column(String(255), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # The response the first request produced, replayed verbatim on a repeat.
    # Nullable for rows written before this column existed.
    response_body: Mapped[dict | None] = mapped_column(JSON, nullable=True)
