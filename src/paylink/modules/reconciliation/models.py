from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from paylink.database import Base


class SettlementRunRecord(Base):
    __tablename__ = "settlement_runs"

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    biller_key: Mapped[str] = mapped_column(
        String(80), ForeignKey("billers.adapter_key", ondelete="RESTRICT"), nullable=False
    )
    run_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)


class ReconciliationItemRecord(Base):
    __tablename__ = "reconciliation_items"

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(
        Uuid(), ForeignKey("settlement_runs.id", ondelete="RESTRICT"), nullable=False
    )
    payment_id: Mapped[UUID | None] = mapped_column(
        Uuid(), ForeignKey("payments.id", ondelete="RESTRICT"), nullable=True
    )
    difference: Mapped[str] = mapped_column(String(500), nullable=False)
