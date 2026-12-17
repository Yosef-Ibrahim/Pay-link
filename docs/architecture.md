# Architecture

PayLink is a **hexagonal modular monolith**: one FastAPI application
(`src/paylink/main.py`), one PostgreSQL database, and business code split into
module packages under `src/paylink/modules/`. Each module owns its rules, its
tables and its HTTP routes. Modules talk through public service classes or
domain events; no module edits another module's rows behind its back.

The database has **21 tables** built by **seven Alembic migrations**
(`0001_phase1` … `0007_funding_sources`). The style and the alternatives are in
[adr/0004-architecture-style.md](adr/0004-architecture-style.md).

## Layers and the dependency rule

```text
Inbound adapters   -> application layer
Application layer  -> domain rules and application-owned contracts
Outbound adapters  -> implement domain/application contracts
```

| Layer | Where it lives |
|---|---|
| Inbound adapters | FastAPI routers in each module's `api.py`, `paylink/config_api.py`, `paylink/admin_console.py`, the callback route, `paylink/main.py`; the CLI `paylink/cli.py`; the console in `frontend/` |
| Application layer | the `service.py` files, `payment_processing/settlement.py`, `requery.py`, `fees_commissions/engine.py`, `accounts_wallet/funding.py`, `biller_catalog/csv_import.py`, `biller_integration/factory.py` and `registry.py` |
| Domain rules | `payment_processing/states.py` and `fraud.py`, `fees_commissions/rules.py`, `payment_processing/idempotency.py`, `paylink/money.py`, `paylink/events.py` |
| Outbound adapters | `biller_integration/adapters.py` and `mocks/`, `accounts_wallet/provider.py` (the mock funding provider), `notifications/senders.py`, `outbox.py`, the SQLAlchemy models and the migrations |
| Composition root | `paylink/main.py` (routers and the static console), `paylink/deps.py` (one runtime, rebuilt when the configuration changes), `paylink/runtime.py` (adapters, senders and the biller call guard built from `config/`) |

Rules the code keeps:

- Money is `Decimal` in Python and `NUMERIC(12, 2)` in PostgreSQL, rounded
  half-up by `paylink/money.py`. No float touches an amount.
- No balance is stored. `WalletService.balance()` sums ledger rows; see
  [money-and-ledger.md](money-and-ledger.md).
- A payment state changes only through `next_state()` in
  `payment_processing/states.py`. Nothing else assigns `payments.state`.
- Every business number (fee, limit, timeout, retry count, threshold, template,
  biller endpoint) comes from `config/*.yaml`, never from code.
- Services take a SQLAlchemy `Session`. There is no repository class per port:
  the module boundary and the service class are the abstraction, and the session
  is what makes a multi-table change atomic.

## Module map

| Module | Folder | Tables it owns | Public contract | HTTP routes |
|---|---|---|---|---|
| Accounts and Wallet | `modules/accounts_wallet/` | `customers`, `agents`, `wallets`, `ledger_entries`, `refund_requests`, `funding_sources`, `funding_transactions` | `WalletService` (open, balance, top_up, hold, release, capture, refund, credit_commission), `FundingService` (sources, top_up, reconcile), `MockFundingProvider` | `POST /customers`, `POST /auth/login`, `GET /auth/me`, `GET /customers/{id}`, `POST /customers/{id}/verification`, `POST /admin/customers/{id}/block`, `POST /admin/agents`, `GET /admin/agents/{id}`, `POST /wallets`, `GET /wallets/{id}`, `POST /wallets/{id}/top-ups`, `GET /wallets/{id}/ledger`, `GET /wallets/{id}/funding-sources`, `POST /funding-sources`, `GET`/`DELETE /funding-sources/{id}`, `GET /funding-sources/{id}/ledger` |
| Fees and Commissions | `modules/fees_commissions/` | `fee_rules` (declared, not read by the engine) | `FeeEngine` (`quote`, `commission`), `FeeRule` strategies | none (called by Payment Processing and the inquiry route) |
| Biller Catalog | `modules/biller_catalog/` | `billers`, `biller_services`, `required_inputs`, `fee_rules` | `BillerCatalog` (list, get, create, update, services), `configuration.py` (keeps `config/billers.yaml` in step), `BillerCsvImporter` and `export_csv` | `GET /billers`, `GET /billers/{adapter_key}`, `POST`/`PATCH /admin/billers…`, `POST /admin/billers/{key}/services`, `PATCH /admin/services/{id}`, plus the console's import, export and delete routes |
| Biller Integration | `modules/biller_integration/` | none | `BillerAdapter` protocol, `BillerAdapterFactory`, `ADAPTER_BUILDERS` registry, `BillerCallGuard`, `callbacks.py` | `POST /billers/{biller_key}/callbacks` (signature instead of a token) |
| Payment Processing | `modules/payment_processing/` | `payments`, `payment_attempts`, `idempotency_records` | `PaymentService`, `OutcomeApplier`, `RequeryService`, `FraudChain`, `IdempotencyStore` | `POST /inquiries`, `POST /payments`, `GET /payments/{reference}`, `GET /payments/{reference}/history`, `POST /payments/{reference}/refund-requests`, `POST /admin/refund-requests/{id}/review`, `GET /admin/reports/daily` |
| Notifications | `modules/notifications/` | `notifications` | `NotificationService`, `NotificationSender`, `LoggingSender` | none; consumed by `worker-notifications` |
| Reconciliation | `modules/reconciliation/` | `settlement_runs`, `reconciliation_items`, `reconciliation_watches` | `ReconciliationService`, `parse_settlement_file` | `POST /admin/reconciliation/runs`, `GET /admin/reconciliation/runs/{id}`; consumed by `worker-reconciliation` |
| Shared and composition | `paylink/*.py` | `audit_records`, `event_outbox`, `event_deliveries` | `paylink.config` (loader and writer), `paylink.config_api` (fee, limit, runtime routes), `paylink.auth`, `paylink.audit`, `paylink.events`, `paylink.outbox`, `paylink.worker`, `paylink.money`, `paylink.database`, `paylink.runtime`, `paylink.deps`, `paylink.cli`, `paylink.demo`, `paylink.admin_console` | `/health`, `/ready`, `/admin/config…`, the console routes under `/admin/…`, and the static console at `/` |

## How modules talk

**Synchronous calls through a public service.** Payment Processing calls
`WalletService` (hold, capture, release), `FeeEngine` (fee and commission),
`BillerAdapterFactory` (the adapter) and `BillerCallGuard` (retry and breaker).
Reconciliation calls `OutcomeApplier` and `WalletService` when a settlement file
resolves an `Unknown` payment. The admin console reads other modules' tables
read-only to compose its screens, and calls `FundingService.reconcile()` for the
funding summary.

**Domain events through the transactional outbox.** Payment Processing and
Reconciliation publish `PaymentCompleted`, `PaymentFailed` or `PaymentUnknown`
through `paylink.outbox.OutboxPublisher`, which writes one `event_outbox` row
**in the same transaction** as the payment state and the ledger change. If the
process dies after the commit, the event is still there.

`paylink/worker.py` runs the consumers, one container each:

| Consumer | Handler | What it does |
|---|---|---|
| `notifications` | `NotificationService.handle` | Renders the template from `config/notifications.yaml`, sends on each configured channel, retries `max_retries` times, then marks the row `undelivered`. A repeat with the same payment and body is skipped. |
| `reconciliation` | `reconciliation_handler` | On `PaymentUnknown` only: creates one `reconciliation_watches` row in state `waiting` and writes an audit row. |
| `requery` | `RequeryService.run_due` | Not an outbox consumer: it polls `payments` in state `unknown`, asks the biller at the configured offsets, and publishes whatever comes back. It reloads the configuration every tick. |

Delivery rules: one `event_deliveries` row per consumer per event, written in the
same transaction as the handler's work; on PostgreSQL the pending rows are
claimed with `FOR UPDATE SKIP LOCKED`; a handler that raises rolls back and the
event stays pending for the next poll. Delivery is therefore **at-least-once**,
and a consumer must be safe to run twice (both are: notifications de-duplicate on
payment + body, watches are unique per payment). Poll interval and batch size are
in `config/events.yaml` (1 s, 20 events).

**The in-process bus** (`paylink.events.EventBus`) still exists and is used by
unit tests and by `NotificationService.register()`. `publish()` logs a failing
subscriber and returns the failures instead of raising, so a dead SMS provider
can never fail a payment. The API and the workers use the outbox, not this bus.
Decision: [adr/0005-module-communication.md](adr/0005-module-communication.md).

## The boundaries between modules

What each module may rely on:

- **Accounts and Wallet** is the only writer of `wallets` and `ledger_entries`.
  Nobody else moves money. It knows nothing about billers.
- **Fees and Commissions** answers "what is the fee for this biller and amount"
  and "what is the agent's share". It writes nothing and reads no payment.
- **Biller Catalog** owns the companies and their services. It may write
  `config/billers.yaml` (through `configuration.py`) because a company that is
  not in that file cannot be routed.
- **Biller Integration** owns the protocols. It holds no table and never touches
  a payment; it maps HTTP/SOAP into `PaymentResult`. Adding a biller means one
  adapter class, one registry line and one config entry, and nothing else.
- **Payment Processing** orchestrates: it reads the customer and the catalog,
  calls the fee engine, the wallet and the adapter, and owns the state machine.
  It never writes a biller's protocol details.
- **Notifications** and **Reconciliation** react to events. Neither can change a
  payment's money: notifications only write `notifications`, reconciliation
  writes its own tables and only resolves `Unknown` payments through
  `OutcomeApplier`.

Known boundary violations, kept visible on purpose:

1. After a velocity rejection, `PaymentService` sets `customers.blocked_until`,
   which is an Accounts and Wallet column. Recorded in
   [adr/0006-data-ownership.md](adr/0006-data-ownership.md).
2. `paylink/admin_console.py` reads across every module for the dashboard. It is
   read-only except for two guarded deletes (a biller with no payments, a
   notification row), the customer create/verify/block/wallet actions, template
   edits and the CSV import, and each of those goes through the owning module's
   service or writes only the owning YAML file.

## Request path

```text
uvicorn -> paylink.main.app
           ├── /health, /ready                     (no auth; /ready runs SELECT 1)
           ├── module routers                      (auth per route, see
           │                                        authentication-idempotency-resilience.md)
           ├── /admin/... console and config routes (X-Admin-Token)
           └── /                                   StaticFiles(frontend/)  <- mounted last,
                                                   so every API route wins
```

`paylink/deps.get_runtime()` builds the runtime once and rebuilds it when the
loaded configuration object changes. `paylink/config.get_config()` caches by a
fingerprint of the YAML files (name, mtime, size), so an admin edit through
`PATCH /admin/config/...` is visible on the next request without a restart. The
runtime holds the httpx client, one adapter per configured biller, the
notification senders and the `BillerCallGuard`.

## Payment flow, as built

1. `POST /inquiries` reads the active biller from the catalog, calls
   `adapter.inquire()` through the guard (read-only, so it is retried) and adds
   the `FeeEngine` quote. The answer is `amount`, `service_fee`, `total` and
   `biller_reference`. This route needs no credential.
2. `POST /payments` with `Idempotency-Key` runs the sequence in
   [payment-lifecycle.md](payment-lifecycle.md): idempotency, validation, fraud
   chain, fee, the `initiated` row, the hold, `funds_held`, `sent_to_biller`, the
   biller call, then the outcome applied to the state, the ledger, the audit
   trail and the outbox.
3. A biller that does not answer leaves the payment `unknown` with the money
   held. `worker-requery` asks again at 1, 5 and 15 minutes; a late callback
   arrives on `POST /billers/{key}/callbacks`.
4. `POST /admin/reconciliation/runs` compares a settlement file with the payment
   rows and flags differences for support.
5. `worker-notifications` turns the events into `notifications` rows;
   `worker-reconciliation` opens a watch for each `unknown` payment.
6. `GET /admin/reports/daily` aggregates a UTC day: counts by state, fees earned
   on completed payments, commissions paid from the ledger, failures per biller.

## Data ownership

- PostgreSQL is the only store. Migrations are in `migrations/`, current head
  `0007_funding_sources`.
- Each table has one owning module (the table above). Foreign keys exist between
  modules; cross-module access is read-only.
- Ledger rows are the source of truth for money; a wallet row holds only the
  owner and the currency.
- Reconciliation records what it finds. It never rewrites the history of a
  `failed` payment that the biller file calls paid.
- The ER diagram source is [design/database-er.mmd](design/database-er.mmd); the
  per-table reference is [data-model.md](data-model.md).

## Runtime topology

```text
docker compose up --build -d
  db (postgres:16, healthcheck pg_isready)
  mock-electroco, mock-aquaco, mock-topupnet      (healthcheck /health)
  api        -> alembic upgrade head, then uvicorn --workers 4 on :8000
  worker-notifications, worker-reconciliation     (after api healthy, config read-only)
  worker-requery                                  (after api and the mocks are healthy)

GET /health -> the process is alive, no database call
GET /ready  -> SELECT 1; 503 when PostgreSQL is unreachable
GET /docs   -> OpenAPI
GET /       -> the operations console
```

The API mounts `./config` read-write so an admin edit survives a restart; the
workers mount it read-only. Every component has its own Dockerfile so CI builds
only what it needs: `Dockerfile`, `Dockerfile.worker`,
`Dockerfile.mock-electroco`, `Dockerfile.mock-aquaco`,
`Dockerfile.mock-topupnet`.

## Why this shape

The brief needs six business areas that can be developed and reviewed
separately, one database, and a demo that runs on one machine. A modular
monolith keeps the boundaries visible (one folder, one owner per table, one
service contract) without the operational cost of six services. The two places
where the project does pay for distribution are the outbox workers, which keep a
notification failure away from the payment, and the re-query worker, which has
to poll on a clock.

The costs, stated plainly: one process holds the API, so a crash stops every
route; the circuit breaker state is per process, so four Uvicorn workers keep
four independent breaker states; and the outbox adds up to one poll interval of
latency (1 s by default).
