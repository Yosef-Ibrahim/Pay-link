# ADR 0004 — Hexagonal modular monolith as the architecture style

- Status: accepted
- Date: 2026-12-16

## Context

PayLink has at least six business areas (accounts and wallet, biller catalog,
payment processing, biller integration, fees and commissions, notifications,
plus reconciliation). One team of four students builds it in three weeks. The
brief requires a layered or hexagonal modular monolith in Phase 1 and Phase
2, then an evolution of at least Notifications and Reconciliation to an
event-driven or service-based style in Docker Compose. Money correctness and
a clear explanation in the individual discussion matter more than independent
deployability.

## Options considered

| Option | Pros | Cons |
|---|---|---|
| **A. Hexagonal modular monolith (chosen)** | One deployable app and one database; money operations stay in one ACID transaction; module folders give clear boundaries; simple local start and debugging; Notifications and Reconciliation can be extracted later through the event contracts | Modules can still become coupled if the team skips the contract rule; one process means one failure domain and one scaling unit; the "evolution" step still needs a broker or a separate consumer to be complete |
| B. Microservices per module from the start | Independent deploy and scale; a crash in Notifications does not stop payments | Network calls between wallet, fees and payments make a single payment a distributed transaction; far more Compose, CI and debugging work than the team time allows; split databases make hard case 4 (one hold wins) and the ledger harder |
| C. Classic layered monolith with no module boundaries | Fastest first code; no contract design | Payment, fee, wallet and biller code mix in shared services and tables; adding a biller or changing ElectroCo would touch many modules; violates the brief's modifiability target |

## Decision

Use a hexagonal modular monolith: one FastAPI application, one PostgreSQL
database, and one package per business module under `src/paylink/modules/`.
Inbound adapters (routers) call module services; business rules (state
machine, fraud chain, fee rules, money rules) hold no HTTP code; outbound
adapters (biller adapters, mock servers, notification senders) sit behind
interfaces or contracts owned by the application. The composition root is
`paylink/main.py` plus `paylink/runtime.py`.

The intended evolution keeps the monolith as the core and extracts
Notifications and Reconciliation first. The event types and the notification
subscriber are already separate from payment code, so a broker consumer can
replace the in-process subscriber without changing Payment Processing.

## Consequences

- A payment, its ledger entries, the payment state and the idempotency record
  commit in one database transaction.
- A new biller touches only `biller_integration/` and `/config` (hard case 8).
- One Compose project starts the whole system: API, PostgreSQL, three mock
  billers and two event workers (`worker-notifications`,
  `worker-reconciliation`).
- The event bus is a PostgreSQL transactional outbox with worker consumers
  (see ADR 0005). The monolith keeps the core money flow in one transaction,
  while Notifications and Reconciliation run as separate event-driven
  processes in Compose.
- The modular monolith has one failure domain: an API process restart stops
  admin requests, callbacks and notifications until the container is back.
