"""Audit trail shared by every module (FR-25)."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, String, Uuid, func
from sqlalchemy.orm import Mapped, Session, mapped_column

from paylink.database import Base


class AuditRecord(Base):
    __tablename__ = "audit_records"

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    payment_id: Mapped[UUID | None] = mapped_column(
        Uuid(), ForeignKey("payments.id", ondelete="RESTRICT"), nullable=True
    )
    wallet_id: Mapped[UUID | None] = mapped_column(
        Uuid(), ForeignKey("wallets.id", ondelete="RESTRICT"), nullable=True
    )
    actor: Mapped[str] = mapped_column(String(120), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


def record_audit(
    session: Session,
    *,
    actor: str,
    reason: str,
    payment_id: UUID | None = None,
    wallet_id: UUID | None = None,
) -> AuditRecord:
    """Write one audit row. The caller commits with the rest of its transaction."""
    record = AuditRecord(
        actor=actor,
        reason=reason,
        payment_id=payment_id,
        wallet_id=wallet_id,
    )
    session.add(record)
    return record
