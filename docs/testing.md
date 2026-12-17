# Testing

The suite is pytest. Unit and API tests run on an in-memory SQLite database and
need no server; a small PostgreSQL suite runs only when you point it at a
database.

## How the suite is organised

| Layer | Files | What it covers |
|---|---|---|
| Fixtures and helpers | `tests/conftest.py`, `tests/support.py`, `tests/integration/conftest.py` | A fresh in-memory database per test (`session`, `session_factory`), the loaded configuration, `console_api` (the real app with a private copy of `config/` in a temp folder and a SQLite override of the session dependency), and `support.fund_wallet` which adds a funding source before topping up |
| Domain rules | `tests/test_payment_state.py`, `test_fee_engine.py`, `test_fraud_chain.py`, `test_idempotency.py`, `test_wallet.py`, `test_funding.py`, `test_payment_flow.py` | The transition table, the fee rules and the promotion, the fraud chain, the idempotency rules, the ledger arithmetic, funding sources and the payment orchestration |
| Modules and adapters | `test_biller_catalog.py`, `test_biller_import.py`, `test_biller_integration.py`, `test_biller_mocks.py`, `test_resilience.py`, `test_requery.py`, `test_reconciliation.py`, `test_notifications.py`, `test_event_bus.py`, `test_migrations.py`, `test_database.py`, `test_health.py` | The catalog and the CSV importer, the three protocols and their mocks, retry/backoff/breaker, the re-query scheduler, settlement comparison, notification templates and retries, the outbox and the in-process bus, the migration chain, the database session, `/health` and `/ready` |
| HTTP and security | `test_api.py`, `test_customer_auth.py`, `test_security_hardening.py`, `test_admin_console.py`, `test_admin_config.py`, `test_admin_customers.py`, `test_console_persistence.py`, `test_cli.py` | The routes end to end through `TestClient`, JWT login and the own-records rule, signed callbacks and the guarded deletes, the console routes and the YAML they rewrite, the CLI |
| The discussion demos | `test_demo.py` | All five `demo` subcommands, run through `cli.main` against the app with a stub biller, so a mode that stops at its first top-up fails here |
| Hard cases | `test_payment_flow.py` (1, 2, 3, 6), `test_wallet.py` (4), `test_notifications.py` (5), `test_reconciliation.py` (7), `test_hard_case_8.py` (8) | The eight cases from the brief, one test each, named `test_hard_case_<n>_…` |
| PostgreSQL | `tests/integration/test_postgres.py` | A real connection, `alembic upgrade head` / `downgrade` / re-upgrade on a disposable database, and readiness against PostgreSQL |

Every test that needs a funded wallet goes through
`tests/support.py::fund_wallet`, because a top-up without a funding source is
refused by design. That helper is the cheapest place to see the rule.

## Running each kind

```bash
# the unit and API suite, with the coverage gate CI enforces
python -m pytest tests --ignore=tests/integration --cov=paylink --cov-fail-under=70 --cov-report=term-missing

# the eight hard cases (10 tests match the name filter)
python -m pytest tests -k hard_case_ --ignore=tests/integration -v

# one file, one test
python -m pytest tests/test_funding.py -v
python -m pytest tests/test_payment_flow.py::test_hard_case_2_slow_biller_keeps_money_held -v

# lint and format, exactly as the quality job runs them
ruff check .
ruff format --check .

# the PostgreSQL suite (needs a database named paylink_test on localhost)
export TEST_DATABASE_URL='postgresql+psycopg://paylink_test@localhost:5432/paylink_test'
export DATABASE_URL="$TEST_DATABASE_URL"
alembic upgrade head
python -m pytest tests/integration -v
```

Without `TEST_DATABASE_URL` the integration tests **skip** (7 skips), they do not
fail. The conftest refuses to run them anywhere else: the URL must use the
`postgresql+psycopg` driver, the database must be named `paylink_test`, the host
must be local, and `DATABASE_URL` must equal it, so a run can never touch a
database that matters.

## The measured numbers

Measured in this repository on 18 December 2026, Linux, Python 3.12.16, the unit
and API suite on SQLite:

| Command | Result |
|---|---|
| `pytest tests --ignore=tests/integration --cov=paylink --cov-report=term` | **253 passed**, 0 failed, 1 warning (a Starlette deprecation notice about `httpx` in `TestClient`) |
| same, coverage | **92.04 %**: 4416 of 4798 statements covered, **382 missed** (the `--cov-report=term` line prints `92%` because it rounds) |
| `pytest tests` (including integration, no `TEST_DATABASE_URL`) | 253 passed, **7 skipped** (the PostgreSQL tests), 260 collected |
| `pytest tests -k hard_case_ --ignore=tests/integration` | **10 passed**, 243 deselected (the 8 hard cases plus two supporting tests in `test_hard_case_8.py`) |
| `ruff check src tests migrations` | all checks passed |
| `ruff format --check src tests migrations` | 103 files already formatted |

The coverage gate in `.github/workflows/ci.yml` is **70 %**
(`--cov-fail-under=70`), so the measured 92.04 % passes it with room.

### Where the coverage is

| Area | Statements | Missed | Coverage | Why the gaps |
|---|---|---|---|---|
| `worker.py` | 125 | 41 | 67 % | the two infinite loops and the signal handling are exercised only in small pieces |
| `demo.py` | 167 | 3 | 98 % | `test_demo.py` runs all five modes against the app; the three missed lines are the guards for a misconfigured run (a biller with no service in the catalog, `demo breaker` with the biller still up) |
| `biller_integration/adapters.py` | 215 | 33 | 85 % | protocol error branches (a body of the wrong shape, a bad status word) that the mocks never produce |
| `biller_integration/mocks/*` | 277 | 51 | 75–85 % | the mock failure switches and delay paths |
| `config.py` | 116 | 20 | 83 % | the error branches for a missing folder, a bad YAML file, a duplicated section |
| `accounts_wallet/api.py` | 312 | 15 | 95 % | a few 403/404 branches |
| everything else | all other files | | 88–100 % | the domain rules, the state machine, the fraud chain, the fee engine, the ledger, idempotency and the payment orchestration are at or near 100 % |

Per-module highlights: `payment_processing` (states 100 %, fraud 100 %,
idempotency 100 %, settlement 98 %, service 93 %, api 93 %, requery 98 %),
`accounts_wallet` (models 100 %, service 100 %, provider 95 %, funding 89 %,
api 95 %), `fees_commissions` (engine 95 %, rules 88 %),
`biller_integration` (contracts, errors, factory, registry 100 %, callbacks 90 %,
resilience 99 %), `reconciliation` (service 97 %, api 91 %), `notifications`
(service 91 %), shared (`money` 100 %, `models` 100 %, `main` 100 %, `deps` 100 %,
`runtime` 98 %, `outbox` 97 %, `events` 95 %, `config_api` 91 %).

## How the hard cases are exercised

| Case | Test | What it proves |
|---|---|---|
| 1, duplicate request | `test_payment_flow.py::test_hard_case_1_same_key_twice_is_one_charge` | the same key twice gives one reference, one adapter call, one payment row, and the wallet moves once (500.00 → 397.50 for a 100.00 bill with a 2.50 fee) |
| 2, slow biller | `test_payment_flow.py::test_hard_case_2_slow_biller_keeps_money_held` | an `unknown` outcome leaves 102.50 held and 397.50 available, and publishes `PaymentUnknown` |
| 3, refusal | `test_payment_flow.py::test_hard_case_3_refusal_releases_the_hold` | a refusal ends in `refunded`, the wallet is back to 500.00 with 0.00 held, and `PaymentFailed` carries the biller's reason |
| 4, parallel holds | `test_wallet.py::test_hard_case_4_parallel_holds_never_overdraw` | two threads hold 60.00 on a 100.00 wallet: one holds, one is refused, `held` is 60.00, `available` 40.00, never negative |
| 5, SMS provider down | `test_notifications.py::test_hard_case_5_sms_down_never_stops_the_payment` | a sender that always raises leaves the payment `completed`; the notification row ends `undelivered` after the configured retries |
| 6, duplicate callback | `test_payment_flow.py::test_hard_case_6_duplicate_callback_completes_once` | an `accepted` biller leaves the payment `sent_to_biller` with 102.50 held; the first callback completes it, the second changes nothing |
| 7, settlement disagreement | `test_reconciliation.py::test_hard_case_7_file_paid_vs_paylink_failed_is_flagged` | a file that says paid for a payment PayLink has as failed produces a difference and leaves the payment and the ledger alone |
| 8, a new biller | `test_hard_case_8.py::test_hard_case_8_new_biller_needs_only_an_adapter_and_config` | a GasCo adapter plus one config entry completes a payment through the unchanged payment, wallet and fee code; two more tests in the same file check the factory's clear error and that the runtime builds one adapter per configured biller |

The other behaviours the brief asks about have their own tests rather than a
hard-case name: the velocity block and the daily limits in
`test_payment_flow.py`, the 409 on a reused key in `test_idempotency.py`, the
breaker's open/half-open/close cycle in `test_resilience.py`, the re-query
offsets in `test_requery.py`, and the own-records rule in
`test_customer_auth.py`.

## What the suite does not cover

- **Nothing runs the Docker stack.** The Compose path, the containers and the
  deploy job are verified by the CI workflow, not by pytest. The NFR-2 and NFR-3
  performance and resilience numbers in
  [non-functional-requirements.md](non-functional-requirements.md) came from a
  manual Compose run on 16 December 2026, not from a test.
- **The PostgreSQL suite needs a database.** It is skipped here and runs in the
  `postgres-integration` CI job.
- **The console has no browser tests.** `frontend/` is exercised only through the
  API routes it calls.
- **The demonstration scripts run against a stub biller.** `test_demo.py` runs
  every mode through `cli.main` against the app, but the biller behind them is a
  stub in the test, not a container: the modes are proven to complete, not to
  print the exact numbers a live ElectroCo container would produce.
