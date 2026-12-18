from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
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


class CustomerRecord(Base):
    __tablename__ = "customers"
    __table_args__ = (
        CheckConstraint(
            "verification_level IN ('basic', 'verified')",
            name="ck_customers_verification_level",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    verification_level: Mapped[str] = mapped_column(String(32), nullable=False, default="basic")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    blocked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class AgentRecord(Base):
    __tablename__ = "agents"

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class WalletRecord(Base):
    __tablename__ = "wallets"
    __table_args__ = (
        CheckConstraint("owner_type IN ('customer', 'agent')", name="ck_wallets_owner_type"),
        CheckConstraint("currency = 'EGP'", name="ck_wallets_currency"),
        UniqueConstraint("owner_type", "owner_id", name="uq_wallets_owner"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(Uuid(), nullable=False)
    owner_type: Mapped[str] = mapped_column(String(16), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="EGP")


class LedgerEntryRecord(Base):
    __tablename__ = "ledger_entries"

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    wallet_id: Mapped[UUID] = mapped_column(
        Uuid(), ForeignKey("wallets.id", ondelete="RESTRICT"), nullable=False
    )
    payment_id: Mapped[UUID | None] = mapped_column(
        Uuid(), ForeignKey("payments.id", ondelete="RESTRICT"), nullable=True
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    entry_type: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class RefundRequestRecord(Base):
    __tablename__ = "refund_requests"
    __table_args__ = (
        CheckConstraint(
            "amount IS NULL OR amount > 0",
            name="ck_refund_requests_amount_positive",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    payment_id: Mapped[UUID] = mapped_column(
        Uuid(), ForeignKey("payments.id", ondelete="RESTRICT"), nullable=False
    )
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reviewed_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    requested_by_customer_id: Mapped[UUID | None] = mapped_column(
        Uuid(), ForeignKey("customers.id", ondelete="RESTRICT"), nullable=True
    )
    requested_by_agent_id: Mapped[UUID | None] = mapped_column(
        Uuid(), ForeignKey("agents.id", ondelete="RESTRICT"), nullable=True
    )
    amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
