"""Worker containers: Notifications, Reconciliation and Unknown re-query.

Each consumer runs in its own container in Docker Compose. The outbox workers
read the PostgreSQL outbox, call the module handler and record the delivery.
The re-query worker polls Unknown payments and calls the biller adapters at
the configured offsets.

Run: ``python -m paylink.worker notifications``,
``python -m paylink.worker reconciliation`` or
``python -m paylink.worker requery``.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import signal
import threading
from collections.abc import Callable, Mapping
from datetime import datetime
from types import FrameType
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

import paylink.models  # noqa: F401  (registers every table)
from paylink.audit import record_audit
from paylink.config import Config, get_config
from paylink.database import SessionLocal
from paylink.events import EventBus, PaymentUnknown, event_from_payload
from paylink.modules.biller_integration.factory import BillerAdapterFactory
from paylink.modules.notifications.senders import LoggingSender
from paylink.modules.notifications.service import NotificationSender, NotificationService
from paylink.modules.payment_processing.models import PaymentRecord
from paylink.modules.payment_processing.requery import RequeryOutcome, RequeryService
from paylink.modules.reconciliation.models import ReconciliationWatchRecord
from paylink.outbox import EventDeliveryRecord, EventOutboxRecord, OutboxPublisher, pending_events
from paylink.runtime import build_adapters

logger = logging.getLogger(__name__)

CONSUMERS = ("notifications", "reconciliation", "requery")

EventHandler = Callable[[Session, Any], None]


def deliver_event(
    session: Session,
    consumer: str,
    record: EventOutboxRecord,
    handler: EventHandler,
) -> None:
    """Handle one event and record the delivery in the same transaction."""
    event = event_from_payload(record.event_type, json.loads(record.payload))
    handler(session, event)
    session.add(EventDeliveryRecord(event_id=record.id, consumer=consumer))
    session.commit()


def process_pending(
    session: Session,
    consumer: str,
    handler: EventHandler,
    limit: int,
) -> int:
    """Deliver up to ``limit`` pending events. A failing event stays pending."""
    processed = 0
    for record in pending_events(session, consumer, limit):
        try:
            deliver_event(session, consumer, record, handler)
        except Exception:
            session.rollback()
            logger.exception(
                "Consumer %s failed on event %s (%s); it stays pending",
                consumer,
                record.id,
                record.event_type,
            )
            continue
        processed += 1
    return processed


def notification_handler(
    config: Config,
    senders: Mapping[str, NotificationSender],
) -> EventHandler:
    def handle(session: Session, event: Any) -> None:
        service = NotificationService(session, config=config, senders=senders, bus=EventBus())
        service.handle(event)

    return handle


def reconciliation_handler() -> EventHandler:
    def handle(session: Session, event: Any) -> None:
        if not isinstance(event, PaymentUnknown):
            return
        payment = session.scalar(
            select(PaymentRecord).where(PaymentRecord.reference == event.reference)
        )
        if payment is None:
            return
        existing = session.scalar(
            select(ReconciliationWatchRecord).where(
                ReconciliationWatchRecord.payment_id == payment.id
            )
        )
        if existing is not None:
            return
        session.add(
            ReconciliationWatchRecord(
                payment_id=payment.id,
                reference=payment.reference,
                status="waiting",
                created_at=event.occurred_at,
            )
        )
        record_audit(
            session,
            actor="reconciliation",
            reason="Unknown payment waiting for the settlement file",
            payment_id=payment.id,
        )

    return handle


def build_handler(consumer: str, config: Config) -> EventHandler:
    if consumer == "notifications":
        channels = [str(channel) for channel in config.sequence("notifications.channels")]
        senders = {channel: LoggingSender(channel) for channel in channels}
        return notification_handler(config, senders)
    if consumer == "reconciliation":
        return reconciliation_handler()
    raise ValueError(f"Unknown consumer '{consumer}'")


def run_loop(
    consumer: str,
    session_factory: sessionmaker[Session],
    handler: EventHandler,
    *,
    poll_interval: float,
    batch_size: int,
    stop: threading.Event | None = None,
) -> None:
    stopping = stop or threading.Event()
    while not stopping.is_set():
        with session_factory() as session:
            processed = process_pending(session, consumer, handler, batch_size)
        if processed == 0:
            stopping.wait(poll_interval)


def requery_tick(
    session: Session,
    *,
    config: Config,
    adapters: BillerAdapterFactory,
    now: datetime | None = None,
) -> list[RequeryOutcome]:
    """Run one re-query pass for payments whose next offset is due."""

    async def execute() -> list[RequeryOutcome]:
        service = RequeryService(
            session,
            config=config,
            adapters=adapters,
            bus=OutboxPublisher(session),
        )
        return await service.run_due(now)

    return asyncio.run(execute())


def run_requery_loop(
    session_factory: sessionmaker[Session],
    *,
    poll_interval: float,
    stop: threading.Event | None = None,
    config_loader: Callable[[], Config] | None = None,
) -> None:
    stopping = stop or threading.Event()
    loader = config_loader or get_config
    while not stopping.is_set():
        outcomes: list[RequeryOutcome] = []
        try:
            config = loader()
            timeout = float(config.integer("biller.live_timeout_seconds"))

            async def execute() -> list[RequeryOutcome]:
                async with httpx.AsyncClient(timeout=timeout) as client:
                    adapters = build_adapters(config, client)
                    with session_factory() as session:
                        service = RequeryService(
                            session,
                            config=config,
                            adapters=adapters,
                            bus=OutboxPublisher(session),
                        )
                        return await service.run_due()

            outcomes = asyncio.run(execute())
        except Exception:
            logger.exception("Re-query tick failed; it will retry on the next poll")
        if not outcomes:
            stopping.wait(poll_interval)


def _stop(signum: int, _frame: FrameType | None) -> None:
    raise KeyboardInterrupt(f"Signal {signum}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="PayLink event-bus worker")
    parser.add_argument("consumer", choices=CONSUMERS)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")

    config = get_config()
    poll_interval = float(config.decimal("events.poll_interval_seconds"))
    batch_size = config.integer("events.batch_size")
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    logger.info("Worker %s started", args.consumer)
    try:
        if args.consumer == "requery":
            run_requery_loop(SessionLocal, poll_interval=poll_interval)
        else:
            handler = build_handler(args.consumer, config)
            run_loop(
                args.consumer,
                SessionLocal,
                handler,
                poll_interval=poll_interval,
                batch_size=batch_size,
            )
    except KeyboardInterrupt:
        logger.info("Worker %s stopped", args.consumer)


if __name__ == "__main__":
    main()
