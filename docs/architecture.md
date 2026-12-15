# PayLink Phase 1 Architecture

## Selected style

PayLink is designed as a **hexagonal modular monolith** for Phase 1 and the
initial Phase 2 implementation. It is one deployable FastAPI application with
one PostgreSQL database. The hexagonal dependency rule keeps the business
domain independent of HTTP, SQLAlchemy, PostgreSQL, and individual provider
protocols.

The business modules are bounded areas within the monolith. Each module owns
its domain behavior and data; other modules interact through application use
cases or declared ports, not by reaching into another module's internals. The
directories currently establish boundaries only. The health/readiness
application is the only implemented runtime behavior in this Phase 1 skeleton.

## Layers and dependency rule

Dependencies point inward toward the application and domain core. The arrows
below show source-code dependencies:

```text
Inbound adapters  -> Application layer
Application layer -> Domain layer
Application layer -> Application-owned ports (interfaces)
Outbound adapters -> Application-owned ports (they implement them)
```

- Inbound adapters: FastAPI routers and callback endpoints.
- Application layer: use cases, orchestration, and transaction boundaries.
- Domain layer: entities, value objects, state rules, and domain services.
- Outbound adapters: SQLAlchemy repositories, biller adapters, notification
  providers, and the event publisher.

At runtime, outbound adapters call PostgreSQL, billers, and notification
providers; those calls are not dependencies of the domain or application code.

1. Inbound adapters translate HTTP requests and callbacks into application
commands/queries and translate results into HTTP responses.
2. Application use cases coordinate domain operations and define transaction
boundaries. They depend only on the domain layer and application-owned ports.
3. Domain code contains business rules and must not import FastAPI, SQLAlchemy,
database drivers, or provider-specific libraries.
4. Ports are declared at the application/domain boundary; outbound adapters
depend inward on those ports to implement them.
5. The composition root wires implementations to ports. In this repository,
`paylink.main` is the FastAPI entry point; database readiness is wired
directly for the small Phase 1 health check.

No module should call another module's repository or mutate its tables
directly. A cross-module action goes through that module's public use-case
contract or an application event. Phase 1 uses no message broker; an in-process
event mechanism will be introduced in Phase 2 and evolved to a broker-backed
event-driven flow for Notifications and Reconciliation.

## Module ownership and contracts

| Module | Owns | Public contract | Current implementation status |
|---|---|---|---|
| Accounts and Wallet | Customer/agent account data, wallets, holds, ledger entries, top-ups, and wallet refunds | Account/wallet use cases and a wallet/ledger port; other modules cannot write wallet rows directly | Package boundary only |
| Biller Catalog | Biller, service, and required-input definitions and active status | Catalog query and admin-management use cases | Initial SQLAlchemy persistence, public catalog reads, and token-protected admin CRUD |
| Payment Processing | Payment lifecycle, idempotency records, payment attempts, orchestration, and pre-hold fraud checks (daily limits, velocity rules, and blocked-account checks) | Payment commands/queries and payment outcome events | Package boundary only |
| Biller Integration | Provider-specific request/response mapping, biller timeout handling, scheduled re-query retries, and asynchronous callback protocol handling | Common inquiry/pay/query adapter port implemented by one adapter per biller | Common adapter contract, Factory, initial ElectroCo/AquaCo/TopUpNet HTTP adapters, three Compose mock services, and ElectroCo v2 signing/conversion; callback delivery remains in progress |
| Fees and Commissions | Fee rules, promotions, and commission calculations | Fee quote and commission calculation use cases | Package boundary only |
| Notifications | Message requests, delivery state, retry count, and templates | Notification request port and delivery status/event contract | Package boundary only |
| Reconciliation | Settlement-file ingestion, comparison, and discrepancy reports | Reconciliation command/query use cases; settlement result events | Additional planned module; package not yet present |

This table defines module responsibilities and planned Phase 2 interfaces;
detailed domain rules and resolved team decisions (including debiting the
agent's float wallet for agent-assisted payments and crediting the 40%
service-fee commission upon completion) are documented in
[`docs/requirements.md`](requirements.md).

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
- The conceptual logical schema is maintained in
  [`docs/design/database-er.mmd`](design/database-er.mmd); the migration
  implements its shared 16-table Phase 2 persistence foundation.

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

* **Unit tests:** test domain rules and application use cases without network
or database dependencies.
* **Adapter tests:** test FastAPI, SQLAlchemy/PostgreSQL, biller, and
notification adapters against their real boundaries or controlled fakes.
* **Integration tests:** test application/database workflows and each mock
biller contract.
* **Architecture checks/review:** prohibit domain code from importing
infrastructure code, and prohibit cross-module table writes.
* **CI:** run lint, formatting, unit tests, PostgreSQL integration tests,
coverage reporting, and container build across local and GitHub Actions
environments.

## Architecture diagram

See the editable Mermaid source at
[`docs/design/architecture.mmd`](design/architecture.mmd).

## Phase 2 architecture evolution

The modular monolith serves as the baseline implementation in Phase 2, after
which **Notifications** and **Reconciliation** will be evolved to an
event-driven / service-based style using a message broker or event bus running
in Docker Compose. In Phase 2, the team will also document at least three
Architecture Decision Records (ADRs) in `/docs/adr/` (covering architecture
style, inter-module communication, and data ownership), comparing at least two
options with explicit trade-offs alongside a one-page analysis of performance,
availability, and modifiability.
