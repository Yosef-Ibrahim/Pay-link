"""Notifications (P4, Observer).

The service subscribes to payment events on the event bus. It renders a
template from /config for each configured channel and sends it. A failed send
is retried ``notifications.max_retries`` times, then marked ``undelivered``.
A notification failure never changes the payment.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from decimal import Decimal
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from paylink.config import Config
from paylink.events import (
    DomainEvent,
    EventBus,
    PaymentCompleted,
    PaymentFailed,
    PaymentUnknown,
)
from paylink.modules.notifications.models import NotificationRecord
from paylink.modules.payment_processing.models import PaymentRecord

logger = logging.getLogger(__name__)


class NotificationSender(Protocol):
    def send(self, recipient: str, body: str) -> None: ...


def _amount(value: Decimal) -> str:
    return f"{value:.2f}"


class NotificationService:
    def __init__(
        self,
        session: Session,
        *,
        config: Config,
        senders: Mapping[str, NotificationSender],
        bus: EventBus,
    ) -> None:
        self._session = session
        self._channels = [str(channel) for channel in config.sequence("notifications.channels")]
        self._max_retries = config.integer("notifications.max_retries")
        self._templates = dict(config.section("notifications.templates"))
        self._senders = dict(senders)
        self._bus = bus

    def register(self) -> None:
        for event_type in (PaymentCompleted, PaymentFailed, PaymentUnknown):
            self._bus.subscribe(event_type, self.on_event)

    def on_event(self, event: DomainEvent) -> None:
        try:
            self.handle(event)
        except Exception:
            logger.exception("Notification handler failed for %r", event)

    def handle(self, event: DomainEvent) -> None:
        """Process one event and let errors reach the caller (queue retry)."""
        self._notify(event)

    def _notify(self, event: DomainEvent) -> None:
        payment = self._session.scalar(
            select(PaymentRecord).where(
                PaymentRecord.reference == getattr(event, "reference", None)
            )
        )
        if payment is None:
            return
        template_key, values = self._template_values(event)
        template = self._templates.get(template_key)
        if template is None:
            logger.error("No notification template for '%s'", template_key)
            return
        body = str(template).format(**values)[:500]
        sent = self._session.scalar(
            select(NotificationRecord.id)
            .where(
                NotificationRecord.payment_id == payment.id,
                NotificationRecord.body == body,
            )
            .limit(1)
        )
        if sent is not None:
            logger.info("Notification already recorded for %s; skipping", payment.reference)
            return
        for channel in self._channels:
            self._deliver(payment, channel, body)

    @staticmethod
    def _template_values(event: DomainEvent) -> tuple[str, dict[str, str]]:
        if isinstance(event, PaymentCompleted):
            return (
                "completed",
                {
                    "reference": event.reference,
                    "amount": _amount(event.amount),
                    "fee": _amount(event.fee),
                },
            )
        if isinstance(event, PaymentFailed):
            return (
                "failed",
                {
                    "reference": event.reference,
                    "amount": _amount(event.amount),
                    "reason": event.reason,
                },
            )
        return "unknown", {"reference": event.reference}

    def _deliver(self, payment: PaymentRecord, channel: str, body: str) -> NotificationRecord:
        record = NotificationRecord(
            payment_id=payment.id,
            channel=channel,
            status="pending",
            retry_count=0,
            body=body,
        )
        self._session.add(record)
        sender = self._senders.get(channel)
        if sender is None:
            record.status = "undelivered"
            return record
        for attempt in range(self._max_retries + 1):
            try:
                sender.send(str(payment.customer_id), body)
            except Exception:
                logger.warning(
                    "Notification on %s failed for %s (attempt %s)",
                    channel,
                    payment.reference,
                    attempt + 1,
                )
                if attempt < self._max_retries:
                    record.retry_count = attempt + 1
                continue
            record.status = "delivered"
            return record
        record.status = "undelivered"
        record.retry_count = self._max_retries
        return record
