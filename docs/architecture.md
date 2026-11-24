# PayLink Phase 1 Architecture

## Architecture style

PayLink is organized as a modular monolith. One FastAPI process owns the HTTP
application, while PostgreSQL is the planned relational persistence service.
Alembic owns schema migration. The current Phase 1 runtime implements only
health and database-readiness routes; the business modules below are package
boundaries, not implemented services.

## Current runtime dependency direction

```text
FastAPI application (paylink.main)
    └── database readiness function (paylink.database)
            └── SQLAlchemy engine
                    └── PostgreSQL configured by DATABASE_URL

Alembic migration environment
    └── shared SQLAlchemy Base metadata
```

The six business packages currently have no imports between them and no public
interfaces. No empty interfaces have been added: interfaces should be created
with the first concrete use case in the relevant Phase 2 implementation.

## Module responsibilities and current status

| Module | Intended responsibility | Current files and dependencies | Status |
|---|---|---|---|
| `accounts_wallet` | Customer/agent accounts, wallets, ledger, holds, top-ups, refunds | Package `__init__.py`; no dependencies | Boundary only |
| `biller_catalog` | Biller/service catalogue and required input definitions | Package `__init__.py`; no dependencies | Boundary only |
| `payment_processing` | Payment lifecycle, idempotency, orchestration | Package `__init__.py`; no dependencies | Boundary only |
| `biller_integration` | Biller adapters and protocol translation | Package `__init__.py`; no dependencies | Boundary only |
| `fees_commissions` | Fee rules, promotions, agent commissions | Package `__init__.py`; no dependencies | Boundary only |
| `notifications` | Outcome messages and delivery retry | Package `__init__.py`; no dependencies | Boundary only |

## Phase 1 interfaces

- HTTP interface: `paylink.main:app`, exposing `GET /health` and `GET /ready`.
- Database readiness interface: `paylink.database.check_database()`.
- ORM foundation: `paylink.database.Base`, consumed by Alembic. No business
  model metadata is currently registered.

## Phase 2 boundary guidance

Keep protocol-specific request/response mapping in `biller_integration`.
Payment orchestration should depend on a common adapter contract rather than
provider-specific code. Wallet balance changes must be represented by ledger
entries, and fees, lifecycle, notifications, and reconciliation should remain
in their named module boundaries. These are design constraints, not behavior
implemented in the Phase 1 repository.
