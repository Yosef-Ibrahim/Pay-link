# PayLink Phase 1 Architecture

## Selected style

PayLink is designed as a **hexagonal modular monolith** for Phase 1 and the
initial Phase 2 implementation. It is one deployable FastAPI application with
one PostgreSQL database. The hexagonal dependency rule keeps the business
domain independent of HTTP, SQLAlchemy, PostgreSQL, and individual provider
protocols.

The six business modules are bounded areas within the monolith. Each module
owns its domain behavior and data; other modules interact through application
use cases or declared ports, not by reaching into another module's internals.
The directories currently establish boundaries only. The health/readiness
application is the only implemented runtime behavior in this Phase 1 skeleton.

## Layers and dependency rule

```text
Outside world
  HTTP clients / billers / notification providers / PostgreSQL
                          |
                          v
Inbound adapters       FastAPI routers and callback endpoints
                          |
                          v
Application layer      Use cases, orchestration, transaction boundaries
                          |
                          v
Domain layer            Entities, value objects, state rules, domain services
                          |
                          v
Application-owned ports (interfaces)
                          ^
                          |
Outbound adapters      SQLAlchemy repositories, biller adapters,
                        notification providers, event publisher
                          |
                          v
Infrastructure          PostgreSQL / external systems
```

Dependencies point inward:

1. Inbound adapters translate HTTP requests and callbacks into application
   commands/queries and translate results into HTTP responses.
2. Application use cases coordinate domain operations and define transaction
   boundaries. They depend on domain code and ports.
3. Domain code contains business rules and must not import FastAPI, SQLAlchemy,
   database drivers, or provider-specific libraries.
4. Ports are declared at the application/domain boundary. Infrastructure
   adapters implement them.
5. The composition root wires implementations to ports. In this repository,
   `paylink.main` is the FastAPI entry point; database readiness is wired
   directly for the small Phase 1 health check.

No module should call another module's repository or mutate its tables
directly. A cross-module action goes through that module's public use-case
contract or an application event. Phase 1 uses no message broker; an in-process
event mechanism can be introduced with a concrete Phase 2 use case, then
evolved as required by the later architecture work.

## Module ownership and contracts

| Module | Owns | Public contract | Current implementation status |
|---|---|---|---|
| Accounts and Wallet | Customer/agent account data, wallets, holds, ledger entries, top-ups, and wallet refunds | Account/wallet use cases and a wallet/ledger port; other modules cannot write wallet rows directly | Package boundary only |
| Biller Catalog | Biller, service, and required-input definitions and active status | Catalog query and admin-management use cases | Initial SQLAlchemy persistence, public catalog reads, and token-protected admin CRUD |
| Payment Processing | Payment lifecycle, idempotency records, payment attempts, and orchestration | Payment commands/queries and payment outcome events | Package boundary only |
| Biller Integration | Provider-specific request/response mapping and callback protocol handling | Common inquiry/pay/query adapter port implemented by one adapter per biller | Common adapter contract, Factory, initial ElectroCo/AquaCo/TopUpNet HTTP adapters, three Compose mock services, and ElectroCo v2 signing/conversion; callback delivery remains in progress |
| Fees and Commissions | Fee rules, promotions, and commission calculations | Fee quote and commission calculation use cases | Package boundary only |
| Notifications | Message requests, delivery state, retry count, and templates | Notification request port and delivery status/event contract | Package boundary only |
| Reconciliation | Settlement-file ingestion, comparison, and discrepancy reports | Reconciliation command/query use cases; settlement result events | Additional planned module; package not yet present |

This table defines intended responsibility, not implemented services or
confirmed database tables. The exact agent-wallet funding policy and other
open business decisions must be approved by the team/instructor before they
become domain behavior.

## Data ownership

- PostgreSQL is the shared relational database for the modular monolith.
- A module owns its tables and is the only module allowed to write them.
- Other modules read data through that owner's public application contract;
  shared business tables and cross-module ORM relationships are avoided.
- Ledger entries are the source of truth for wallet money movements; balances
  must not be overwritten as standalone mutable values.
- Reconciliation owns settlement runs and discrepancy records; it reports
  findings for support review and does not silently rewrite payment or ledger
  history.
- Alembic migrations are versioned in `migrations/`. Revision `0001_phase1`
  preserves the empty Phase 1 baseline; `0002_phase2_schema` creates the shared
  16-table Phase 2 schema. The wallet owner uses a `owner_type`/`owner_id`
  pair because customers and agents share the wallet table; that polymorphic
  link cannot be enforced by a direct foreign key.
- The schema is a shared persistence foundation. Each module remains the sole
  owner of writes to its tables, and cross-module behavior goes through public
  application contracts or events.

## Current runtime

```text
GET /health
  -> FastAPI route in src/paylink/main.py
  -> returns process health without requiring PostgreSQL

GET /ready
  -> FastAPI route
  -> paylink.database.check_database()
  -> SQLAlchemy engine configured by DATABASE_URL
  -> SELECT 1 against PostgreSQL

GET /billers and GET /billers/{adapter_key}
  -> public catalog reads; inactive billers and services are omitted

/admin/billers and /admin/services
  -> catalog writes protected by the configured PAYLINK_ADMIN_TOKEN

Container startup
  -> PostgreSQL health check
  -> Alembic upgrade head
  -> Uvicorn / FastAPI
```

`src/paylink/main.py`, `src/paylink/database.py`, the Alembic environment,
catalog module, initial biller adapters, mock-biller containers, tests, and
Docker Compose form the current Phase 2 foundation. Payment orchestration,
callback delivery, wallet behavior, and notification handling remain
unimplemented.

## Quality and verification approach

- **Unit tests:** test domain rules and application use cases without network
  or database dependencies.
- **Adapter tests:** test FastAPI, SQLAlchemy/PostgreSQL, biller, and
  notification adapters against their real boundaries or controlled fakes.
- **Integration tests:** test application/database workflows and each mock
  biller contract.
- **Architecture checks/review:** prohibit inward domain imports from
  infrastructure and prohibit cross-module table writes.
- **CI:** run lint, formatting, unit tests, PostgreSQL integration tests,
  coverage reporting, and container build. Hosted execution must be verified
  separately from local checks.

## Architecture diagram

See the editable Mermaid source at
[`docs/design/architecture.mmd`](design/architecture.mmd).

## Later evolution

The modular monolith is the starting architecture, not a commitment to split
all modules into services. Phase 2 must add the required architecture decision
records and quality analysis, and evaluate event-driven/service-based evolution
for Notifications and Reconciliation against the monolith alternative. Keep
those decisions in `/docs/adr/` when they are made.
