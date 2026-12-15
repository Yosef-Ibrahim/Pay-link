# PayLink build progress

Single source of truth for the Phase 2 build. Status values: `todo`, `doing`, `done`, `blocked`.

Stack: Python 3.12+ (local venv runs 3.14), FastAPI, SQLAlchemy 2, Alembic, PostgreSQL, pytest + pytest-cov, Docker Compose, GitHub Actions.
Start: fresh build on top of the Phase 1 foundation (catalog + adapters + mocks already merged).

Module map (prompt name -> repository folder, existing convention):

| Prompt module | Folder |
|---|---|
| P1 Accounts & Wallet + Fees | `src/paylink/modules/accounts_wallet`, `src/paylink/modules/fees_commissions` |
| P2 Biller Catalog + Integration | `src/paylink/modules/biller_catalog`, `src/paylink/modules/biller_integration` |
| P3 Payment Processing + Fraud | `src/paylink/modules/payment_processing` |
| P4 Notifications + Reconciliation | `src/paylink/modules/notifications`, `src/paylink/modules/reconciliation` |
| shared | `src/paylink/database.py`, `src/paylink/config.py`, `src/paylink/events.py`, `src/paylink/audit.py` |

## Foundation

| # | Task | Status |
|---|---|---|
| F1 | `/config` folder with every number (fees, limits, timeouts, retries, thresholds, commissions, biller descriptions) | todo |
| F2 | Config loader `paylink/config.py` (no number in code) | todo |
| F3 | Shared event bus `paylink/events.py` (Observer) | todo |
| F4 | ORM models for the 16 tables + migration `0003` (blocked_until, biller_key, biller_reference, notification body) | todo |
| F5 | Test fixtures: in-memory session, config, catalog seed | todo |

## P1 Accounts & Wallet + Fees

| # | Task | Status |
|---|---|---|
| P1-1 | Fee engine with Strategy: fixed, percentage+minimum, tiered (TDD feature 1) | todo |
| P1-2 | Promotion (one biller, inclusive UTC window) and 40% agent commission | todo |
| P1-3 | Ledger-only wallet: top-up, hold, capture, release, refund, commission | todo |
| P1-4 | Hard case 4: parallel holds, one succeeds, balance never negative | todo |
| P1-5 | Verification levels and daily limits from config | todo |
| P1-6 | Audit record for every money movement | todo |
| P1-7 | New fee rule = config value or one new rule class | todo |

## P2 Biller Catalog + Integration

| # | Task | Status |
|---|---|---|
| P2-1 | Catalog CRUD + required inputs (already merged) | done |
| P2-2 | Adapter per biller + Factory built from config | todo |
| P2-3 | 3 mock servers in Compose (already merged) | done |
| P2-4 | Live timeout from config, callback endpoint with duplicate handling | todo |
| P2-5 | Hard case 3: AquaCo refusal -> Failed, hold released, SMS with reason | todo |
| P2-6 | Hard case 8: new biller = one adapter + config only | todo |
| P2-7 | ElectroCo v2 on its own branch, changed files listed in `docs/` | todo |

## P3 Payment Processing + Fraud

| # | Task | Status |
|---|---|---|
| P3-1 | State machine with explicit transition table (TDD feature 2) | todo |
| P3-2 | Test proves no transition outside the table | todo |
| P3-3 | Fraud chain: single limit, daily limit, velocity, blocked account | todo |
| P3-4 | Idempotency: same key = one charge, different data = 409 | todo |
| P3-5 | Hard case 1: duplicate request returns the first result | todo |
| P3-6 | Hard case 2: 12 s biller answer -> Unknown, funds held, customer told | todo |
| P3-7 | Re-query Unknown after 1, 5, 15 minutes | todo |
| P3-8 | Hard case 6: duplicate TopUpNet callback completes once, second ignored and logged | todo |
| P3-9 | Payment API: create, read, history | todo |

## P4 Notifications + Reconciliation + DevOps

| # | Task | Status |
|---|---|---|
| P4-1 | Observer + event bus wiring, templates from config | todo |
| P4-2 | Retry 3 times then `undelivered` (TDD feature 3) | todo |
| P4-3 | Hard case 5: SMS failure never stops the payment | todo |
| P4-4 | Reconciliation run over a settlement file | todo |
| P4-5 | Hard case 7: file says Paid, PayLink says Failed -> flagged | todo |
| P4-6 | CI green with coverage gate above 70% | todo |
| P4-7 | Deploy, health check, rollback documented; cloud comparison (1 page) | todo |
| P4-8 | README starts the system in two commands | todo |

## Docs and close-out

| # | Task | Status |
|---|---|---|
| D1 | 3 ADRs in `docs/adr/` | todo |
| D2 | `docs/patterns.md`: problem, code before, final code, folder | todo |
| D3 | All 8 hard cases green in one pipeline run | todo |
| D4 | `final` tag | todo |

## Log

- Start: read `prompt.md`, `README.md`, `docs/requirements.md`, brief hard cases, existing Phase 2 code (catalog, adapters, mocks, factory).
