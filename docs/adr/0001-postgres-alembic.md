# ADR 0001 — PostgreSQL with Alembic migrations

- Status: accepted
- Date: 2026-12-15

## Context

PayLink moves money. Balances, holds, payments, notifications and audit rows
must survive a restart and must stay correct when two requests run at the same
time. The schema also changes while four people work on it in parallel.

## Options considered

| Option | Pros | Cons |
|---|---|---|
| **A. PostgreSQL 16 + SQLAlchemy 2 + Alembic (chosen)** | Real transactions and row locks (`SELECT ... FOR UPDATE`); one migration chain for every environment; team already knows SQL | Needs a database container and a migration step; local setup is a little heavier than a file database |
| B. SQLite file for the running system | No server; one file; very fast to start | Writers are serial; no real row locks; weak fit for concurrent money movements and PostgreSQL-only SQL |
| C. Document database (for example MongoDB) | Flexible schema; easy to add fields | Multi-document money transactions are harder to reason about; team knows SQL; ledger queries need manual joins |

## Decision

Use PostgreSQL 16 as the only database, with SQLAlchemy 2 models and Alembic
migrations. Every schema change is a reviewed migration file in `migrations/`.
Money uses `NUMERIC(12, 2)`. Tests run on in-memory or temporary SQLite for
speed; the PostgreSQL integration job in CI runs the migrations and the
PostgreSQL tests.

## Consequences

- Real row locks (`SELECT ... FOR UPDATE`) protect a wallet from two parallel
  holds (hard case 4).
- Every environment is built from the same migration chain: `alembic upgrade head`.
- Tests that depend on PostgreSQL behaviour must run in the integration job.
- A schema change needs a migration and a model change in the same commit.
- The SQLite unit tests still use `BEGIN IMMEDIATE` so the parallel-hold test
  is honest; the two databases are kept in step by one model module.
