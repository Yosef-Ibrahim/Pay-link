# ADR 0005 — Module communication through a service layer and an event bus

- Status: accepted (replaces the earlier in-process-only decision)
- Date: 2026-12-16

## Context

Payments must not fail because an SMS provider is down (hard case 5), and
Notifications and Reconciliation must react to payment outcomes without
Payment Processing knowing their internals. The brief asks for one
asynchronous flow (events inside the application first, then through a broker
or event bus in Phase 2) and for Notifications and Reconciliation to evolve to
an event-driven or service-based style running in Docker Compose.

The first build wired an in-process `EventBus` per HTTP request. That passed
the unit tests but had two limits: a crash after the payment commit lost the
event, and Notifications and Reconciliation still ran inside the API process.

## Options considered

| Option | Pros | Cons |
|---|---|---|
| A. Direct synchronous calls between modules | Easy to follow; no extra class | Payment waits for SMS and push; a provider exception can fail the payment; Payment Processing must import Notification code |
| B. In-process event bus only (previous step) | No extra container; simple unit tests; events are plain dataclasses | Delivery dies with the process; no outbox, so a crash after commit loses a notification; Notifications and Reconciliation run in the API process |
| **C. PostgreSQL transactional outbox with worker consumers in Compose (chosen)** | The event row commits in the same ACID transaction as the payment state and ledger change, so a crash cannot lose it; no new container image or Python dependency; workers are separate containers in Compose; one database for events, payments and markers; unit tests run on SQLite without a server | We implement the queue rules ourselves (delivery markers, `FOR UPDATE SKIP LOCKED` on PostgreSQL); polling adds latency up to the configured poll interval; PostgreSQL carries the event load; no dead-letter table yet |
| D. Redis Streams as broker with consumers in Compose | Small broker container; consumer groups, pending lists and retry built in; light payloads | New `redis` dependency and container; a second data store to run and back up; a crash between the payment commit and the publish still loses the event unless an outbox is added; needs another health check and CI service |
| E. RabbitMQ as broker with consumers in Compose | Strong routing, acknowledgements and retry queues; a well-known message broker | Heaviest setup (broker image, user, virtual host, exchange and queue declarations); same dual-write problem as D, so still needs an outbox or a two-phase publish; more Compose and CI time for a team of four |

## Decision

Use option C:

- **Publish in the payment transaction.** `OutboxPublisher` in
  `paylink/outbox.py` implements the same `publish(event)` contract as
  `EventBus`. It writes an `event_outbox` row (event type, JSON payload,
  time) in the caller's SQLAlchemy session. Payment Processing injects it in
  `payment_processing/api.py`, and Reconciliation injects it when a settlement
  run resolves an `Unknown` payment. The event commits or rolls back with the
  payment change.
- **Two worker containers.** `docker-compose.yml` adds
  `worker-notifications` and `worker-reconciliation`. Both use the API image
  with `python -m paylink.worker <consumer>`. They wait for the API container
  to be healthy, so migration `0004_event_bus` is already applied.
- **Notifications consumer.** It reads each undelivered `PaymentCompleted`,
  `PaymentFailed` or `PaymentUnknown` event, reuses `NotificationService`
  against a worker-owned session, writes notification rows and records an
  `event_deliveries` row (`consumer = 'notifications'`) in the same
  transaction. A send failure retries `notifications.max_retries` times and
  marks the row `undelivered`. A repeated event with the same payment and
  body is skipped.
- **Reconciliation consumer.** It reads `PaymentUnknown` events and creates
  one `reconciliation_watches` row (`status = waiting`) per payment, with an
  audit row. The nightly settlement run clears the watch when the file lists
  that payment.
- **Delivery rules.** Each worker claims pending rows with
  `FOR UPDATE SKIP LOCKED` on PostgreSQL. One transaction covers the handler
  work and the delivery marker. On an error the transaction rolls back, the
  error is logged and the event stays pending for the next poll. Delivery is
  at-least-once; handlers are idempotent (delivery marker, watch unique key,
  duplicate notification check).
- **Configuration.** Poll interval and batch size are in
  `/config/events.yaml` (`events.poll_interval_seconds = 1`,
  `events.batch_size = 20`).
- **In-process bus stays for unit tests.** `NotificationService.register()`
  on `EventBus` remains the fast test path; the production path uses the
  outbox and the workers.

## Consequences

- Hard case 5 still holds: the payment commits before any SMS or push work. A
  provider failure is handled in the worker and never changes the payment.
- A crash after the payment commit does not lose the notification, because
  the event row is part of the same commit.
- Two new containers and three new tables (`event_outbox`,
  `event_deliveries`, `reconciliation_watches`; the schema was 19 tables at this
  decision, migration head `0004_event_bus`).
- Limits to know about:
  - Latency is up to one poll interval (1 second by default).
  - A poison event that always fails is retried every poll; there is no
    attempt counter or dead-letter table yet.
  - Two workers of the same consumer can run safely, but the delivery marker
    is the only lock; there is no offset or replay tool yet.
