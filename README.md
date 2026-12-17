# PayLink

PayLink is a bill-payment and digital-wallet backend for Egyptian utility bills
(electricity, water, mobile top-up and internet). Money enters a wallet from a
funding source (a mock card or bank account) and never from nowhere: every
top-up writes a debit on the source and a matching credit on the wallet. It
holds money in a ledger, calls heterogeneous billers through adapters, protects
money with a hold before the biller call, and reconciles the result against a
nightly settlement file.
Customers sign in with a password and a short-lived JWT and can only reach their
own records; a retried payment with the same `Idempotency-Key` is charged once;
biller calls are retried with backoff and protected by a circuit breaker.

Stack: Python 3.12+, FastAPI, SQLAlchemy 2, Alembic, PostgreSQL 16, pytest +
pytest-cov, Docker Compose, GitHub Actions.

## Documentation

The documentation set lives in [`docs/`](docs/README.md), and
[`docs/README.md`](docs/README.md) is its index. Start with
[getting started](docs/getting-started.md) to run the stack, then
[architecture](docs/architecture.md),
[the payment lifecycle](docs/payment-lifecycle.md),
[money and the ledger](docs/money-and-ledger.md),
[authentication](docs/authentication-idempotency-resilience.md),
[billers](docs/billers.md), [the console](docs/admin-console.md),
[the data model](docs/data-model.md), [operations](docs/operations.md),
[testing](docs/testing.md), [troubleshooting](docs/troubleshooting.md) and
[known limitations](docs/limitations.md). This README is the short version.

## Quick start (two commands)

Install Docker Desktop and Git first. Then, in the repository root:

```bash
cp .env.example .env
docker compose up --build -d
```

Change the local passwords in `.env` (PostgreSQL, the admin token and
`PAYLINK_JWT_SECRET`, which signs the customer access tokens) before you share a
machine. Compose starts
PostgreSQL, the API, three mock billers (ElectroCo, AquaCo, TopUpNet) and three
workers (`worker-notifications`, `worker-reconciliation`, `worker-requery`).
The API container applies the Alembic migrations (including
`0005_seed_catalog`, which seeds ElectroCo, AquaCo, TopUpNet and their services
and required inputs on a fresh database) before it starts, then runs four
Uvicorn workers. The workers read `event_outbox` / poll due `Unknown` payments
after the API is healthy.

- Admin dashboard: <http://localhost:8000/> (paste `PAYLINK_ADMIN_TOKEN` to open it)
- API health: <http://localhost:8000/health> -> `{"status":"ok"}`
- API and database readiness: <http://localhost:8000/ready> -> `{"status":"ready","database":"ok"}`
- Interactive API documentation: <http://localhost:8000/docs>
- Small CLI client (health, billers, register, login, me, inquire, pay, payment,
  daily-report, and the discussion demos
  `demo auth|idempotency|breaker|recover|funding`):
  `PYTHONPATH=src python -m paylink.cli --help`

Stop the system with `docker compose down`. Do not add `--volumes` unless you
want to delete the local database.

Run without Docker: create a PostgreSQL database, set `DATABASE_URL`, then
`pip install -r requirements-dev.txt`, `alembic upgrade head`,
`uvicorn paylink.main:app --app-dir src --reload`. Start the three workers in
separate terminals: `PYTHONPATH=src python -m paylink.worker notifications`,
`PYTHONPATH=src python -m paylink.worker reconciliation` and
`PYTHONPATH=src python -m paylink.worker requery`.

## Customer login, idempotency and resilience

A customer registers with a password and receives a 30-minute JWT:

```bash
curl -s -X POST localhost:8000/customers -H 'Content-Type: application/json' \
  -d '{"password": "my-long-password"}'
curl -s -X POST localhost:8000/auth/login -H 'Content-Type: application/json' \
  -d '{"customer_id": "<id>", "password": "my-long-password"}'
curl -s localhost:8000/auth/me -H "Authorization: Bearer <token>"
```

A payment carries an idempotency key; posting it twice returns the first
response and charges once, and the same key with a different body is a 409:

```bash
curl -s -X POST localhost:8000/payments -H "Authorization: Bearer <token>" \
  -H 'Content-Type: application/json' -H 'Idempotency-Key: retry-1' \
  -d '{"customer_id": "<id>", "service_id": "<service>", "amount": "100.00", "customer_inputs": {"meter_number": "12345"}}'
```

Biller calls are retried with exponential backoff and jitter, and a per-biller
circuit breaker fails fast while a biller is down. The rules and the numbers
live in `docs/authentication-idempotency-resilience.md`,
`config/resilience.yaml` and `payment_retry_safe` in `config/billers.yaml`.

## Funding sources: where the money comes from

A wallet is only credited from a funding source. Add one (a mock card or a mock
bank account) for the customer or the agent, then name it on every top-up:

```bash
curl -s -X POST localhost:8000/funding-sources -H "Authorization: Bearer <token>" \
  -H 'Content-Type: application/json' \
  -d '{"owner_type": "customer", "owner_id": "<id>", "kind": "card", "last4": "4242"}'
curl -s -X POST localhost:8000/wallets/<wallet id>/top-ups \
  -H "Authorization: Bearer <token>" -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: topup-1' \
  -d '{"amount": "250.00", "funding_source_id": "<funding source id>"}'
```

The mock provider answers one of three ways, and the database records each one
truthfully:

| Outcome | HTTP | What the database keeps |
|---|---|---|
| approved | 201 | one `funding_debit` on the source, one `top_up` credit on the wallet, and a `funding_transactions` row pointing at both |
| declined (issuer, or more than the source holds) | 402 | a `declined` funding transaction with the reason, and no ledger row at all |
| failed (the provider could not be reached) | 502 | a `failed` funding transaction with the reason, and no ledger row at all |

A top-up with no `funding_source_id` is refused with 400 and nothing is
credited. The same `Idempotency-Key` twice returns the first transaction
(`"replayed": true`) instead of charging the source again; the same key with a
different amount is a 409. `GET /funding-sources/{id}/ledger` shows the debit
side, `GET /wallets/{id}/ledger` the credit side, and
`GET /admin/funding/reconciliation` adds both up and reports any difference.

The sandbox values are the last four digits: `0002` always declines, `0003`
always fails. Everything else charges normally, up to the source's opening
balance. One command shows a refusal, a decline, a failure and a success next to
each other:

```bash
docker compose exec api python -m paylink.cli demo funding
```

## Recording the live demo: one API worker

The circuit breaker counts failures in the memory of the process that owns it,
so `demo breaker` tells the same story every time only when the API is a single
process. With the four workers of `docker-compose.yml`, a payment can reach a
worker whose breaker is still closed, and the run prints "retried" where the
script says "fail fast".

`docker-compose.demo.yml` is that path. It overrides one thing, the API command,
to `--workers 1`. The default stack keeps its four workers; nothing else about
the demo changes.

```bash
docker compose -f docker-compose.yml -f docker-compose.demo.yml up --build -d

docker compose exec api python -m paylink.cli demo auth
docker compose exec api python -m paylink.cli demo idempotency
docker compose exec api python -m paylink.cli demo funding
docker compose stop mock-electroco
docker compose exec api python -m paylink.cli demo breaker
docker compose start mock-electroco
docker compose exec api python -m paylink.cli demo recover

docker compose -f docker-compose.yml -f docker-compose.demo.yml down
```

`demo breaker` needs the biller stopped and `demo recover` needs it back up, in
that order. `demo auth`, `demo idempotency` and `demo funding` need the biller
up, and can run in any order around them.

## Admin dashboard

`frontend/` is a plain HTML, CSS and JavaScript console: no npm, no bundler, no
CDN, no external fonts. FastAPI mounts it at `/` (after every API route, so the
API keeps priority) and it talks to the same API with the administrator token in
the `X-Admin-Token` header. The token is kept in the page's memory only.

| Screen | What it does |
|---|---|
| Overview | the day's totals, the state mix, failures per biller, the last ten payments |
| Payments | filterable table plus a detail panel with the attempts and events of one payment |
| Wallets | ledger-derived balances and the holds that are still open |
| Funding | the cards and bank accounts behind every top-up: add one, charge it, see both ledger sides and whether they reconcile |
| Billers & services | the catalog, with add and delete (delete is refused while payments reference the biller) |
| Fees | reads the live rules and edits them through `PATCH /admin/config/fees` |
| Notifications | the notification log, and the message templates in `notifications.yaml` |
| Database | read-only browser over the application tables |
| Settings | limits, biller timeouts and fraud thresholds |
| Test payment | runs one payment end to end through the real API and shows every step |

Read-only console routes live in `src/paylink/admin_console.py`; the settings
screen uses `PATCH /admin/config/runtime` next to the existing fees and limits
routes. Open <http://localhost:8000/> after `docker compose up` or after
`uvicorn paylink.main:app --app-dir src`.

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
| `config/funding.yaml` | the mock provider's opening balance per kind, its sandbox decline and failure digits, the minimum and maximum top-up |
| `config/fraud.yaml` | velocity limit, window and block minutes |
| `config/timeouts.yaml` | live biller timeout, re-query offsets (1, 5, 15 minutes) |
| `config/notifications.yaml` | channels, retry count, message templates |
| `config/billers.yaml` | one entry per biller: adapter kind, base URL env name, ElectroCo version, callback signing secret env name, and `payment_retry_safe` (whether the biller de-duplicates a repeated payment call) |
| `config/reconciliation.yaml` | paid and failed status words in settlement files |
| `config/events.yaml` | event worker poll interval and batch size |
| `config/auth.yaml` | token lifetime, JWT issuer, minimum password length, PBKDF2 rounds |
| `config/resilience.yaml` | retry attempts, backoff, jitter, retryable HTTP statuses, breaker thresholds |

`paylink/config.py` loads the folder and fails at startup if a value is missing.
In Compose the `./config` folder is bind-mounted into the API (read-write) and
workers (read-only), so admin changes persist on the host.
`GET /admin/config` returns the current fees and limits; `PATCH
/admin/config/fees` and `PATCH /admin/config/limits` validate, write the YAML
file atomically and audit the change. A fingerprint check reloads the config
and rebuilds the runtime without restarting the containers (FR-24).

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
| TopUpNet | `TOPUPNET_CALLBACK_SIGNING_SECRET` | key the mock signs its callbacks with; the API rejects a callback whose `X-Signature` does not match the biller's secret |

The funding provider is a mock too, and it lives in the application instead of a
container: `src/paylink/modules/accounts_wallet/provider.py`. Its opening
balances, sandbox digits and the top-up limits are in `config/funding.yaml`, so a
different number needs no code change.

## Modules

One folder per module; modules talk through interfaces and events only.

| Module | Folder | Pattern |
|---|---|---|
| P1 Accounts & Wallet + Fees | `src/paylink/modules/accounts_wallet` (`funding.py` + `provider.py` for where the money comes from), `fees_commissions` | Strategy |
| P2 Biller Catalog + Integration | `src/paylink/modules/biller_catalog`, `biller_integration` | Adapter + Factory |
| P3 Payment Processing + Fraud | `src/paylink/modules/payment_processing` | State + Chain of Responsibility |
| P4 Notifications + Reconciliation | `src/paylink/modules/notifications`, `reconciliation` | Observer + event bus |
| Shared | `src/paylink/config.py`, `config_api.py`, `events.py`, `outbox.py`, `worker.py`, `audit.py`, `runtime.py`, `auth.py`, `deps.py`, `cli.py` | — |

Hard case tests: `tests/test_payment_flow.py` (1, 2, 3, 6), `tests/test_wallet.py`
(4), `tests/test_notifications.py` (5), `tests/test_reconciliation.py` (7),
`tests/test_hard_case_8.py` (8).

## Main API routes

| Method and path | Purpose |
|---|---|
| `POST /customers` | register a customer with a password; returns its first access token (open) |
| `POST /auth/login`, `GET /auth/me` | exchange the customer id and password for a token; read the customer behind the token |
| `GET /customers/{id}`, `POST /customers/{id}/verification` | the customer's own record; the admin token upgrades to verified, a customer may only request it |
| `POST /wallets`, `GET /wallets/{id}`, `GET /wallets/{id}/ledger` | wallet and ledger: a customer reaches its own wallets, the admin token reaches every wallet (entries include `created_at` and `description`) |
| `POST /funding-sources`, `GET /funding-sources/{id}`, `DELETE /funding-sources/{id}`, `GET /funding-sources/{id}/ledger`, `GET /wallets/{id}/funding-sources` | the cards and bank accounts that can fund a wallet: add, read, remove, and the debit side of their ledger |
| `POST /wallets/{id}/top-ups` (header `Idempotency-Key`, body `funding_source_id`) | credit a wallet from a funding source: 201 approved, 402 declined, 502 provider failure, 400 no source, 409 a reused key with different data |
| `GET /billers`, `GET /billers/{key}`, `/admin/billers...`, `/admin/services/{id}` | biller catalog (seeded with ElectroCo, AquaCo, TopUpNet) |
| `POST /inquiries` | bill amount, fee and total before paying |
| `POST /payments` (header `Idempotency-Key`) | start a payment |
| `GET /payments/{reference}`, `GET /payments/{reference}/history` | payment state and full history (the payer, or the admin token) |
| `POST /billers/{key}/callbacks` | asynchronous biller callback, signed with the biller's callback secret in the `X-Signature` header |
| `POST /payments/{reference}/refund-requests`, `POST /admin/refund-requests/{id}/review` | completed-payment refund |
| `POST /admin/reconciliation/runs`, `GET /admin/reconciliation/runs/{id}` | nightly settlement comparison |
| `POST /admin/agents`, `GET /admin/agents/{id}` | create/read agent accounts (FR-17) |
| `GET /admin/config`, `PATCH /admin/config/fees`, `PATCH /admin/config/limits` | admin fee/limit changes without redeploy (FR-24) |
| `GET /admin/reports/daily?date=YYYY-MM-DD` | daily totals: payments, fees, commissions, per-biller failures (FR-28) |
| `GET /admin/funding-sources`, `GET /admin/funding/reconciliation` | the console's Funding screen: every source with what it still has, and both ledger sides added up |

Customer-facing routes need `Authorization: Bearer <access token>` from
`POST /auth/login` (or the registration response); a customer only reaches its
own records. Admin routes need the `X-Admin-Token` header (value from
`PAYLINK_ADMIN_TOKEN`); the admin token also reaches every customer route, which
is how the console keeps working.

Biller callbacks are signed: `X-Signature` is the hex HMAC-SHA256 of
`biller_key`, `reference`, `status` and `message` joined by newlines, keyed with
the secret named by `billers.<key>.callback_secret_env` in
`config/billers.yaml`. An unsigned or wrongly signed callback is refused with
401; a biller with no configured secret is refused with 503.

## Tests

```bash
python -m pytest tests --ignore=tests/integration --cov=paylink --cov-fail-under=70
python -m pytest tests -k hard_case_ --ignore=tests/integration -v
ruff check . && ruff format --check .
```

Customer authentication, idempotency keys, biller resilience and funding have
their own files: `tests/test_customer_auth.py`, `tests/test_idempotency.py`,
`tests/test_resilience.py` and `tests/test_funding.py`.

Unit tests use SQLite and need no server. The PostgreSQL integration tests in
`tests/integration` run in CI against a PostgreSQL 16 service.

## Design records

Every document, with a one-line summary of each, is listed in
[`docs/README.md`](docs/README.md). The records a reviewer usually opens:

- `docs/adr/0001-postgres-alembic.md` — PostgreSQL + Alembic
- `docs/adr/0002-idempotency-409.md` — same key with different data returns 409
- `docs/adr/0003-hold-before-biller-call.md` — hold before the biller call
- `docs/adr/0004-architecture-style.md` — hexagonal modular monolith
- `docs/adr/0005-module-communication.md` — service layer + outbox event bus with worker consumers
- `docs/adr/0006-data-ownership.md` — one database, one owner per table
- `docs/patterns.md` — five patterns: problem, code before, AI prompt and critique, final code, folder, map
- `docs/non-functional-requirements.md` — measured NFR results
- `docs/quality-analysis.md` — one-page performance, resilience and modifiability analysis
- `docs/deployment-comparison.md` — deployment options, health check, rollback
- `docs/electroco-v2.md` — ElectroCo v2 (v2 is the configured default) changed files
- `docs/architecture.md` — the as-built architecture; `docs/requirements.md`,
  `docs/design/` — the Phase 1 pack
- CLI: `PYTHONPATH=src python -m paylink.cli health` (run `--help` for commands)

## Migrations

Add a model change and generate a migration:

```bash
alembic revision --autogenerate -m "describe the schema change"
alembic upgrade head
```

Do not edit a migration that has already been applied.
