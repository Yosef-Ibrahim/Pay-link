# PayLink Architecture — Phase 2

## Selected style

PayLink is a **hexagonal modular monolith**: one FastAPI application
(`src/paylink/main.py`) and one PostgreSQL 16 database. The business code is a
set of module packages under `src/paylink/modules/`. Each module owns its
domain rules, its tables and its HTTP routes. Modules interact through public
service classes or domain events, not by editing another module's internals.

Phase 2 implements every module in the table below. The schema has 16 tables
in three Alembic migrations (`0001_phase1_baseline`, `0002_phase2_schema`,
`0003_payment_flow`). Docker Compose starts the API, PostgreSQL and three mock
billers (ElectroCo, AquaCo, TopUpNet).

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
| Inbound adapters | FastAPI routers in each module's `api.py`, the callback endpoint, and `paylink/main.py` |
| Application layer | `service.py` files, `payment_processing/settlement.py`, `requery.py`, `fees_commissions/engine.py`, `biller_integration/factory.py` and `registry.py` |
| Domain rules | `payment_processing/states.py` and `fraud.py`, `fees_commissions/rules.py`, `payment_processing/idempotency.py`, `paylink/money.py`, `paylink/events.py` |
| Outbound adapters | `biller_integration/adapters.py` and `mocks/`, `notifications/senders.py` (`LoggingSender`), SQLAlchemy models and Alembic migrations |
| Composition root | `paylink/main.py` includes the routers; `paylink/deps.py` builds the runtime once; `paylink/runtime.py` builds adapters and senders from `/config` |

Practical notes on the as-built code:

- Money rules use `Decimal` and `NUMERIC(12, 2)`. No balance is stored as a
  mutable number; `WalletService.balance()` computes `total`, `held` and
  `available` from ledger rows.
- Each state change goes through `next_state()` in
  `payment_processing/states.py`; no other code assigns a payment state.
- The modules use a SQLAlchemy `Session` directly in their service classes.
  There is no separate repository class for every port. The module boundary
  and the service contract are the abstraction boundary.
- `payment_processing/api.py::_payment_service()` creates one `EventBus` per
  request and registers `NotificationService` on it. The bus is in-process.

## Module ownership and contracts

| Module | Folder | Owns tables | Public contract | Status |
|---|---|---|---|---|
| Accounts and Wallet | `modules/accounts_wallet/` | `customers`, `agents`, `wallets`, `ledger_entries`, `refund_requests` | `WalletService`; customer and wallet routes; admin block route | Implemented |
| Fees and Commissions | `modules/fees_commissions/` | `fee_rules` (read) | `FeeEngine` (quote, commission) | Implemented; rules loaded from `/config/fees.yaml` |
| Biller Catalog | `modules/biller_catalog/` | `billers`, `biller_services`, `required_inputs` | `BillerCatalog`; public and admin routes | Implemented |
| Biller Integration | `modules/biller_integration/` | none | `BillerAdapter` protocol, `BillerAdapterFactory`, registry, ElectroCo (v1 and v2), AquaCo and TopUpNet adapters, three mock servers | Implemented |
| Payment Processing | `modules/payment_processing/` | `payments`, `payment_attempts`, `idempotency_records` | `PaymentService`, `OutcomeApplier`, payment/inquiry/callback/refund routes | Implemented |
| Notifications | `modules/notifications/` | `notifications` | `NotificationService` (event subscriber), `NotificationSender` | Implemented; local `LoggingSender` for SMS and push |
| Reconciliation | `modules/reconciliation/` | `settlement_runs`, `reconciliation_items` | `ReconciliationService`; admin routes | Implemented; triggered by an admin request |
| Shared | `paylink/audit.py`, `events.py`, `money.py`, `config.py`, `database.py`, `runtime.py`, `auth.py`, `deps.py` | `audit_records` | Audit writer, event bus, money helpers, config loader, DB session, auth guard | Implemented |

## How modules communicate

- **Public services (synchronous).** Payment Processing calls `WalletService`
  for hold, capture and release, `FeeEngine` for the fee and the agent
  commission, and `BillerAdapterFactory` for the biller adapter.
  Reconciliation uses `OutcomeApplier` and `WalletService` when a settlement
  file resolves an `Unknown` payment.
- **Domain events (Observer).** After the ledger change is committed,
  Payment Processing publishes `PaymentCompleted`, `PaymentFailed` or
  `PaymentUnknown` on `paylink.events.EventBus`. `NotificationService`
  subscribes to these three events. It renders a template from
  `/config/notifications.yaml`, sends on each configured channel, retries
  `max_retries` times and marks the row `undelivered` if every attempt fails.
  A failed subscriber never stops the payment: `EventBus.publish()` logs the
  error and returns the failures.
- **Current limit.** The event bus is in-process and built for each request.
  `docker-compose.yml` has no broker container, and Notifications and
  Reconciliation are not separate services. The options and the planned
  evolution are in
  [`docs/adr/0005-module-communication.md`](adr/0005-module-communication.md).
  Moving to a broker-backed consumer in Compose is still open work.

## Payment flow (as built)

1. `POST /inquiries` reads the active biller from the catalog, calls
   `adapter.inquire()` and adds the `FeeEngine` quote. The response has
   `amount`, `service_fee`, `total` and `biller_reference`.
2. `POST /payments` with the `Idempotency-Key` header:
   - check the stored key and request hash (same data returns the first
     payment; different data returns HTTP 409);
   - validate customer, active service, active biller and required inputs;
   - compute the fee and create the payment in `Initiated`;
   - run the fraud chain (blocked account, single limits, daily limit by
     verification level, velocity);
   - hold `amount + fee` with a wallet row lock. `available < amount` raises
     `InsufficientFunds` and rejects the payment;
   - move to `FundsHeld`, store the idempotency record, commit;
   - move to `SentToBiller` and call the biller adapter;
   - `OutcomeApplier` moves the state to `Completed`, `Failed` (then
     `Refunded` after the hold is released) or `Unknown` (hold stays held),
     updates the ledger, writes the audit row and publishes the event.
3. A live timeout becomes `Unknown`. `requery.py` re-queries at the offsets in
   `/config/timeouts.yaml` (1, 5 and 15 minutes). A late callback uses
   `POST /billers/{key}/callbacks`. A repeated callback on a terminal payment
   is ignored and written to the audit log.
4. `POST /admin/reconciliation/runs` compares a settlement file with payment
   rows. A `Failed` or `Refunded` payment that the file lists as paid is
   flagged for support and not changed. An `Unknown` payment is resolved from
   the file.
5. Notifications write one `notifications` row per channel. Local SMS and push
   are written to the log through `LoggingSender`.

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
  migration head is `0003_payment_flow` (16 tables).

## Current runtime and deployment

```text
docker compose up --build -d
  -> db (PostgreSQL 16, health check)
  -> mock-electroco, mock-aquaco, mock-topupnet (health check /health)
  -> api (waits for all healthy, runs `alembic upgrade head`, starts Uvicorn)

GET /health  -> process is alive, no database call
GET /ready   -> SELECT 1 against PostgreSQL; 503 when the database is down
GET /docs    -> OpenAPI documentation

Admin routes -> X-Admin-Token header, value from PAYLINK_ADMIN_TOKEN
```

All business numbers live in `/config/*.yaml`. `paylink/config.py` fails at
startup when a value is missing.

GitHub Actions (` .github/workflows/ci.yml`) has five jobs: `quality`,
`unit-tests` (coverage gate 70%), `hard-cases`, `postgres-integration` and
`docker-build`. A deploy job on `main` with a local Compose start and health
check is not in the workflow yet. Hosted runs need a push to GitHub.

## Quality and verification approach

- Unit and API tests use SQLite; PostgreSQL tests are in `tests/integration/`.
- Current local results (16 December 2026): 99 unit tests pass, package
  coverage 88.97% (gate 70%), domain-scoped coverage 90%, 10 hard-case tests
  pass. Details and gaps are in
  [`docs/non-functional-requirements.md`](non-functional-requirements.md).
- The Compose stack was started and checked end to end on
  `http://127.0.0.1:8000` with a payment through the ElectroCo mock: wallet
  debit, hold, capture and audit rows were correct.

## Architecture diagram

The editable Mermaid source is at
[`docs/design/architecture.mmd`](design/architecture.mmd). It shows the
conceptual hexagonal layers. The as-built event-bus wiring and the current
limits are described in the sections above.
