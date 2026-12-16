# PayLink

PayLink is a bill-payment and digital-wallet backend for Egyptian utility bills
(electricity, water, mobile top-up and internet). It holds money in a ledger,
calls heterogeneous billers through adapters, protects money with a hold before
the biller call, and reconciles the result against a nightly settlement file.

Stack: Python 3.12+, FastAPI, SQLAlchemy 2, Alembic, PostgreSQL 16, pytest +
pytest-cov, Docker Compose, GitHub Actions.

## Quick start (two commands)

Install Docker Desktop and Git first. Then, in the repository root:

```bash
cp .env.example .env
docker compose up --build -d
```

Change the local passwords in `.env` before you share a machine. Compose starts
PostgreSQL, the API, three mock billers (ElectroCo, AquaCo, TopUpNet) and two
event workers (`worker-notifications`, `worker-reconciliation`). The API
container applies the Alembic migrations before it starts, then runs four
Uvicorn workers. The workers read the `event_outbox` table after the API is
healthy.

- API health: <http://localhost:8000/health> -> `{"status":"ok"}`
- API and database readiness: <http://localhost:8000/ready> -> `{"status":"ready","database":"ok"}`
- Interactive API documentation: <http://localhost:8000/docs>

Stop the system with `docker compose down`. Do not add `--volumes` unless you
want to delete the local database.

Run without Docker: create a PostgreSQL database, set `DATABASE_URL`, then
`pip install -r requirements-dev.txt`, `alembic upgrade head`,
`uvicorn paylink.main:app --app-dir src --reload`. Start the event workers in two
more terminals: `PYTHONPATH=src python -m paylink.worker notifications` and
`PYTHONPATH=src python -m paylink.worker reconciliation`.

## Configuration

Every number lives in `/config` as YAML. Nothing is written in code.

| File | Contents |
|---|---|
| `config/fees.yaml` | fee rules (fixed, percentage + minimum, tiered), the promotion (one biller, inclusive UTC window), agent commission rate |
| `config/limits.yaml` | single payment range, daily limits per verification level |
| `config/fraud.yaml` | velocity limit, window and block minutes |
| `config/timeouts.yaml` | live biller timeout, re-query offsets (1, 5, 15 minutes) |
| `config/notifications.yaml` | channels, retry count, message templates |
| `config/billers.yaml` | one entry per biller: adapter kind, base URL env name, ElectroCo version |
| `config/reconciliation.yaml` | paid and failed status words in settlement files |
| `config/events.yaml` | event worker poll interval and batch size |

`paylink/config.py` loads the folder and fails at startup if a value is missing.

## Modules

One folder per module; modules talk through interfaces and events only.

| Module | Folder | Pattern |
|---|---|---|
| P1 Accounts & Wallet + Fees | `src/paylink/modules/accounts_wallet`, `fees_commissions` | Strategy |
| P2 Biller Catalog + Integration | `src/paylink/modules/biller_catalog`, `biller_integration` | Adapter + Factory |
| P3 Payment Processing + Fraud | `src/paylink/modules/payment_processing` | State + Chain of Responsibility |
| P4 Notifications + Reconciliation | `src/paylink/modules/notifications`, `reconciliation` | Observer + event bus |
| Shared | `src/paylink/config.py`, `events.py`, `outbox.py`, `worker.py`, `audit.py`, `runtime.py`, `auth.py` | — |

Hard case tests: `tests/test_payment_flow.py` (1, 2, 3, 6), `tests/test_wallet.py`
(4), `tests/test_notifications.py` (5), `tests/test_reconciliation.py` (7),
`tests/test_hard_case_8.py` (8).

## Main API routes

| Method and path | Purpose |
|---|---|
| `POST /customers`, `POST /customers/{id}/verification` | register, upgrade to verified |
| `POST /wallets`, `GET /wallets/{id}`, `POST /wallets/{id}/top-ups`, `GET /wallets/{id}/ledger` | wallet and ledger |
| `GET /billers`, `GET /billers/{key}`, `/admin/billers...` | biller catalog |
| `POST /inquiries` | bill amount, fee and total before paying |
| `POST /payments` (header `Idempotency-Key`) | start a payment |
| `GET /payments/{reference}`, `GET /payments/{reference}/history` | payment state and full history |
| `POST /billers/{key}/callbacks` | asynchronous biller callback |
| `POST /payments/{reference}/refund-requests`, `POST /admin/refund-requests/{id}/review` | completed-payment refund |
| `POST /admin/reconciliation/runs`, `GET /admin/reconciliation/runs/{id}` | nightly settlement comparison |

Admin routes need the `X-Admin-Token` header (value from `PAYLINK_ADMIN_TOKEN`).

## Tests

```bash
python -m pytest tests --ignore=tests/integration --cov=paylink --cov-fail-under=70
python -m pytest tests -k hard_case_ --ignore=tests/integration -v
ruff check . && ruff format --check .
```

Unit tests use SQLite and need no server. The PostgreSQL integration tests in
`tests/integration` run in CI against a PostgreSQL 16 service.

## Design records

- `docs/adr/0001-postgres-alembic.md` — PostgreSQL + Alembic
- `docs/adr/0002-idempotency-409.md` — same key with different data returns 409
- `docs/adr/0003-hold-before-biller-call.md` — hold before the biller call
- `docs/adr/0004-architecture-style.md` — hexagonal modular monolith
- `docs/adr/0005-module-communication.md` — service layer + outbox event bus with worker consumers
- `docs/adr/0006-data-ownership.md` — one database, one owner per table
- `docs/patterns.md` — five patterns: problem, code before, AI prompt and critique, final code, folder, map
- `docs/non-functional-requirements.md` — measured NFR results
- `docs/deployment-comparison.md` — deployment options, health check, rollback
- `docs/electroco-v2.md` — ElectroCo v2 changed files
- `docs/architecture.md` — Phase 2 architecture; `docs/requirements.md`, `docs/design/` — Phase 1 pack

## Migrations

Add a model change and generate a migration:

```bash
alembic revision --autogenerate -m "describe the schema change"
alembic upgrade head
```

Do not edit a migration that has already been applied.
