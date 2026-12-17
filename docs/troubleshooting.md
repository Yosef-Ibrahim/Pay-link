# Troubleshooting

The failures people actually hit, in the order they usually hit them. Each one
names the symptom, the cause, and the fix.

## Starting up

| Symptom | Cause | Fix |
|---|---|---|
| `RuntimeError: DATABASE_URL must be set before starting PayLink.` | `paylink/database.py` reads `DATABASE_URL` at import time, and Alembic's `env.py` reads it too | `export DATABASE_URL=postgresql+psycopg://user:pass@host:5432/dbname` in the same shell that runs `uvicorn` or `alembic` |
| `ValueError: ElectroCo v2 requires a request-signing secret` | `config/billers.yaml` says `api_version: v2` and `ELECTROCO_V2_SIGNING_SECRET` is empty | set the secret, or set `api_version: v1` in `config/billers.yaml` |
| `ImportError: cannot import name 'UTC' from 'datetime'` (or `StrEnum`) when importing the package | Python older than 3.11 | use Python 3.12+, which is what `pyproject.toml` and CI require |
| `docker compose up` stops with `Set POSTGRES_DB` / `Set DATABASE_URL` | the Compose file uses `${VAR:?}` for the required values and `.env` is missing or incomplete | `cp .env.example .env` and fill in the values |
| The `api` container is unhealthy, `db` is fine | `DATABASE_URL` points at `localhost` instead of the `db` service, or the password does not match `POSTGRES_PASSWORD` | use `@db:5432` inside Compose; keep `.env`'s `DATABASE_URL` and `POSTGRES_*` consistent |
| `Bind for 0.0.0.0:8000 failed: port is already allocated` | something else holds port 8000 | stop it, or change the published port in `docker-compose.yml` |
| `alembic.util.exc.CommandError: Can't locate revision` or a failure inside `0005_seed_catalog` | the database was created by a different history, or `--sql` (offline) mode was used: `0005` reads the database to decide whether to seed | run `alembic upgrade head` against a live database; for a broken history, `alembic stamp` the revision you actually have |
| `Target database is not up to date` from Alembic | migrations were added after the database was created | `alembic upgrade head` |
| `RuntimeError: Configuration folder '…' does not exist` | `PAYLINK_CONFIG_DIR` points at the wrong place | unset it (the default is the `config/` folder next to `src/`) or point it at a real folder |
| `ConfigError: Configuration section 'fees' is defined twice` | two YAML files in the folder define the same top-level section | keep one section per file |
| `GET /billers` returns `[]` | the schema exists but the seed migration never ran (for example the tables were created with `Base.metadata.create_all` instead of Alembic) | `alembic upgrade head`; check with `alembic current` (it should be `0007_funding_sources`) |

## Reaching the API

| Symptom | Cause | Fix |
|---|---|---|
| The console says "Cannot reach the PayLink API. Is the app running on this address?" | the page was opened from disk, or the API is not on that host/port | open the console from the API itself: <http://localhost:8000/> |
| Every admin call is **503** and the console cannot get in | `PAYLINK_ADMIN_TOKEN` is not set in the API's environment; the guard refuses rather than opening up | set it and restart the API |
| Every customer call is **503** "Customer authentication is not configured" | `PAYLINK_JWT_SECRET` is not set | set it (32+ random bytes) and restart |
| **401** with the right-looking token | the token is for another API instance, or the secret changed since it was issued | log in again; the token lives 30 minutes |
| The console shows "Token rejected" | the token is not the value of `PAYLINK_ADMIN_TOKEN` | paste it again; check for a trailing space |
| **401** "A customer may only reach their own records" is actually **403** | you are using a customer token on someone else's record | use that customer's token, or the admin token |
| **403** "This route answers the signed-in customer, not the administrator" | `GET /auth/me` with the admin token | call it with a customer token |
| A customer token stops working after 30 minutes | that is `auth.access_token_ttl_minutes` | log in again; there is no refresh token |

## Paying

| Symptom | Cause | Fix |
|---|---|---|
| **400** "A top-up must come from a funding source" | the top-up body has no `funding_source_id` | `POST /funding-sources` for that owner, then send its id |
| **402** "Top-up declined" | the sandbox last four digits are `0002`, or the amount is more than the source still has | use another last four, or a smaller amount; the source's `available` is `opening_balance − funded_total` |
| **502** "The funding provider failed" | the sandbox last four digits are `0003` | use another last four |
| **409** "Idempotency key was already used with different data" | the same key with a different body | use a new key for a new request; a retry must send the same body |
| **422** "Missing required inputs: meter_number" | the service requires that field | send `customer_inputs` with every `required_inputs` field of the service |
| **404** "Service is not available" | the service or its biller is switched off, or the id is wrong | `GET /billers` for an active service id; switch the biller back on in the console if that was the intent |
| **409** "The payer has no wallet yet" when a customer pays for the first time | the customer has no wallet, and the payment flow does not create one | `POST /wallets` for that customer, then pay again; no payment row was written |
| The payment is **`rejected`** with "Insufficient funds" | the wallet cannot cover `amount + fee` | top up the wallet |
| The payment is **`rejected`** with "Velocity rule" | more than 5 payments in 60 s from that customer | wait out the 10-minute block, or raise `fraud.velocity` in Settings |
| The payment is **`rejected`** with "Daily limit … would be exceeded" | the customer's level has a lower daily ceiling | verify the customer (30,000) or raise the limit in Settings |
| The payment is **`unknown`** | the biller did not answer within 10 s, the connection failed, or the breaker was open | this is a designed outcome: the money stays held, `worker-requery` asks again at 1, 5 and 15 minutes, and a callback can resolve it. Check `docker compose logs mock-electroco` and the `payment_attempts` rows in the console |
| Every payment goes `unknown` and the log says "Circuit open for …" | the breaker opened after 3 consecutive biller failures | fix the biller, then wait `open_seconds` (20 s); one successful probe closes it |
| Every payment goes `unknown` and the mock logs show no request | `ELECTROCO_BASE_URL` (or the other `*_BASE_URL`) points nowhere, or the mock is not running | set the URL to the mock's address and restart the API |
| A callback answers **401** | the signature does not match: the canonical string is `biller_key\nreference\nstatus\nmessage` exactly, and the secret must be the one named by `callback_secret_env` | sign with the same secret; keep `message` empty when there is none |
| A callback answers **503** | the biller has no callback secret configured | set `ELECTROCO_CALLBACK_SIGNING_SECRET` (or the matching variable) |
| A callback answers **404** | no payment has that `(biller_reference, biller_key)`; a biller that never returned a reference cannot be called back | check `payments.biller_reference` for that payment |
| A callback answers **422** | the `status` word is not one of `paid`, `completed`, `success`, `failed`, `refused`, `rejected`, `unknown`, `processing` | send one of those words |

## Notifications, reconciliation, reports

| Symptom | Cause | Fix |
|---|---|---|
| `notifications` stays empty after a completed payment | `worker-notifications` is not running, or the payment produced no event | `docker compose ps`, `docker compose logs worker-notifications`; check `event_outbox` has the row and `event_deliveries` does not |
| A notification row is `undelivered` with `retry_count = 3` | the sender raised four times, or there is no sender for that channel (a channel configured in `notifications.yaml` with no sender class) | the local senders only log; a real provider is one class with a `send` method |
| Nothing is written to the console's notification log although the log line shows `[sms] to …` | the sender wrote to the log; the row is written by the worker, not by the API | start the worker |
| `POST /admin/reconciliation/runs` answers **422** | a settlement line is not `reference,status` | fix the file; a header line `reference,status` is skipped, blank lines are ignored |
| A reconciliation run reports `differences_found` and a payment did not change | by design: a final state is never rewritten | a human decides; the item is in `reconciliation_items` |
| `GET /admin/reports/daily` shows zero for "today" although payments exist | the report day is a **UTC** day | pass `?date=YYYY-MM-DD` in UTC, or look at the previous UTC day |
| The console's Overview is empty | same UTC day rule, and the console defaults to today | pick the date in the date field |

## The workers

| Symptom | Cause | Fix |
|---|---|---|
| `Consumer notifications failed on event N …; it stays pending` repeats forever | the handler raises every time; there is no dead-letter queue | fix the cause (usually a missing template key or a sender that always raises); the row is retried on every poll |
| `Re-query tick failed; it will retry on the next poll` | the pass raised, usually a biller adapter that could not be built (missing `ELECTROCO_V2_SIGNING_SECRET` in the worker's environment) | give the re-query worker the same biller variables as the API |
| Unknown payments are never re-queried | `worker-requery` is not running, or the payment's first attempt was not `unknown` | start it; check `payment_attempts` for a row with result `unknown` |
| A payment sits in `funds_held` with the money held | the process died between the hold and the send; the worker releases it once the first re-query offset has passed | nothing if `worker-requery` is running; otherwise start it, or release the hold by hand |
| A worker starts and exits immediately | a `choices` error in the argument, or the database is unreachable | the consumer must be one of `notifications`, `reconciliation`, `requery`; check `DATABASE_URL` |

## Tests and tooling

| Symptom | Cause | Fix |
|---|---|---|
| `ImportError … datetime.UTC` while collecting tests | Python 3.10 or older | run the suite on 3.12+ |
| 7 tests skip | `TEST_DATABASE_URL` is unset: that is the PostgreSQL suite | set it (and `DATABASE_URL` to the same value) if you want them to run |
| `Integration tests may only target the dedicated paylink_test database` | the URL names another database, another host, or another driver | use `postgresql+psycopg://…@localhost:5432/paylink_test` |
| `ruff check .` fails on a line inside `.venv/` | ruff was pointed at the whole tree, including a virtualenv | run `ruff check src tests migrations` (that is what CI does) |
| `coverage` shows 92 % but the CI gate is 70 % | the terminal rounds 92.04 % down | nothing to do; the gate passes |

## A wallet balance looks wrong

Balances are derived, so the answer is always in the ledger. Open the wallet in
the console (Wallets → the wallet) and read the entries:

- `available` is low but `total` is fine: there are open **holds**, i.e. payments
  in `funds_held`, `sent_to_biller` or `unknown`. Each one is listed with its
  amount and when it opened.
- `total` dropped by more than a bill: a payment was **captured** (that is the
  debit) and its fee is part of the captured amount.
- A `top_up` with no matching `funding_debit`: `GET /admin/funding/reconciliation`
  reports it as `unfunded_credits`, which only a direct `WalletService.top_up`
  call can cause.
- Two entries of the same amount, one negative-looking: that is a hold and its
  release, or a hold and its capture; the sign is the `entry_type`, the amount is
  always positive.
