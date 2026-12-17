# Running PayLink

PayLink is one FastAPI application plus PostgreSQL. In the Docker Compose setup
it also runs three mock biller servers and three worker containers. This page
covers both ways to start it, every environment variable the code reads, and
what to try first.

## Prerequisites

| Path | You need |
|---|---|
| Docker Compose (recommended) | Docker Engine or Docker Desktop with Compose v2 (`docker compose version`). Nothing else: the images install Python and the dependencies. |
| Without Docker | Python **3.12 or newer** (`pyproject.toml` requires `>=3.12`; the code uses `datetime.UTC` and `StrEnum`) and a PostgreSQL server you can reach, version 16 as in Compose. `pip`, and optionally `git`. |

The application itself needs only these Python packages, from
`requirements.txt`: FastAPI, Uvicorn, SQLAlchemy 2, psycopg 3, Alembic, httpx
and PyJWT. `requirements-dev.txt` adds pytest, pytest-cov and ruff.

There is no Node.js, no bundler and no CDN: the console in `frontend/` is plain
HTML, CSS and JavaScript served by the API itself.

## Path A: Docker Compose

```bash
cp .env.example .env
# edit .env: change POSTGRES_PASSWORD, PAYLINK_ADMIN_TOKEN, PAYLINK_JWT_SECRET
# and the three signing secrets. DATABASE_URL must point at the db service.
docker compose up --build -d
```

What starts, and in what order (`docker-compose.yml`):

| Service | Image | What it does |
|---|---|---|
| `db` | `postgres:16` | The database. Data lives in the named volume `postgres_data`. Health check: `pg_isready`. |
| `mock-electroco`, `mock-aquaco`, `mock-topupnet` | `Dockerfile.mock-*` | The three biller simulators on their own ports inside the network. Health check: `/health`. |
| `api` | `Dockerfile` | Runs `alembic upgrade head` (which applies all seven migrations, including the catalog seed), then `uvicorn paylink.main:app --workers 4` on port 8000. Published to the host as `localhost:8000`. Waits for `db` and the three mocks to be healthy. Mounts `./config` read-write. |
| `worker-notifications` | `Dockerfile.worker` | `python -m paylink.worker notifications`: reads `event_outbox` and writes the notification rows. Mounts `./config` read-only. |
| `worker-reconciliation` | `Dockerfile.worker` | `python -m paylink.worker reconciliation`: turns `PaymentUnknown` events into reconciliation watches. |
| `worker-requery` | `Dockerfile.worker` | `python -m paylink.worker requery`: re-queries payments left in `Unknown` at the configured offsets. Needs the biller base URLs and `ELECTROCO_V2_SIGNING_SECRET`. |

The three workers wait for the API health check, so the schema exists before
they poll.

Useful commands:

```bash
docker compose ps                        # what is up and healthy
docker compose logs -f api               # API log (migrations, requests, errors)
docker compose logs -f worker-notifications
docker compose exec api alembic current  # the schema revision in the database
docker compose down                      # stop; the database volume survives
```

Do not add `--volumes` to `down` unless you mean to delete the local database.

## Path B: without Docker

1. Create a database and a user, for example:

   ```bash
   createdb paylink
   ```

2. Install the dependencies and export the environment. `DATABASE_URL` is
   required: `paylink/database.py` reads it at import time and raises
   `RuntimeError("DATABASE_URL must be set before starting PayLink.")` when it
   is missing.

   ```bash
   python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
   pip install -r requirements-dev.txt

   export DATABASE_URL='postgresql+psycopg://paylink@localhost:5432/paylink'
   export PAYLINK_ADMIN_TOKEN='a-long-random-value'
   export PAYLINK_JWT_SECRET='another-long-random-value-at-least-32-bytes'
   export ELECTROCO_V2_SIGNING_SECRET='the-electroco-v2-request-signing-key'
   ```

   `ELECTROCO_V2_SIGNING_SECRET` is not optional in practice: `config/billers.yaml`
   ships `api_version: v2` for ElectroCo, and building that adapter without a
   signing secret raises `ValueError("ElectroCo v2 requires a request-signing
   secret")`. Set `api_version: v1` in `config/billers.yaml` if you want to run
   the legacy protocol instead.

3. Apply the schema:

   ```bash
   alembic upgrade head
   ```

4. Start the API:

   ```bash
   uvicorn paylink.main:app --app-dir src --reload
   ```

5. Start the workers in separate terminals. They are separate processes on
   purpose: each consumer keeps its own `event_deliveries` rows.

   ```bash
   PYTHONPATH=src python -m paylink.worker notifications
   PYTHONPATH=src python -m paylink.worker reconciliation
   PYTHONPATH=src python -m paylink.worker requery
   ```

6. Optional: the biller mocks. Without them a payment still runs, but the biller
   call fails and the payment ends in `Unknown` with the funds held. Run each
   mock on its own port and point the API at it:

   ```bash
   uvicorn paylink.modules.biller_integration.mocks.electroco:app --app-dir src --port 8001
   uvicorn paylink.modules.biller_integration.mocks.aquaco:app   --app-dir src --port 8002
   uvicorn paylink.modules.biller_integration.mocks.topupnet:app --app-dir src --port 8003

   export ELECTROCO_BASE_URL=http://127.0.0.1:8001
   export AQUACO_BASE_URL=http://127.0.0.1:8002
   export TOPUPNET_BASE_URL=http://127.0.0.1:8003
   ```

   If you leave those variables unset, the code falls back to
   `http://mock-<key>:8000`, which only resolves inside the Compose network.

## Environment variables

Every variable the code reads, where it is read, and what happens when it is
missing. No secret is stored in a YAML file; the YAML only names the variable
(for example `callback_secret_env: ELECTROCO_CALLBACK_SIGNING_SECRET`).

### The API (`uvicorn paylink.main:app`)

| Variable | Read by | Required | Effect when missing |
|---|---|---|---|
| `DATABASE_URL` | `paylink/database.py`, `migrations/env.py` | yes | `RuntimeError` at import: the app and Alembic both refuse to start. |
| `PAYLINK_ADMIN_TOKEN` | `paylink/auth.py` | yes in practice | Every admin route and the whole console answer **503** "Catalog administration is not configured"; nothing is open instead. |
| `PAYLINK_JWT_SECRET` | `paylink/auth.py` | yes for customer login | `POST /customers`, `POST /auth/login` and every bearer-token route answer **503** "Customer authentication is not configured". |
| `PAYLINK_CONFIG_DIR` | `paylink/config.py` | no | Defaults to the `config/` folder next to `src/`. Point it elsewhere to run with a different configuration set (the tests use this to get a throwaway copy). |
| `ELECTROCO_BASE_URL` | `paylink/runtime.py` via `billers.electroco.base_url_env` | no | Falls back to `http://mock-electroco:8000`. |
| `AQUACO_BASE_URL` | same, for `aquaco` | no | Falls back to `http://mock-aquaco:8000`. |
| `TOPUPNET_BASE_URL` | same, for `topupnet` | no | Falls back to `http://mock-topupnet:8000`. |
| `ELECTROCO_V2_SIGNING_SECRET` | `biller_integration/registry.py` | yes while `api_version: v2` | The runtime cannot build the ElectroCo adapter (`ValueError`), so the first request that needs the runtime fails. |
| `ELECTROCO_CALLBACK_SIGNING_SECRET` | `biller_integration/callbacks.py` via `billers.electroco.callback_secret_env` | yes for callbacks | `POST /billers/electroco/callbacks` answers **503**: an unsigned callback is never trusted. |
| `AQUACO_CALLBACK_SIGNING_SECRET` | same, for `aquaco` | yes for callbacks | 503 on AquaCo callbacks. |
| `TOPUPNET_CALLBACK_SIGNING_SECRET` | same, for `topupnet` | yes for callbacks | 503 on TopUpNet callbacks. |

### The workers (`python -m paylink.worker ...`)

| Variable | Consumers | Effect |
|---|---|---|
| `DATABASE_URL` | all three | Required, same rule as the API. |
| `PAYLINK_CONFIG_DIR` | all three | Optional, same default. The re-query worker reloads the configuration on every tick. |
| `ELECTROCO_BASE_URL`, `AQUACO_BASE_URL`, `TOPUPNET_BASE_URL` | `requery` only | The re-query worker builds the adapters itself, so it needs the same URLs as the API. |
| `ELECTROCO_V2_SIGNING_SECRET` | `requery` only | The same reason: it signs its own ElectroCo v2 requests. |

### The mock billers

| Variable | Mock | Effect |
|---|---|---|
| `ELECTROCO_RESPONSE_DELAY_SECONDS` | ElectroCo | Sleeps this long on every request. `12` makes a payment hit the 10 s live timeout and become `Unknown`. |
| `ELECTROCO_SIMULATE_FAILURE` | ElectroCo | `1`/`true`/`yes`/`on` makes every payment answer `failed`. |
| `ELECTROCO_V2_SIGNING_SECRET` | ElectroCo v2 routes | The key it verifies `X-Signature` with. Unset: the v2 routes answer 503. |
| `AQUACO_RESPONSE_DELAY_SECONDS` | AquaCo | Sleeps this long on every SOAP request. |
| `AQUACO_FORCE_REFUSAL` | AquaCo | `1`/`true` makes every payment answer `failed`. |
| `TOPUPNET_FORCE_FAILURE` | TopUpNet | `1`/`true` makes the callback (and a later query) report `failed`. |
| `TOPUPNET_CALLBACK_URL` | TopUpNet | Where the mock posts its asynchronous callback. Compose sets `http://api:8000/billers/topupnet/callbacks`. Unset: the mock never calls back. |
| `TOPUPNET_CALLBACK_DELAY_SECONDS` | TopUpNet | Seconds before the callback is posted. Default `5` in the mock, `3` in Compose. |
| `TOPUPNET_CALLBACK_SIGNING_SECRET` | TopUpNet | The key the mock signs its callback with. It must equal the API's `TOPUPNET_CALLBACK_SIGNING_SECRET`, or the API answers 401. |

### Compose only

`POSTGRES_DB`, `POSTGRES_USER` and `POSTGRES_PASSWORD` are read by the `db`
service; `DATABASE_URL` must match them. `.env.example` carries local values
and a comment saying to change them. Compose also passes the mock controls
above through from `.env` (`ELECTROCO_RESPONSE_DELAY_SECONDS`,
`ELECTROCO_SIMULATE_FAILURE`, `AQUACO_RESPONSE_DELAY_SECONDS`,
`AQUACO_FORCE_REFUSAL`, `TOPUPNET_FORCE_FAILURE`, `TOPUPNET_CALLBACK_URL`,
`TOPUPNET_CALLBACK_DELAY_SECONDS`).

### The CLI (`python -m paylink.cli`)

| Variable | Effect |
|---|---|
| `PAYLINK_URL` | Base URL, default `http://localhost:8000`. |
| `PAYLINK_ACCESS_TOKEN` | A customer access token, used when `--token` is not given. |
| `PAYLINK_ADMIN_TOKEN` | The admin token for `daily-report` and `demo`, when `--admin-token` is not given. |

### Tests

| Variable | Effect |
|---|---|
| `TEST_DATABASE_URL` | Turns on the PostgreSQL integration tests. It must be a `postgresql+psycopg` URL for a database named `paylink_test` on localhost, and `DATABASE_URL` must equal it exactly; anything else fails the run on purpose. Unset: those tests skip. |

## The first three things to try

### 1. Health, readiness and the console

```bash
curl -s localhost:8000/health          # {"status":"ok"} (the process is alive)
curl -s localhost:8000/ready           # {"status":"ready","database":"ok"} (it can reach PostgreSQL)
```

Open <http://localhost:8000/> and paste `PAYLINK_ADMIN_TOKEN`. That is the
operations console ([admin-console.md](admin-console.md)); its Overview screen
calls `GET /admin/reports/daily`. <http://localhost:8000/docs> is the generated
OpenAPI page.

### 2. One payment, end to end, with curl

A payment needs a customer, a wallet with money in it, and a service. Money
enters a wallet only from a funding source, so the sequence is: register, open
the wallet, add a mock card, top up, inquire, pay.

```bash
# register (open route: this is how a customer gets its first token)
curl -s -X POST localhost:8000/customers -H 'Content-Type: application/json' \
  -d '{"password": "a-long-password"}'
# -> {"id": "<customer id>", "access_token": "<token>", ...}

CID=<customer id>
TOKEN=<access_token>
ADMIN=<PAYLINK_ADMIN_TOKEN>

# open the wallet (a customer may open its own; the admin token works too)
curl -s -X POST localhost:8000/wallets -H "X-Admin-Token: $ADMIN" \
  -H 'Content-Type: application/json' \
  -d "{\"owner_type\": \"customer\", \"owner_id\": \"$CID\"}"
# -> {"id": "<wallet id>", "total": "0.00", ...}

WID=<wallet id>

# add a mock card for this customer
curl -s -X POST localhost:8000/funding-sources -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d "{\"owner_type\": \"customer\", \"owner_id\": \"$CID\", \"kind\": \"card\", \"last4\": \"4242\"}"
# -> {"id": "<source id>", "reference": "**** **** **** 4242", "available": "5000.00", ...}

SID=<source id>

# top up 500.00 from that card
curl -s -X POST localhost:8000/wallets/$WID/top-ups -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -H 'Idempotency-Key: topup-1' \
  -d "{\"amount\": \"500.00\", \"funding_source_id\": \"$SID\"}"
# -> {"status": "succeeded", "total": "500.00", "available": "500.00", ...}

# the ElectroCo service id (the catalog is seeded by migration 0005)
curl -s localhost:8000/billers | python -m json.tool | grep -A3 '"adapter_key": "electroco"'
SERVICE=<service id under electroco>

# inquire: bill amount, fee, total
curl -s -X POST localhost:8000/inquiries -H 'Content-Type: application/json' \
  -d '{"biller_key": "electroco", "customer_inputs": {"meter_number": "12345"}}'
# -> {"amount": "350.00", "service_fee": "2.50", "total": "352.50", ...}

# pay
curl -s -X POST localhost:8000/payments -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -H 'Idempotency-Key: pay-1' \
  -d "{\"customer_id\": \"$CID\", \"service_id\": \"$SERVICE\", \"amount\": \"350.00\",
       \"customer_inputs\": {\"meter_number\": \"12345\"}}"
# -> {"reference": "PL-...", "state": "completed", ...}

curl -s localhost:8000/payments/<reference>/history -H "Authorization: Bearer $TOKEN"
```

Send the same `Idempotency-Key` with the same body again: the same reference
comes back and nothing is charged twice. Change the amount and keep the key:
HTTP 409.

### 3. The console's Test payment screen, or the CLI demo

- **Console**: <http://localhost:8000/> → *Test payment*. It runs the whole
  sequence above through the real API (inquiry, a verified customer, a mock
  card, a wallet, a top-up, the payment) and prints every step and its result.
  This is the quickest way to see a payment work.
- **CLI**: `docker compose exec api python -m paylink.cli demo funding` (or
  `PYTHONPATH=src python -m paylink.cli demo funding` with the admin token in
  `PAYLINK_ADMIN_TOKEN`). It shows a refusal, a decline, a provider failure and
  a real top-up next to each other, with both ledger sides.

  The other four modes are runnable too: `demo auth`, `demo idempotency`,
  `demo breaker` and `demo recover` each set up their own customer, wallet, mock
  card and top-up through the API, so they need nothing beyond the admin token.
  `demo breaker` expects the biller to be down (`docker compose stop
  mock-electroco`) and `demo recover` expects it back up.

  To record the demos, start the stack with the single-worker override: the
  circuit breaker lives in the process memory, so one API process is what makes
  `demo breaker` fail fast on the third payment on every run, instead of landing
  on another of the default stack's four workers.

  ```bash
  docker compose -f docker-compose.yml -f docker-compose.demo.yml up --build -d
  docker compose exec api python -m paylink.cli demo breaker
  docker compose -f docker-compose.yml -f docker-compose.demo.yml down
  ```

`PYTHONPATH=src python -m paylink.cli --help` lists the rest: `health`,
`ready`, `billers`, `inquire`, `register`, `login`, `me`, `pay`, `payment`,
`daily-report`.
