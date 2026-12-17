# ADR 0006 — One database with one owning module per table

- Status: accepted
- Date: 2026-12-16

## Context

PayLink had 19 tables in PostgreSQL when this decision was taken: customers,
agents, wallets, ledger entries, refund requests, billers, biller services,
required inputs, payments, payment attempts, idempotency records, fee rules,
notifications, settlement runs, reconciliation items and audit records. The
schema is now 21 tables: `0007_funding_sources` added `funding_sources` and
`funding_transactions` and gave `ledger_entries` a funding-source side, which
does not change the rule below. Four people work in parallel.
Money must stay correct across modules, and a module must not silently change
another module's data.

## Options considered

| Option | Pros | Cons |
|---|---|---|
| **A. One database, one schema, one owning module per table (chosen)** | One transaction can cover hold, payment state and idempotency; foreign keys and ledger joins work; one migration chain; simple backup and local Compose; ownership stays a team rule plus services | A developer can still write another module's table by mistake; needs review and tests; one database is a single scaling and failure unit |
| B. One database or schema per module | Hard database-level boundary; each module can change its schema | A payment spans wallet, fees and payment modules, so it becomes a distributed transaction or a saga with compensation; local setup and migrations multiply; too heavy for the team and the timeline |
| C. Shared database with any module writing any table | Fastest code; no contract to design | Hidden coupling; a payment bug can write ledger rows directly and break the balance rule; adding a biller or changing ElectroCo would touch many modules; auditability is harder |

## Decision

Use option A.

- PostgreSQL 16 is the only database. Alembic owns the schema with migrations
  `0001_phase1_baseline`, `0002_phase2_schema`, `0003_payment_flow` and
  `0004_event_bus` (outbox, delivery markers, reconciliation watches).
- Table ownership:
  - Accounts and Wallet: `customers`, `agents`, `wallets`, `ledger_entries`,
    `refund_requests`.
  - Biller Catalog: `billers`, `biller_services`, `required_inputs`.
  - Payment Processing: `payments`, `payment_attempts`,
    `idempotency_records`.
  - Fees and Commissions: `fee_rules` (read at startup; fee values come from
    `/config/fees.yaml`).
  - Notifications: `notifications`.
  - Reconciliation: `settlement_runs`, `reconciliation_items`.
  - Shared: `audit_records` through `paylink/audit.py`.
- A module writes only its own tables. Other modules use its public service
  (`WalletService`, `FeeEngine`, `BillerAdapterFactory`) or read rows without
  writing them. Foreign keys between tables are allowed; cross-module ORM
  relationships and direct table writes are not.
- Wallet balances are never stored. `WalletService` computes `total`, `held`
  and `available` from ledger entries, and every ledger entry writes an audit
  record with actor, reason and time.
- Reconciliation flags a `Failed` payment that the settlement file marks as
  paid. It must not rewrite payment or ledger history for that case.

## Consequences

- A parallel hold is safe: `SELECT ... FOR UPDATE` on the wallet row plus the
  ledger sum protects the balance (hard case 4).
- A payment and its hold, state and idempotency record commit together.
- Each module's tests can create only its own rows and use services for the
  rest.
- **Known gaps in the current code:**
  - After a velocity rejection, `PaymentService._reject()` writes
    `customers.blocked_until` on the Accounts and Wallet table. This should
    become a Wallet/Accounts use case such as `block_for_minutes()`.
  - Reconciliation calls `OutcomeApplier` from Payment Processing to resolve
    an `Unknown` payment. This is an application-layer contract shared inside
    the monolith; if Reconciliation becomes a separate service, that call
    must go through an API or an event.
  - Cross-module reads are plain read-only queries, not a repository port.
    The ownership rule is enforced by review and module tests, not by the
    database.
