# Non-Functional Requirements — Phase 2 results

Measured on 16 December 2026 for the performance and resilience results.
Environment: Windows, Python 3.14.8, local virtual environment, SQLite unit test
suite. The test and coverage figures (NFR-4, NFR-6) were re-measured on
18 December 2026 on Linux with Python 3.12.16 against the current suite; NFR-6
records the command and the exact numbers. Commands:

```bash
python -m pytest tests --ignore=tests/integration --cov=paylink --cov-fail-under=70
python -m pytest tests -k hard_case_ --ignore=tests/integration -v
```

The Compose stack (API + PostgreSQL + three mock billers + three workers,
including `worker-requery`) was also started and checked end to end on
`http://127.0.0.1:8000` in this repository. NFR-2 and NFR-3 were measured
against this running Compose stack on 16 December 2026. The workflow now also
contains a `main` deploy job with a local Compose start, readiness and seeded
catalog checks and a rollback procedure step; the hosted GitHub Actions run
from this working tree has not been executed yet (no push).

| ID | Quality | Measurable target | Result | Status |
|---|---|---|---|---|
| **NFR-1** | Correctness | Zero duplicate charges and zero negative wallet balances in duplicate-request and concurrent-payment scenarios | 1 duplicate case: 2 requests with the same key gave 1 payment, 1 biller call and 1 charge. 1 concurrency case: 2 parallel holds of 60.00 on a 100.00 wallet gave 1 hold and 1 rejection; held 60.00, available 40.00. Duplicate charges: 0. Negative balance: 0. Minimum available balance seen: 40.00 EGP. | **Measured: pass** (unit tests) |
| **NFR-2** | Performance | Sustain 100 payments per second for 60 seconds against the mock billers | Baseline with 1 API worker: 49.16 payments/s (6,000 of 6,000 completed, 0 failed). Tuned Compose run with 4 Uvicorn API workers: 6,000 requests offered at 100/s for 60 s -> 6,000 of 6,000 completed, 0 failed; 5,987 inside the 60 s window; total 60.126 s; 99.79 payments/s (99.78/s in the window); latency p50 139.3 ms, p95 264.9 ms, p99 352.6 ms, max 569.4 ms. Headroom run at 120 offered/s for 60 s: 7,200 of 7,200 completed, 0 failed; 7,187 inside the 60 s window; total 60.111 s; 119.78 payments/s; latency p50 90.3 ms, p95 209.3 ms, p99 391.1 ms, max 986.1 ms. Both tuned runs used fresh basic customers with 5 payments of 5.00 EGP each and a 100-worker client pool. Sampled wallets ended at 12.50 EGP with 0.00 held. | **Measured: pass** (119.78 payments/s sustained at 120 offered/s; 0 failures) |
| **NFR-3** | Resilience | An outage at one biller does not prevent payments to a healthy second biller | Stopped `mock-aquaco` and sent one AquaCo payment and five ElectroCo payments. AquaCo payment returned HTTP 201 in state `unknown` in 4.138 s with reason "Biller response could not be read"; its wallet kept 100.00 EGP held (total 500.00, available 400.00). All 5 of 5 ElectroCo payments completed in 0.062-0.068 s; wallet ended at 117.50 EGP, held 0.00. `mock-aquaco` restarted and became healthy. | **Measured: pass** (5 of 5 healthy-biller payments completed) |
| **NFR-4** | Modifiability | Adding a biller changes only Biller Integration and configuration; existing payment behavior remains unchanged | Hard case 8 adds a new GasCo biller with one adapter class and one config entry (plus its registry line inside Biller Integration). Payment, wallet and fee code did not change. ElectroCo v2 changed 7 files: `biller_integration/adapters.py`, `biller_integration/mocks/electroco.py`, `biller_integration/registry.py`, `config/billers.yaml` (v2 is the default), `docker-compose.yml`, `tests/conftest.py` (test signing secret), `tests/test_biller_mocks.py`. No changed file in payment, wallet, fee or notification modules. Regression: 253 unit tests pass (18 December 2026). | **Measured: pass** (unit tests and changed-file list) |
| **NFR-5** | Auditability | 100% of money movements have an audit record with who, when and why | A scripted wallet run made 7 ledger movements: top-up, hold, capture, hold, release, refund and agent commission. Audit rows for those wallets: 7. Missing audit rows: 0 of 7. Every row has an actor, a reason and a time. Unit tests also check the top-up audit row and the payment history audit list. | **Measured: pass** (7 of 7 movements) |
| **NFR-6** | Testability | At least 70% line coverage on domain logic, measured in CI | Local run (18 December 2026): **253 unit tests pass, 0 failed**. Total package coverage **92.04%** (4416 of 4798 statements covered, 382 missed) against the CI gate of 70%. The hard-case filter selects **10 passing tests** (the 8 hard cases plus two supporting tests in `test_hard_case_8.py`). | **Measured: pass** (local run; hosted CI not run) |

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

Target: 100 payments per second for 60 seconds against the mock billers.
Measured on 16 December 2026 against the running Compose stack (api, db,
mock-electroco and workers) on the local Windows machine.

Setup: fresh basic customers with 50.00 EGP wallets. Each customer makes 5
payments of 5.00 EGP (fee 2.50 EGP) to stay inside the velocity rule (5
payments per 60 s) and the daily limit (5,000 EGP). Load: requests offered
at a fixed rate for 60 seconds from a 100-worker Python `httpx` client
pool. Every request has a unique idempotency key and uses an active
ElectroCo service.

Baseline (1 API worker):
- 1,200 customers, 6,000 requests offered at 100/s: 6,000 of 6,000
  completed (HTTP 201, state `completed`), 0 failed. 3,042 completed inside
  the 60 s window. Total run 122.043 s; 49.16 payments/s over the whole
  run; 50.70/s in the 60 s window. Latency p50 1,578.5 ms, p95 4,908.3 ms,
  p99 7,038.1 ms, max 15,495.1 ms.
- Spot check of the first load wallet: total 12.50 EGP, held 0.00,
  available 12.50 (50.00 minus 5 x 7.50).

Tuning: `docker-compose.yml` now starts the API with `--workers 4` (four
Uvicorn worker processes in the `api` container, instead of one). The
database connection pool and the other services were not changed.

Tuned run at the target rate:
- 1,200 fresh customers, 6,000 requests offered at 100/s for 60 s:
  6,000 returned 201 and completed; 0 failed. 5,987 completed inside the
  60 s window; the last 13 finished at 60.126 s. Throughput 99.79
  payments/s over the whole run (99.78/s in the 60 s window).
- Latency: p50 139.3 ms, p95 264.9 ms, p99 352.6 ms, max 569.4 ms.
- Spot check of the first load wallet: total 12.50 EGP, held 0.00,
  available 12.50.

Tuned run with headroom (120 offered/s for 60 s):
- 1,440 fresh customers, 7,200 requests offered at 120/s: 7,200 returned
  201 and completed; 0 failed. 7,187 completed inside the 60 s window;
  total run 60.111 s. Throughput 119.78 payments/s over the whole run
  (119.78/s in the 60 s window).
- Latency: p50 90.3 ms, p95 209.3 ms, p99 391.1 ms, max 986.1 ms.
- Spot check of the first load wallet: total 12.50 EGP, held 0.00,
  available 12.50.

Result: the target of 100 payments/s sustained for 60 s is met with four
API workers. The stack completed 6,000 of 6,000 payments at the 100/s offer
rate in 60.126 s (99.79/s including the short tail), and sustained 119.78
payments/s when offered 120/s, with zero failures in both runs.

### NFR-3 — Resilience

Scenario on 16 December 2026: stop `mock-aquaco`, then pay one AquaCo bill
(100.00 EGP, fee 0.00 under the December promotion) and five ElectroCo bills
(350.00 EGP then four at 5.00 EGP) through the API.

- AquaCo payment: HTTP 201, state `unknown`, reason "Biller response could
  not be read", elapsed 4.138 s. Wallet: total 500.00, held 100.00,
  available 400.00. The hold stayed in place because the biller did not
  answer.
- ElectroCo payments while AquaCo was down: 5 of 5 completed (HTTP 201,
  state `completed`), elapsed 0.062-0.068 s each. Wallet ended at 117.50 EGP,
  held 0.00.
- `mock-aquaco` restarted and its container became healthy again.

Result: the outage stayed on the AquaCo payment and did not stop payments to
ElectroCo.

### NFR-4 — Modifiability

- `tests/test_hard_case_8.py::test_hard_case_8_new_biller_needs_only_an_adapter_and_config`
  writes a new GasCo adapter, adds one config entry, builds the factory and
  completes a 40.00 payment through the existing payment, wallet and fee
  modules. Wallet total moves from 200.00 to 160.00; the default fee in
  `/config/fees.yaml` is 0.00. Changed code for the new biller: the adapter
  class, its builder line in `biller_integration/registry.py`, and the config
  entry. No change in `payment_processing`, `accounts_wallet` or
  `fees_commissions`.
- ElectroCo v2 is recorded in `docs/electroco-v2.md`, and v2 is now the
  configured default (`api_version: v2` in `config/billers.yaml`; setting
  `api_version: v1` falls back with no code change). Changed files:
  `src/paylink/modules/biller_integration/adapters.py`,
  `src/paylink/modules/biller_integration/mocks/electroco.py`,
  `src/paylink/modules/biller_integration/registry.py`,
  `config/billers.yaml`, `docker-compose.yml`, `tests/conftest.py`,
  `tests/test_biller_mocks.py`.
  Tests: `test_electroco_v2_signing_and_piaster_conversion`,
  `test_electroco_v2_rejects_missing_signing_secret`.
- Regression result for both changes: the full local suite of 253 unit tests
  passes (18 December 2026).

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
  -> `253 passed`, 1 warning, `TOTAL 4798 382 92%`.
- Exact coverage: 4416 of 4798 statements covered, 382 missed, **92.04%**
  (`--cov-report=json` reports `percent_covered: 92.03835`). The terminal
  summary prints `92%` because it rounds.
- Gate: `--cov-fail-under=70` in the command above and in the `unit-tests` job of
  `.github/workflows/ci.yml`; 92.04% passes it.
- Hard-case run: `pytest tests -k hard_case_ --ignore=tests/integration -v`
  -> `10 passed`, 243 deselected (the 8 hard cases plus two supporting tests in
  `test_hard_case_8.py`).
- Full run including the PostgreSQL suite, without `TEST_DATABASE_URL`:
  `253 passed, 7 skipped` (260 collected). The 7 skips are the integration
  tests, which need a database.
- Lint and format: `ruff check src tests migrations` passes and
  `ruff format --check src tests migrations` reports 103 files already
  formatted; that is what the `quality` job runs.
- Where the uncovered lines are: `worker.py` 67% (the loops and the signal
  handling), `demo.py` 98% (`tests/test_demo.py` runs every demo mode through
  `cli.main`),
  `biller_integration/adapters.py` 85% and the mocks 75-85% (protocol error
  branches the mocks never produce), `config.py` 83% (the loader's error
  branches). The domain rules (state machine, fraud chain, fee engine,
  idempotency, ledger arithmetic, settlement) are at or near 100%.
- The per-file table and the environment are in [`testing.md`](testing.md).
- Hosted CI has not run; the workflow is ready for a push.

## Open items

1. Run the GitHub Actions workflow on a push and record the hosted coverage
   and test results.
