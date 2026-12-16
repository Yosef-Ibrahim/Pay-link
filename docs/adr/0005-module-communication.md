# ADR 0005 — Module communication through a service layer and an in-process event bus

- Status: accepted for the Phase 2 code; broker step open
- Date: 2026-12-16

## Context

Payments must not fail because an SMS provider is down (hard case 5), and
Notifications and Reconciliation must react to payment outcomes without
Payment Processing knowing their internals. The brief asks for one
asynchronous flow (events inside the application first, then through a broker
in Phase 2) and for Notifications and Reconciliation to evolve to an
event-driven or service-based style running in Docker Compose. The current
Compose file starts only the API, PostgreSQL and three mock billers.

## Options considered

| Option | Pros | Cons |
|---|---|---|
| A. Direct synchronous calls between modules | Easy to follow; no extra class | Payment waits for SMS and push; a provider exception can roll back or fail the payment; Payment Processing must import Notification code, so modules are coupled |
| **B. In-process event bus (Observer) with a thin service layer (chosen for the current code)** | Payment publishes an event after the ledger commit; a failing subscriber is logged and returned, never raised; no extra container; easy to test in the unit suite; events are plain dataclasses that a broker can carry later | Delivery dies with the process; no outbox, so a crash after commit can lose a notification; the bus is built per request in the API; Notifications and Reconciliation still run in the API process, not in a separate service |
| C. Message broker (RabbitMQ, Redis Streams or Kafka) with separate Notifications and Reconciliation consumers in Compose | Durable queue; consumer can retry and restart on its own; real service split and independent scaling; matches the brief's Phase 2 evolution | One or more extra containers; new failure modes (broker down, duplicate delivery, consumer offset); needs an outbox or publish-after-commit rule; more local setup and CI time |

## Decision

Use option B now:

- Modules call each other's public service classes for synchronous work:
  `WalletService`, `FeeEngine`, `BillerAdapterFactory` and `OutcomeApplier`.
- Payment Processing publishes `PaymentCompleted`, `PaymentFailed` and
  `PaymentUnknown` on `paylink.events.EventBus` after it commits the state
  and the ledger change.
- `NotificationService` subscribes to those events, renders templates from
  `/config/notifications.yaml`, delivers on each channel, retries
  `max_retries` times and marks `undelivered` on final failure.
- `EventBus.publish()` catches subscriber errors, logs them and returns them.
  A subscriber failure never changes the payment result.
- Reconciliation is triggered by `POST /admin/reconciliation/runs` and uses
  the same `OutcomeApplier` for `Unknown` outcomes. It does not subscribe to
  events yet.

## Consequences

- Hard case 5 holds: a dead SMS sender still lets the payment complete.
- Domain events are small frozen dataclasses; they do not import FastAPI or
  SQLAlchemy, so a broker message can reuse them.
- Current limits, to close in the next step:
  1. Add a broker container to `docker-compose.yml`.
  2. Add a small outbox table or a reliable publish step so an event is not
     lost when the API crashes after commit.
  3. Move `NotificationService` and reconciliation execution into consumer
     processes that read the same events, and make each consumer idempotent
     by payment reference.
  4. Keep the in-process path for the unit tests and add a Compose
     integration test for the broker flow.
- Until step 3 is done, the brief's "Notifications and Reconciliation evolved
  in Compose" deliverable is not complete. This ADR records the decision and
  the gap honestly.
