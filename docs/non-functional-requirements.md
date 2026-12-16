# Non-Functional Requirements — Phase 2 results

Measured on 16 December 2026. Environment: Windows, Python 3.14.8, local
virtual environment, SQLite unit test suite. Commands:

```bash
python -m pytest tests --ignore=tests/integration --cov=paylink --cov-fail-under=70
python -m pytest tests -k hard_case_ --ignore=tests/integration -v
```

The Compose stack (API + PostgreSQL + three mock billers) was also started
and checked end to end on `http://127.0.0.1:8000` in this repository, and one
payment through the ElectroCo mock was verified. The hosted GitHub Actions run
has not been executed yet (no push).

| ID | Quality | Measurable target | Result | Status |
|---|---|---|---|---|
| **NFR-1** | Correctness | Zero duplicate charges and zero negative wallet balances in duplicate-request and concurrent-payment scenarios | 1 duplicate case: 2 requests with the same key gave 1 payment, 1 biller call and 1 charge. 1 concurrency case: 2 parallel holds of 60.00 on a 100.00 wallet gave 1 hold and 1 rejection; held 60.00, available 40.00. Duplicate charges: 0. Negative balance: 0. Minimum available balance seen: 40.00 EGP. | **Measured: pass** (unit tests) |
| **NFR-2** | Performance | Sustain 100 payments per second for 60 seconds against the mock billers | Not measured. No load-test script or run exists in the repository. Offered/processed counts, latency and completion rate are not yet recorded. | **Not measured** |
| **NFR-3** | Resilience | An outage at one biller does not prevent payments to a healthy second biller | Not measured. No test stops one mock biller and pays through another. Code structure isolates billers (one adapter per biller key; a biller error maps to that payment's outcome), but there is no test number for this scenario. | **Not measured** |
| **NFR-4** | Modifiability | Adding a biller changes only Biller Integration and configuration; existing payment behavior remains unchanged | Hard case 8 adds a new GasCo biller with one adapter class and one config entry (plus its registry line inside Biller Integration). Payment, wallet and fee code did not change. ElectroCo v2 changed 6 files: `biller_integration/adapters.py`, `biller_integration/mocks/electroco.py`, `biller_integration/registry.py`, `config/billers.yaml`, `docker-compose.yml`, `tests/test_biller_mocks.py`. No changed file in payment, wallet, fee or notification modules. Regression: 104 tests pass (re-run after the event-bus change). | **Measured: pass** (unit tests and changed-file list) |
| **NFR-5** | Auditability | 100% of money movements have an audit record with who, when and why | A scripted wallet run made 7 ledger movements: top-up, hold, capture, hold, release, refund and agent commission. Audit rows for those wallets: 7. Missing audit rows: 0 of 7. Every row has an actor, a reason and a time. Unit tests also check the top-up audit row and the payment history audit list. | **Measured: pass** (7 of 7 movements) |
| **NFR-6** | Testability | At least 70% line coverage on domain logic, measured in CI | Local run after the event-bus change: 104 unit tests pass. Total package coverage 88.10% (2345 statements, 279 missed) against the CI gate of 70%. Domain-scoped coverage (services, rules, engine, state machine, fraud chain, idempotency, re-query, settlement, event bus, outbox, worker, audit, money, adapter contracts and adapters): 89% (1362 statements, 155 missed). | **Measured: pass** (local run; hosted CI not run) |

## Evidence per requirement

### NFR-1 — Correctness

- `tests/test_payment_flow.py::test_hard_case_1_same_key_twice_is_one_charge`:
  two requests with the same key and data return one reference; the stub
  biller is called once; there is one payment row; wallet total is 397.50
  after one 100.00 payment with a 2.50 fee.
- `tests/test_wallet.py::test_hard_case_4_parallel_holds_never_overdraw`:
  two threads hold 60.00 at the same time on a wallet with 100.00. Outcomes
  are `["held", "rejected"]`; final held is 60.00 and available is 40.00
  (never below zero). The test uses `BEGIN IMMEDIATE` on SQLite; PostgreSQL
  uses `SELECT ... FOR UPDATE` in the same service code.
- `tests/test_api.py::test_repeated_key_returns_the_first_result_and_new_data_is_409`
  checks the same rule through HTTP: same key returns the first result, a
  changed payload returns HTTP 409.
- `tests/integration/test_postgres.py` covers migrations and readiness on
  PostgreSQL. That job runs in CI; the hosted run is pending.

### NFR-2 — Performance

Target: 100 payments per second for 60 seconds against the mock billers
(about 6,000 payments), with offered/processed counts, latency and completion
rate. This is not implemented and not measured. A load test needs a
repeatable script (concurrent clients, separate wallets or top-up fixtures,
mock billers, outcome and latency output). Do not claim this target until it
runs.

### NFR-3 — Resilience

Target: with one mock biller unavailable, payments to a healthy second biller
still complete. No such test exists yet. A plan: stop `mock-aquaco` (or point
its URL at a closed port), send one payment to AquaCo and one to ElectroCo,
and report both outcomes. The AquaCo payment should become `Unknown` (timeout)
or an error outcome for that payment only; the ElectroCo payment should
complete. This is open work.

### NFR-4 — Modifiability

- `tests/test_hard_case_8.py::test_hard_case_8_new_biller_needs_only_an_adapter_and_config`
  writes a new GasCo adapter, adds one config entry, builds the factory and
  completes a 40.00 payment through the existing payment, wallet and fee
  modules. Wallet total moves from 200.00 to 160.00; the default fee in
  `/config/fees.yaml` is 0.00. Changed code for the new biller: the adapter
  class, its builder line in `biller_integration/registry.py`, and the config
  entry. No change in `payment_processing`, `accounts_wallet` or
  `fees_commissions`.
- ElectroCo v2 is recorded in `docs/electroco-v2.md`. Changed files:
  `src/paylink/modules/biller_integration/adapters.py`,
  `src/paylink/modules/biller_integration/mocks/electroco.py`,
  `src/paylink/modules/biller_integration/registry.py`,
  `config/billers.yaml`, `docker-compose.yml`, `tests/test_biller_mocks.py`.
  Tests: `test_electroco_v2_signing_and_piaster_conversion`,
  `test_electroco_v2_rejects_missing_signing_secret`.
- Regression result for both changes: the full local suite of 104 tests
  passes.

### NFR-5 — Auditability

The check ran the wallet service through all six movement types:

| Movement | Count | Audit row |
|---|---|---|
| top-up | 1 | yes |
| hold | 2 | yes (2) |
| capture | 1 | yes |
| release | 1 | yes |
| refund | 1 | yes |
| agent commission | 1 | yes |
| **Total** | **7** | **7 (missing 0)** |

Actors seen: `customer`, `support`, `system`. Every row had a reason and a
time. Unit tests: `test_money_movement_writes_an_audit_record` and
`test_payment_endpoint_completes_and_moves_the_ledger` (history includes
`Payment completed`). The Compose run earlier also showed audit rows for
hold, capture and completion on a real PostgreSQL database.

### NFR-6 — Testability

- Local command: `pytest tests --ignore=tests/integration --cov=paylink --cov-fail-under=70 --cov-report=term`
  -> `104 passed`, `Total coverage: 88.10%`, gate 70% reached.
- Hard-case run: `pytest tests -k hard_case_ --ignore=tests/integration -v`
  -> `10 passed` (8 hard cases, with extra supporting tests matching the
  `hard_case` name filter).
- Domain-scoped coverage was measured with `coverage report --include=...`
  over the service, rule, event and worker files: 1362 statements, 155 missed,
  89%.
- The same coverage gate is in the `unit-tests` job of
  `.github/workflows/ci.yml`. Hosted CI has not run yet.

## Open items

1. NFR-2: build and run the load test (100 payments/s for 60 s) and record
   the real numbers.
2. NFR-3: add and run the one-biller-outage scenario.
3. Run the GitHub Actions workflow on a push and record the hosted coverage
   and test results.
