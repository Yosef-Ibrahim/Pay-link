# Operations

This page covers the configuration files, the runtime that reads them, logging,
health checks, the workers, the outbox, and how the thing is deployed.

## Configuration

Every business number lives in `config/*.yaml`. `paylink/config.py` merges every
`*.yaml` file in the folder into one mapping at load time, so the file names are
a reading aid, not a contract; what matters is that no two files define the same
top-level section (`Configuration section 'X' is defined twice` is a startup
error). `PAYLINK_CONFIG_DIR` points the loader somewhere else; the default is the
`config/` folder next to `src/`.

| File | Keys and current values |
|---|---|
| `auth.yaml` | `issuer: paylink`, `access_token_ttl_minutes: 30`, `password_min_length: 8`, `pbkdf2_iterations: 600000` |
| `billers.yaml` | one entry per biller: `name`, `adapter` (the protocol kind), `base_url_env` (the environment variable that holds the URL), optional `api_version` (ElectroCo: `v2`), `callback_secret_env`, `payment_retry_safe` (`true`/`false`/`true` today) |
| `events.yaml` | `poll_interval_seconds: 1`, `batch_size: 20` |
| `fees.yaml` | `rules` per biller key (`fixed`, `percentage` with `minimum`, `tiered` with `tiers`), `default`, one `promotion` (`biller_key`, `starts_at`, `ends_at`, `fee`), `commission.rate: 0.40` |
| `fraud.yaml` | `velocity.max_payments: 5`, `window_seconds: 60`, `block_minutes: 10` |
| `funding.yaml` | `provider.name: mock`, `opening_balance.card: 5000.00`, `opening_balance.bank_account: 50000.00`, `default_last4` per kind, `sandbox_decline_suffix: "0002"`, `sandbox_failure_suffix: "0003"`, `limits.minimum_top_up: 10.00`, `limits.maximum_top_up: 20000.00` |
| `limits.yaml` | `single_payment.minimum: 5.00`, `single_payment.maximum: 10000.00`, `daily.basic: 5000.00`, `daily.verified: 30000.00` |
| `notifications.yaml` | `channels: [sms, push]`, `max_retries: 3`, `templates.completed`/`failed`/`unknown` with `{reference}`, `{amount}`, `{fee}`, `{reason}` placeholders |
| `reconciliation.yaml` | `paid_statuses: [paid, completed]`, `failed_statuses: [failed, refused]` |
| `resilience.yaml` | `retry.max_attempts: 3`, `base_delay_ms: 200`, `max_delay_ms: 2000`, `jitter_ratio: 0.5`, `retryable_statuses: [429, 500, 502, 503, 504]`; `circuit_breaker.failure_threshold: 3`, `open_seconds: 20`, `half_open_max_calls: 1`, `half_open_successes: 1` |
| `timeouts.yaml` | `biller.live_timeout_seconds: 10`, `biller.requery_minutes: [1, 5, 15]` |

No secret is in these files. The JWT key, the admin token and every signing
secret are environment variables; the YAML only names the variable to read (for
example `callback_secret_env`). That is deliberate: the console can rewrite the
YAML files, and it must never be able to read or write a secret.

### Reloading

`get_config()` caches by a fingerprint of the YAML files (name, mtime, size), so
the next call after a change loads the new values. `deps.get_runtime()` compares
the configuration object it built from with the current one and rebuilds the
runtime (httpx client, adapters, senders, call guard) when it changed. The result
is that a fee or limit change made from the console applies to the next request
in the API process that serves it, with no restart.

`update_yaml_section(file, section, value)` is how the admin routes write: it
reads the file, replaces one top-level section, writes a temporary file next to
it and renames it over the original, then drops the cache entry. A crash mid-write
leaves the old file intact.

Two things it does not do: it does not reload the *workers* (the re-query worker
reloads every tick, the two outbox workers read the configuration once at
startup), and it does not coordinate across API workers, so with four Uvicorn
processes each one notices the change on its own next request. That is fine for a
fee change and worth knowing for a limit change during load.

## Logging

| Where | What you get |
|---|---|
| API | Uvicorn's own access and error log (stdout). The application itself logs through `logging.getLogger(__name__)`; nothing is configured in code, so the level is whatever Uvicorn sets. |
| Workers | `logging.basicConfig(level=INFO, format="%(asctime)s %(name)s %(message)s")`, so every line carries the time and the module. |
| Mocks | Uvicorn access log per request. |

Log lines worth knowing:

| Logger | Message | Means |
|---|---|---|
| `paylink.modules.biller_integration.resilience` | `Retrying payment to 'aquaco' in 0.312s after attempt 1/3: …` | a retry is happening; the operation, biller, delay and attempt are in the line |
| same | `Circuit opened for biller 'aquaco'` | the breaker crossed its failure threshold |
| `paylink.modules.payment_processing.service` | `Circuit open for aquaco: payment PL-… fails fast` | a payment went `unknown` without a biller call |
| same | `Duplicate callback ignored for PL-… in state completed` | a repeated callback arrived |
| `paylink.worker` | `Consumer notifications failed on event 12 (PaymentCompleted); it stays pending` | a handler raised; the event will be retried on the next poll |
| `paylink.worker` | `Re-query tick failed; it will retry on the next poll` | the whole re-query pass raised |
| `paylink.modules.notifications.senders` | `[sms] to <customer id>: Payment PL-… is complete.` | the local sender "delivered" a notification; this is the only place a notification leaves the system today |
| `paylink.modules.notifications.service` | `Notification already recorded for PL-…; skipping` | the de-duplication rule fired |

There is no structured logging, no request id and no log shipping: the lines go
to the container's stdout, which is what `docker compose logs` reads.

## Health and readiness

| Route | What it proves | Answer |
|---|---|---|
| `GET /health` | the process is alive and routing | `{"status":"ok"}`; it does not touch the database |
| `GET /ready` | the process can reach PostgreSQL (`SELECT 1`) | `{"status":"ready","database":"ok"}`, or **503** `{"detail":"Database is unavailable"}` |

Compose uses `/ready` for the API health check (every 10 s, 3 s timeout, 5
retries) and `/health` for each mock. The deploy job in CI polls both. `/ready`
deliberately returns a fixed message instead of the driver's error, so a probe
cannot leak the connection string.

## Workers

Three consumers, one process each, started with
`python -m paylink.worker <consumer>`:

| Consumer | Loop | Stops on |
|---|---|---|
| `notifications` | every `events.poll_interval_seconds` (1 s), read up to `events.batch_size` (20) undelivered events, render and send | `SIGTERM`/`SIGINT`, converted to `KeyboardInterrupt` and logged as `Worker notifications stopped` |
| `reconciliation` | same loop, but only `PaymentUnknown` events produce work (one watch row each) | same |
| `requery` | a different loop: every tick it reloads the configuration, builds the adapters with a fresh `httpx.AsyncClient`, and runs one `RequeryService.run_due()` pass (which first releases any hold orphaned in `funds_held`, then re-queries due `unknown` payments); it sleeps only when the pass did nothing | same |

A worker needs `DATABASE_URL`; the re-query worker also needs the biller base
URLs and `ELECTROCO_V2_SIGNING_SECRET`, because it builds its own adapters.

The two outbox workers are interchangeable in shape: a handler that raises rolls
the transaction back, the event stays pending, and the next poll tries again.
There is no retry counter and no dead-letter queue, so a permanently failing
event is retried forever and logged each time (see
[limitations.md](limitations.md#the-outbox-has-no-dead-letter-queue)).

## The outbox

```text
publisher (payment transaction)      worker
  session.add(EventOutboxRecord)  →  pending_events(consumer, limit)
  session.commit()                   SELECT … WHERE id NOT IN (delivered by me)
                                     ORDER BY id LIMIT n        [FOR UPDATE SKIP LOCKED]
                                     handler(session, event)
                                     session.add(EventDeliveryRecord)
                                     session.commit()          ← work and delivery together
```

- The event and the state change commit together, so a crash cannot lose an
  event that the payment already recorded.
- `FOR UPDATE SKIP LOCKED` is applied only on PostgreSQL (the dialect is
  checked), so two workers do not deliver the same row at the same time. On
  SQLite the clause is skipped, which is fine for the single-threaded tests.
- Delivery is at-least-once: a crash between the handler's work and the commit
  replays the event. Both handlers are safe to replay (notifications de-duplicate
  on payment + body; watches are unique per payment).
- The consumers are independent: the notification consumer's backlog does not
  slow the reconciliation consumer, and a notification failure never touches a
  payment.
- Latency: up to one poll interval (1 s) between the commit and the notification
  row. Notifications are not sent inline, by design (hard case 5).

## Deployment

### Docker Compose (the chosen option)

`docker-compose.yml` defines `db`, `api`, the three mocks and the three workers,
with health checks and `depends_on` conditions. The API container applies the
migrations before it starts serving, so a fresh volume is seeded on first boot.
`./config` is mounted read-write into the API and read-only into the workers.
The database is the named volume `postgres_data`; `docker compose down` keeps it,
`docker compose down --volumes` deletes it.

```bash
cp .env.example .env      # change the passwords and secrets
docker compose up --build -d
docker compose ps
docker compose logs -f api
docker compose down
```

### Backups

```bash
docker compose exec db pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB" > paylink-$(date +%F).sql
docker compose exec -T db psql -U "$POSTGRES_USER" "$POSTGRES_DB" < paylink-2026-12-17.sql
```

A dump plus `config/` is a complete backup: the configuration is not in the
database.

### CI/CD

`.github/workflows/ci.yml` has six jobs:

| Job | What it runs |
|---|---|
| `quality` | `ruff check .` and `ruff format --check .` |
| `unit-tests` | `pytest tests --ignore=tests/integration --cov=paylink --cov-fail-under=70 --cov-report=term-missing --cov-report=xml` |
| `hard-cases` | `pytest tests -k hard_case_ --ignore=tests/integration -v` |
| `postgres-integration` | a `postgres:16` service, `alembic upgrade head`, `alembic history`, `alembic current`, then `pytest tests/integration -v` |
| `docker-build` | `docker compose config --quiet` and a build of all five images |
| `deploy` | on a push to `main` only, after the five above: `docker compose up --build -d`, poll `/health` and `/ready` for 120 s, smoke-check that `GET /billers` contains the three seeded billers, and on failure print diagnostics, `docker compose down --remove-orphans` and the rollback commands |

The `deploy` job deploys to the runner itself, which is the honest scope of this
project: it proves the stack starts and answers. A hosted run needs a push; the
local results in [testing.md](testing.md) are what this repository has measured.

### Rollback

```bash
git checkout <previous commit or tag>
docker compose up --build -d
docker compose exec api alembic current
```

If the schema changed, `docker compose exec api alembic downgrade -1` before
starting the older image. The full runbook is in
[deployment-comparison.md](deployment-comparison.md).

### What a production deployment would still need

TLS in front of the API, secrets from a secret manager instead of `.env`,
a real SMS/push provider (`NotificationSender` is one class with a `send`
method), a scheduled settlement feed instead of an admin upload, backup
retention, and a decision about the breaker being per process. None of that is
implemented here; see [limitations.md](limitations.md).
