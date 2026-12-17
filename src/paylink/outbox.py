"""Transactional outbox: the event bus that survives a process restart.

Publishers write an ``event_outbox`` row in the same database transaction as
the payment change. Consumers (worker containers) read events that they have
not handled yet and record one ``event_deliveries`` row per event in the same
transaction as their work.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    select,
)
from sqlalchemy.orm import Mapped, Session, mapped_column

from paylink.database import Base
from paylink.events import DomainEvent, event_payload


class EventOutboxRecord(Base):
    __tablename__ = "event_outbox"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[str] = mapped_column(Text, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class EventDeliveryRecord(Base):
    __tablename__ = "event_deliveries"
    __table_args__ = (UniqueConstraint("event_id", "consumer", name="uq_event_deliveries"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("event_outbox.id", ondelete="CASCADE"),
        nullable=False,
    )
    consumer: Mapped[str] = mapped_column(String(64), nullable=False)
    delivered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )


class OutboxPublisher:
    """Publish domain events by writing them to the outbox in the caller's transaction."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def publish(self, event: DomainEvent) -> list[tuple[object, Exception]]:
        self._session.add(
            EventOutboxRecord(
                event_type=type(event).__name__,
                payload=json.dumps(event_payload(event)),
                occurred_at=event.occurred_at,
            )
        )
        return []


def pending_events(session: Session, consumer: str, limit: int) -> list[EventOutboxRecord]:
    """Return outbox events this consumer has not delivered yet, oldest first."""
    delivered = select(EventDeliveryRecord.event_id).where(EventDeliveryRecord.consumer == consumer)
    query = (
        select(EventOutboxRecord)
        .where(EventOutboxRecord.id.not_in(delivered))
        .order_by(EventOutboxRecord.id)
        .limit(limit)
    )
    if session.bind is not None and session.bind.dialect.name == "postgresql":
        query = query.with_for_update(skip_locked=True)
    return list(session.scalars(query))
