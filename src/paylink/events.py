"""In-process event bus (Observer pattern).

Modules publish domain events. Subscribers react. A failing subscriber never
breaks the publisher: failures are logged and returned to the caller.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

logger = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class DomainEvent:
    occurred_at: datetime = field(default_factory=_now)


@dataclass(frozen=True)
class PaymentCompleted(DomainEvent):
    reference: str = ""
    customer_id: UUID | None = None
    amount: Decimal = Decimal("0.00")
    fee: Decimal = Decimal("0.00")


@dataclass(frozen=True)
class PaymentFailed(DomainEvent):
    reference: str = ""
    customer_id: UUID | None = None
    amount: Decimal = Decimal("0.00")
    reason: str = ""


@dataclass(frozen=True)
class PaymentUnknown(DomainEvent):
    reference: str = ""
    customer_id: UUID | None = None
    amount: Decimal = Decimal("0.00")


Handler = Callable[[DomainEvent], None]


class EventBus:
    """Minimal synchronous observer registry."""

    def __init__(self) -> None:
        self._handlers: dict[type[DomainEvent], list[Handler]] = defaultdict(list)

    def subscribe(self, event_type: type[DomainEvent], handler: Handler) -> None:
        self._handlers[event_type].append(handler)

    def subscribers(self, event_type: type[DomainEvent]) -> list[Handler]:
        return list(self._handlers.get(event_type, ()))

    def publish(self, event: DomainEvent) -> list[tuple[Handler, Exception]]:
        """Call every subscriber. Return the failures instead of raising them."""
        failures: list[tuple[Handler, Exception]] = []
        for event_type in type(event).__mro__:
            for handler in self._handlers.get(event_type, ()):
                try:
                    handler(event)
                except Exception as exc:  # a subscriber must never stop the payment
                    logger.exception("Event handler %r failed for %r", handler, event)
                    failures.append((handler, exc))
        return failures
