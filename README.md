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

Change the local passwords, `ADMIN_PASSWORD` and `JWT_SECRET` in `.env` before you
share a machine or deploy. Compose starts
PostgreSQL, the API, three mock billers (ElectroCo, AquaCo, TopUpNet) and three
workers (`worker-notifications`, `worker-reconciliation`, `worker-requery`).
The API container applies the Alembic migrations (including
`0005_seed_catalog`, which seeds ElectroCo, AquaCo, TopUpNet and their services
and required inputs on a fresh database) before it starts, then runs four
Uvicorn workers. The workers read `event_outbox` / poll due `Unknown` payments
after the API is healthy.

- API health: <http://localhost:8000/health> -> `{"status":"ok"}`
- API and database readiness: <http://localhost:8000/ready> -> `{"status":"ready","database":"ok"}`
- Swagger UI: <http://localhost:8000/docs> (ReDoc: <http://localhost:8000/redoc>)
  - Click **Authorize**, enter your account name as username and password, then try protected endpoints.
  - Docs are enabled in dev; set `PAYLINK_DOCS_ENABLED=false` (or `docs.enabled: false` in `config/api.yaml`) in production.
- Small CLI client (health, billers, inquire, pay, payment, daily-report):
  `PYTHONPATH=src python -m paylink.cli --help`

Stop the system with `docker compose down`. Do not add `--volumes` unless you
want to delete the local database.

Run without Docker: create a PostgreSQL database, set `DATABASE_URL`, then
`pip install -r requirements-dev.txt`, `alembic upgrade head`,
`uvicorn paylink.main:app --app-dir src --reload`. Start the three workers in
separate terminals: `PYTHONPATH=src python -m paylink.worker notifications`,
`PYTHONPATH=src python -m paylink.worker reconciliation` and
`PYTHONPATH=src python -m paylink.worker requery`.

## Docker images

Each component has its own Dockerfile so CI and Compose build only what it
needs: `Dockerfile` (API), `Dockerfile.worker` (all three workers),
`Dockerfile.mock-electroco`, `Dockerfile.mock-aquaco` and
`Dockerfile.mock-topupnet`.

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
| `config/auth.yaml` | password rules, accepted mobile pattern, token lifetime, login lockout |
| `config/api.yaml` | API title, version, description, contact, docs URLs and enable flag |

`paylink/config.py` loads the folder and fails at startup if a value is missing.
In Compose the `./config` folder is bind-mounted into the API (read-write) and
workers (read-only), so admin changes persist on the host.
`GET /admin/config` returns the current fees and limits; `PATCH
/admin/config/fees` and `PATCH /admin/config/limits` validate, write the YAML
file atomically and audit the change. A fingerprint check reloads the config
and rebuilds the runtime without restarting the containers (FR-24).

## Required environment variables

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | PostgreSQL connection URL |
| `ADMIN_NAME` | Admin account name seeded at startup |
| `ADMIN_PASSWORD` | Admin password (stored hashed, never plain in the database) |
| `JWT_SECRET` | Signing secret for Bearer JWTs; missing or default values stop startup |
| `TOKEN_EXPIRY_MINUTES` | Optional token lifetime in minutes (defaults to `config/auth.yaml`) |
| `PAYLINK_DOCS_ENABLED` | Optional `true`/`false` switch for Swagger, ReDoc and openapi.json |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | Local Compose PostgreSQL settings |
| `ELECTROCO_V2_SIGNING_SECRET` | ElectroCo v2 signing secret |

The app refuses to start when `ADMIN_NAME`, `ADMIN_PASSWORD` or `JWT_SECRET` is
missing, or when `JWT_SECRET` is a known default. `.env` is in `.gitignore` and
is never committed; `.env.example` lists every required variable.

## Authentication and transaction ownership

Public endpoints are `POST /auth/register`, `POST /auth/login`, `GET /health`,
`GET /ready`, dev docs, and internal biller callbacks (marked `[Internal]` in
OpenAPI because biller servers do not hold user tokens).

Registration takes name, mobile number and password, hashes the password with
Argon2id and a per-password salt, gives the new user the `basic` role, and opens
a wallet automatically through the wallet module. Login takes name and password
and returns a Bearer JWT containing the user id, role and expiry. Unknown name
and wrong password return the same generic `401`; repeated failures lock the
name/IP temporarily and return `429`.

Every other endpoint requires `Authorization: Bearer <token>`. Users can access
only their own customer record, wallet, payments, refunds and history; admin
can access admin endpoints and any user resource. Payments, holds, captures and
refunds are tied to the token user id, not to a user id sent in the body.
Password hashes are never returned by any endpoint.

Admin logs in through `POST /auth/login` with `ADMIN_NAME` and `ADMIN_PASSWORD`.
At startup the admin is seeded or updated from those environment variables.

## Exact limits and counting rules

- Single payment: 5.00 EGP minimum and 10,000.00 EGP maximum, inclusive.
- Basic account daily limit: 5,000.00 EGP.
- Verified account daily limit: 30,000.00 EGP.
- Daily limits use the UTC calendar day.
- Daily totals include submitted, pending, completed, failed, unknown and
  refunded payment amounts. Rejected payments are excluded.
- Refunded payments keep their original amount in the daily total; partial
  refunds do not reduce the original amount.
- Velocity uses a rolling 60-second UTC window. Every payment submission that
  reaches initial payload validation counts; more than five submissions in the
  window triggers the 10-minute account block.

## Mock biller controls

The three mock servers accept environment variables for demos and failure
testing (all defaults keep the happy path):

| Mock | Variable | Effect |
|---|---|---|
| ElectroCo | `ELECTROCO_RESPONSE_DELAY_SECONDS` | delay every request (e.g. `12` to exercise the 10 s timeout) |
| ElectroCo | `ELECTROCO_SIMULATE_FAILURE` | `1`/`true` makes payments fail with `Simulated biller refusal` |
| AquaCo | `AQUACO_RESPONSE_DELAY_SECONDS` | delay every SOAP request (e.g. `2`-`4` for slow responses) |
| AquaCo | `AQUACO_FORCE_REFUSAL` | `1`/`true` refuses payments with `Simulated biller refusal` |
| TopUpNet | `TOPUPNET_CALLBACK_URL` | callback URL (Compose default `http://api:8000/billers/topupnet/callbacks`) |
| TopUpNet | `TOPUPNET_CALLBACK_DELAY_SECONDS` | delay before sending the callback (default `3`) |
| TopUpNet | `TOPUPNET_FORCE_FAILURE` | `1`/`true` makes the callback report `failed` |

## Modules

One folder per module; modules talk through interfaces and events only.

| Module | Folder | Pattern |
|---|---|---|
| P1 Accounts & Wallet + Fees | `src/paylink/modules/accounts_wallet`, `fees_commissions` | Strategy |
| P2 Biller Catalog + Integration | `src/paylink/modules/biller_catalog`, `biller_integration` | Adapter + Factory |
| P3 Payment Processing + Fraud | `src/paylink/modules/payment_processing` | State + Chain of Responsibility |
| P4 Notifications + Reconciliation | `src/paylink/modules/notifications`, `reconciliation` | Observer + event bus |
| Auth | `src/paylink/modules/auth` | Service + JWT/role dependency |
| Shared | `src/paylink/config.py`, `config_api.py`, `events.py`, `outbox.py`, `worker.py`, `audit.py`, `runtime.py`, `auth.py`, `security.py`, `api_docs.py`, `deps.py`, `cli.py` | — |

Hard case tests: `tests/test_payment_flow.py` (1, 2, 3, 6), `tests/test_wallet.py`
(4), `tests/test_notifications.py` (5), `tests/test_reconciliation.py` (7),
`tests/test_hard_case_8.py` (8).

## Main API routes

| Method and path | Purpose |
|---|---|
| `POST /auth/register`, `POST /auth/login` | public registration and login (Bearer JWT) |
| `POST /customers`, `POST /customers/{id}/verification` | admin create bare customer, upgrade to verified |
| `POST /wallets`, `GET /wallets/{id}`, `POST /wallets/{id}/top-ups`, `GET /wallets/{id}/ledger` | wallet and ledger (entries include `created_at` and `description`) |
| `GET /billers`, `GET /billers/{key}`, `/admin/billers...`, `/admin/services/{id}` | biller catalog (seeded with ElectroCo, AquaCo, TopUpNet) |
| `POST /inquiries` | bill amount, fee and total before paying |
| `POST /payments` (header `Idempotency-Key`) | start a payment |
| `GET /payments/{reference}`, `GET /payments/{reference}/history` | payment state and full history |
| `POST /billers/{key}/callbacks` | asynchronous biller callback |
| `POST /payments/{reference}/refund-requests`, `POST /admin/refund-requests/{id}/review` | completed-payment refund |
| `POST /admin/reconciliation/runs`, `GET /admin/reconciliation/runs/{id}` | nightly settlement comparison |
| `POST /admin/agents`, `GET /admin/agents/{id}` | create/read agent accounts (FR-17) |
| `GET /admin/config`, `PATCH /admin/config/fees`, `PATCH /admin/config/limits` | admin fee/limit changes without redeploy (FR-24) |
| `GET /admin/reports/daily?date=YYYY-MM-DD` | daily totals: payments, fees, commissions, per-biller failures (FR-28) |

All routes except `/auth/register`, `/auth/login`, `/health`, `/ready` and internal
biller callbacks need `Authorization: Bearer <token>`. Admin routes need an admin
login token from `POST /auth/login`. Full endpoint table: `docs/endpoints.md`;
curl examples and Swagger steps: `docs/API_TESTING.md`.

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
- `docs/adr/0007-authentication.md` — Argon2id, JWT, name login, admin seeding
- `docs/endpoints.md` — endpoint list with auth and roles
- `docs/API_TESTING.md` — curl and Swagger testing guide
- `docs/openapi.json` — exported OpenAPI schema
- `docs/patterns.md` — five patterns: problem, code before, AI prompt and critique, final code, folder, map
- `docs/non-functional-requirements.md` — measured NFR results
- `docs/quality-analysis.md` — one-page performance, resilience and modifiability analysis
- `docs/deployment-comparison.md` — deployment options, health check, rollback
- `docs/electroco-v2.md` — ElectroCo v2 (v2 is the configured default) changed files
- `docs/architecture.md` — Phase 2 architecture; `docs/requirements.md`, `docs/design/` — Phase 1 pack
- CLI: `PYTHONPATH=src python -m paylink.cli health` (run `--help` for commands)

## Migrations

Add a model change and generate a migration:

```bash
alembic revision --autogenerate -m "describe the schema change"
alembic upgrade head
```

Do not edit a migration that has already been applied.
