# PayLink Architecture — Phase 2

## Selected style

PayLink is a **hexagonal modular monolith**: one FastAPI application
(`src/paylink/main.py`) and one PostgreSQL 16 database. The business code is a
set of module packages under `src/paylink/modules/`. Each module owns its
domain rules, its tables and its HTTP routes. Modules interact through public
service classes or domain events, not by editing another module's internals.

Phase 2 implements every module in the table below. The schema has 19 tables
in five Alembic migrations (`0001_phase1_baseline`, `0002_phase2_schema`,
`0003_payment_flow`, `0004_event_bus`, `0005_seed_catalog`). The seed
migration inserts the ElectroCo, AquaCo and TopUpNet catalog entries, their
services and required inputs on a fresh database, and its downgrade removes
only those seeded rows. Docker Compose starts the API, PostgreSQL, three mock
billers (ElectroCo, AquaCo, TopUpNet) and three workers
(`worker-notifications`, `worker-reconciliation`, `worker-requery`), each from
its own component Dockerfile.

The choice of this style, and the alternatives, are in
[`docs/adr/0004-architecture-style.md`](adr/0004-architecture-style.md).

## Layers and dependency rule

Dependencies point inward toward the domain core:

```text
Inbound adapters  -> Application layer
Application layer -> Domain rules and application-owned contracts
Outbound adapters -> Domain/application contracts (they implement them)
```

| Layer | Where it lives in this repository |
|---|---|
| Inbound adapters | FastAPI routers in each module's `api.py`, `paylink/config_api.py`, the callback endpoint and `paylink/main.py`; the CLI client `paylink/cli.py` |
| Application layer | `service.py` files, `payment_processing/settlement.py`, `requery.py`, `fees_commissions/engine.py`, `biller_integration/factory.py` and `registry.py` |
| Domain rules | `payment_processing/states.py` and `fraud.py`, `fees_commissions/rules.py`, `payment_processing/idempotency.py`, `paylink/money.py`, `paylink/events.py` |
| Outbound adapters | `biller_integration/adapters.py` and `mocks/`, `notifications/senders.py` (`LoggingSender`), `outbox.py` (outbox bus and DB models), SQLAlchemy models and Alembic migrations |
| Composition root | `paylink/main.py` includes the routers; `paylink/deps.py` builds the runtime and rebuilds it when the config fingerprint changes; `paylink/runtime.py` builds adapters and senders from `/config` |

Practical notes on the as-built code:

- Money rules use `Decimal` and `NUMERIC(12, 2)`. No balance is stored as a
  mutable number; `WalletService.balance()` computes `total`, `held` and
  `available` from ledger rows.
- Each state change goes through `next_state()` in
  `payment_processing/states.py`; no other code assigns a payment state.
- The modules use a SQLAlchemy `Session` directly in their service classes.
  There is no separate repository class for every port. The module boundary
  and the service contract are the abstraction boundary.
- `payment_processing/api.py::_payment_service()` injects
  `OutboxPublisher(session)`. Payment events are written to `event_outbox` in
  the same transaction as the payment state and ledger change. Worker
  containers deliver them to Notifications and Reconciliation, and a third
  worker re-queries due `Unknown` payments.
- Admin fee and limit changes are validated, written atomically to the YAML
  files under `/config` (bind-mounted in Compose) and audited. Because
  `config.py` caches by file fingerprint and `deps.get_runtime()` rebuilds on
  a config identity change, the change applies without a redeploy.

## Module ownership and contracts

| Module | Folder | Owns tables | Public contract | Status |
|---|---|---|---|---|
| Accounts and Wallet | `modules/accounts_wallet/` | `customers`, `agents`, `wallets`, `ledger_entries`, `refund_requests` | `WalletService`; customer and wallet routes; admin block and agent routes | Implemented |
| Fees and Commissions | `modules/fees_commissions/` | `fee_rules` (read) | `FeeEngine` (quote, commission) | Implemented; rules loaded from `/config/fees.yaml` |
| Biller Catalog | `modules/biller_catalog/` | `billers`, `biller_services`, `required_inputs` | `BillerCatalog`; public and admin routes; audited writes | Implemented; seeded by migration `0005_seed_catalog` |
| Biller Integration | `modules/biller_integration/` | none | `BillerAdapter` protocol, `BillerAdapterFactory`, registry, ElectroCo (v1 and v2), AquaCo and TopUpNet adapters, three mock servers with env failure/delay/callback controls | Implemented |
| Payment Processing | `modules/payment_processing/` | `payments`, `payment_attempts`, `idempotency_records` | `PaymentService`, `OutcomeApplier`, payment/inquiry/callback/refund routes, daily totals report, `RequeryService` | Implemented |
| Notifications | `modules/notifications/` | `notifications` | `NotificationService`, `NotificationSender`; consumed by `worker-notifications` | Implemented; local `LoggingSender` for SMS and push |
| Reconciliation | `modules/reconciliation/` | `settlement_runs`, `reconciliation_items`, `reconciliation_watches` | `ReconciliationService`; admin routes; consumed by `worker-reconciliation` | Implemented; settlement file via admin route, `Unknown` watches via the event bus |
| Shared | `paylink/audit.py`, `config.py`, `config_api.py`, `events.py`, `outbox.py`, `worker.py`, `money.py`, `database.py`, `runtime.py`, `auth.py`, `deps.py`, `cli.py` | `audit_records`, `event_outbox`, `event_deliveries` | Audit writer, reloadable config loader and admin config routes, in-process bus, outbox bus and workers, money helpers, DB session, auth guard, CLI client | Implemented |

## How modules communicate

- **Public services (synchronous).** Payment Processing calls `WalletService`
  for hold, capture and release, `FeeEngine` for the fee and the agent
  commission, and `BillerAdapterFactory` for the biller adapter.
  Reconciliation uses `OutcomeApplier` and `WalletService` when a settlement
  file resolves an `Unknown` payment.
- **Domain events (Observer) through the outbox.** Payment Processing and
  Reconciliation publish `PaymentCompleted`, `PaymentFailed` or
  `PaymentUnknown` through `paylink.outbox.OutboxPublisher`. The publisher
  writes one `event_outbox` row in the same transaction as the payment state
  and ledger change. `paylink.worker` runs three consumers in separate Compose
  containers:
  - `worker-notifications` reads each new event, renders the template from
    `/config/notifications.yaml`, sends on each channel, retries
    `max_retries` times and marks the row `undelivered` if every attempt
    fails. A repeated event with the same payment and body is skipped.
  - `worker-reconciliation` reads `PaymentUnknown` events and creates one
    `reconciliation_watches` row (`waiting`) with an audit entry. The next
    settlement run that lists the payment clears the watch.
  - `worker-requery` polls due `Unknown` payments on the configured offsets
    (1, 5 and 15 minutes), calls the biller adapter, and publishes any new
    outcome through the outbox. Its config is reloaded each tick.
- **Delivery rules.** Each consumer has one `event_deliveries` row per event,
  written in the same transaction as its work. On PostgreSQL the worker
  claims rows with `FOR UPDATE SKIP LOCKED`. A failing handler is logged, the
  transaction rolls back, and the event stays pending for the next poll. Poll
  interval and batch size are in `/config/events.yaml`.
- **In-process bus.** `paylink.events.EventBus` is still the fast path for
  unit tests (`NotificationService.register()`). The API and the Compose
  workers use the outbox. A failed subscriber never stops the payment:
  `EventBus.publish()` logs the error and returns the failures. Decision and
  alternatives: [`docs/adr/0005-module-communication.md`](adr/0005-module-communication.md).

## Payment flow (as built)

1. `POST /inquiries` reads the active biller from the catalog, calls
   `adapter.inquire()` and adds the `FeeEngine` quote. The response has
   `amount`, `service_fee`, `total` and `biller_reference`.
2. `POST /payments` with the `Idempotency-Key` header:
   - check the stored key and request hash (same data returns the first
     payment; different data returns HTTP 409);
   - validate customer, active service, active biller and required inputs;
   - compute the fee and create the payment in `Initiated`;
   - store the idempotency record immediately after the payment row (so
     rejected/insufficient-funds results replay too; a concurrent unique-key
     violation rolls back and returns the stored result or 409);
   - run the fraud chain (blocked account, single limits, daily limit by
     verification level, velocity);
   - hold `amount + fee` with a wallet row lock. `available < amount` raises
     `InsufficientFunds` and rejects the payment;
   - move to `FundsHeld`, commit;
   - move to `SentToBiller` and call the biller adapter;
   - `OutcomeApplier` moves the state to `Completed`, `Failed` (then
     `Refunded` after the hold is released) or `Unknown` (hold stays held),
     updates the ledger, writes the audit row and publishes the event.
3. A live timeout becomes `Unknown`. `worker-requery` calls
   `requery.py` at the offsets in `/config/timeouts.yaml` (1, 5 and 15
   minutes). A late callback uses `POST /billers/{key}/callbacks`. A repeated
   callback on a terminal payment is ignored and written to the audit log.
4. `POST /admin/reconciliation/runs` compares a settlement file with payment
   rows (and writes an audit record). A `Failed` or `Refunded` payment that
   the file lists as paid is flagged for support and not changed. An `Unknown`
   payment is resolved from the file.
5. `worker-notifications` consumes the event and writes one `notifications`
   row per channel. Local SMS and push are written to the log through
   `LoggingSender`. `worker-reconciliation` creates a watch row for an
   `Unknown` payment.
6. `GET /admin/reports/daily` aggregates payment counts by state, fees earned
   on completed payments, commissions paid from the ledger, and failures per
   biller for a UTC date (FR-28). `PATCH /admin/config/fees` and
   `PATCH /admin/config/limits` persist validated config changes and audit
   them (FR-24).

## Data ownership

- PostgreSQL is the only database. Alembic migrations are in `migrations/`.
- Each module owns its tables (see the table above). The schema has foreign
  keys between tables, but only the owner service writes its own rows.
  Cross-module reads in the current code are read-only queries, for example
  Payment Processing reads customer and catalog rows to validate a payment.
- Ledger entries are the source of truth for wallet movements. A wallet row
  holds only the owner (`owner_type`, `owner_id`) and currency.
- Reconciliation records findings. It does not silently rewrite the history
  of a `Failed` payment that the biller file marks as paid.
- **Known gap:** after a velocity rejection, `PaymentService` sets
  `customers.blocked_until` on the Accounts and Wallet table. That write
  should move to an Accounts and Wallet use case. See
  [`docs/adr/0006-data-ownership.md`](adr/0006-data-ownership.md).
- The conceptual schema is in
  [`docs/design/database-er.mmd`](design/database-er.mmd). The current
  migration head is `0005_seed_catalog` (19 tables).

## Current runtime and deployment

```text
docker compose up --build -d
  -> db (PostgreSQL 16, health check)
  -> mock-electroco, mock-aquaco, mock-topupnet (health check /health)
  -> api (waits for all healthy, runs `alembic upgrade head` including the
     catalog seed, starts Uvicorn with 4 workers; ./config is read-write)
  -> worker-notifications, worker-reconciliation (wait for api healthy, then
     read `event_outbox` and call the module handlers; ./config read-only)
  -> worker-requery (waits for api and mocks healthy, polls due Unknown
     payments and calls the biller adapters)

GET /health  -> process is alive, no database call
GET /ready   -> SELECT 1 against PostgreSQL; 503 when the database is down
GET /docs    -> OpenAPI documentation

Admin routes -> X-Admin-Token header, value from PAYLINK_ADMIN_TOKEN
```

All business numbers live in `/config/*.yaml`. `paylink/config.py` fails at
startup when a value is missing. Admin edits to fees and limits are written
back to the host-mounted YAML files; the config fingerprint check reloads the
file and `deps.get_runtime()` rebuilds the runtime without a container
restart.

GitHub Actions (`.github/workflows/ci.yml`) has six jobs: `quality`,
`unit-tests` (coverage gate 70%), `hard-cases`, `postgres-integration`,
`docker-build` (validates Compose and builds all five component images) and
`deploy` on pushes to `main`. The deploy job starts the full Compose stack on
the runner, waits for `/health` and `/ready`, smoke-checks that the seeded
catalog contains ElectroCo, AquaCo and TopUpNet, and on failure prints
diagnostics and executes a rollback procedure step that stops the stack and
documents rebuilding the previous commit / `alembic downgrade -1`. A hosted
run needs a push to GitHub.

## Quality and verification approach

- Unit and API tests use SQLite; PostgreSQL tests are in `tests/integration/`.
- Current local results (17 December 2026, after closing the Phase 2 gaps):
  142 unit tests pass, package coverage 91.41% (gate 70%), 10 hard-case tests
  pass. Earlier domain-scoped coverage was 94%; see
  [`docs/non-functional-requirements.md`](non-functional-requirements.md) and
  [`docs/quality-analysis.md`](quality-analysis.md).
- The Compose stack was started and checked end to end on
  `http://127.0.0.1:8000` with a payment through the ElectroCo mock: wallet
  debit, hold, capture and audit rows were correct.

## Architecture diagram

The editable Mermaid source is at
[`docs/design/architecture.mmd`](design/architecture.mmd). It shows the
conceptual hexagonal layers. The as-built event-bus wiring and the current
limits are described in the sections above.
