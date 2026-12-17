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
| F1 | `/config` folder with every number (fees, limits, timeouts, retries, thresholds, commissions, biller descriptions) | done |
| F2 | Config loader `paylink/config.py` (no number in code) | done |
| F3 | Shared event bus `paylink/events.py` (Observer) | done |
| F4 | ORM models for the 16 tables + migration `0003` (blocked_until, biller_key, biller_reference, notification body) | done |
| F5 | Test fixtures: in-memory session, config, catalog seed | done |

## P1 Accounts & Wallet + Fees

| # | Task | Status |
|---|---|---|
| P1-1 | Fee engine with Strategy: fixed, percentage+minimum, tiered (TDD feature 1) | done |
| P1-2 | Promotion (one biller, inclusive UTC window) and 40% agent commission | done |
| P1-3 | Ledger-only wallet: top-up, hold, capture, release, refund, commission | done |
| P1-4 | Hard case 4: parallel holds, one succeeds, balance never negative | done |
| P1-5 | Verification levels and daily limits from config | done |
| P1-6 | Audit record for every money movement | done |
| P1-7 | New fee rule = config value or one new rule class | done |

## P2 Biller Catalog + Integration

| # | Task | Status |
|---|---|---|
| P2-1 | Catalog CRUD + required inputs (already merged) | done |
| P2-2 | Adapter per biller + Factory built from config | done |
| P2-3 | 3 mock servers in Compose (already merged) | done |
| P2-4 | Live timeout from config, callback endpoint with duplicate handling | done |
| P2-5 | Hard case 3: AquaCo refusal -> Failed, hold released, SMS with reason | done |
| P2-6 | Hard case 8: new biller = one adapter + config only | done |
| P2-7 | ElectroCo v2 changed files listed in `docs/electroco-v2.md` | done |

## P3 Payment Processing + Fraud

| # | Task | Status |
|---|---|---|
| P3-1 | State machine with explicit transition table (TDD feature 2) | done |
| P3-2 | Test proves no transition outside the table | done |
| P3-3 | Fraud chain: single limit, daily limit, velocity, blocked account | done |
| P3-4 | Idempotency: same key = one charge, different data = 409 | done |
| P3-5 | Hard case 1: duplicate request returns the first result | done |
| P3-6 | Hard case 2: 12 s biller answer -> Unknown, funds held, customer told | done |
| P3-7 | Re-query Unknown after 1, 5, 15 minutes | done |
| P3-8 | Hard case 6: duplicate TopUpNet callback completes once, second ignored and logged | done |
| P3-9 | Payment API: create, read, history | done |

## P4 Notifications + Reconciliation + DevOps

| # | Task | Status |
|---|---|---|
| P4-1 | Observer + event bus wiring, templates from config | done |
| P4-2 | Retry 3 times then `undelivered` (TDD feature 3) | done |
| P4-3 | Hard case 5: SMS failure never stops the payment | done |
| P4-4 | Reconciliation run over a settlement file | done |
| P4-5 | Hard case 7: file says Paid, PayLink says Failed -> flagged | done |
| P4-6 | CI green with coverage gate above 70% | done (workflow updated; hosted run needs a push) |
| P4-7 | Deploy, health check, rollback documented; cloud comparison (1 page) | done |
| P4-8 | README starts the system in two commands | done |

## Docs and close-out

| # | Task | Status |
|---|---|---|
| D1 | 3 ADRs in `docs/adr/` | done |
| D2 | `docs/patterns.md`: problem, code before, final code, folder | done |
| D3 | All 8 hard cases green in one pipeline run | done (local run) |
| D4 | `final` tag | done |

## Cleanup baseline

Recorded on branch `cleanup` at commit `97af271` (16 December 2026):

| Check | Baseline result |
|---|---|
| Unit tests (`pytest tests --ignore=tests/integration --cov=paylink --cov-fail-under=70`) | 104 passed |
| Coverage | 88.10% (2345 statements, 279 missed; gate 70%) |
| Hard-case tests (`pytest tests -k hard_case_ --ignore=tests/integration`) | 10 passed (8 hard cases plus 2 extra matching tests) |
| Linter (`ruff check .`) | clean |
| Formatter (`ruff format --check .`) | clean (94 files) |
| Type checker | not configured (no mypy or pyright in the project) |
| `docker compose up -d --no-build` | 7 containers up: api, db, 3 mock billers, 2 workers; api and db healthy |
| `GET /health` | `{"status":"ok"}` |
| `GET /ready` | `{"status":"ready","database":"ok"}` |
| Folder tree | recorded before cleanup; must stay identical |

## Cleanup results

Final quality pass on branch `cleanup` (16 December 2026):

| Check | Baseline | After cleanup |
|---|---|---|
| Unit tests | 104 passed | 125 passed |
| Coverage | 88.10% | 92.73% (2339 statements, 170 missed; gate 70%) |
| Hard-case tests | 10 passed | 10 passed (8 hard cases plus 2 extra matching tests) |
| Ruff check and format | clean | clean |
| Folder tree | baseline recorded | identical to baseline |
| Compose stack | 7 containers, health and ready ok | 7 containers, health and ready ok |

What changed:

- Fixed weak tests: the percentage fee test now checks half-up rounding at
  1.005 (it only checked the minimum before); `pytest.raises` replaces
  try/except blocks; notification helper returns only the payment.
- Added tests inside existing test files for invalid money amounts, customer
  verification and block routes, wallet route errors, catalog update errors,
  adapter error mapping, duplicate notification skip, settlement unknown
  status, agent commission, biller error, requery error, and worker handler
  setup.
- Refactors: removed unused `EventBus.subscribers`, `Config.text` and an
  unused reconciliation logger; restored `BillerCatalog.get` after the
  reconciliation-route test caught its use; deduplicated the ElectroCo v2
  result mapping and outcome aliases; extracted the biller call from
  `PaymentService.create`; moved worker imports to module level; simplified
  the wallet owner type; used `PaymentOutcome` value for the requery constant.
- Deleted `plan.md` and `PHASE1_FINAL_AUDIT_REPORT.md`: unreferenced stale
  planning/audit files superseded by PROGRESS.md and docs/.
- Suite ran 3 times without variation (125 passed each time).
- Fresh clone check: `git clone`, `cp .env.example .env`,
  `docker compose up --build -d` started all 7 containers and `/health` and
  `/ready` returned ok. Type checker: not configured in the project.

## Log

- Start: read `prompt.md`, `README.md`, `docs/requirements.md`, brief hard cases, existing Phase 2 code (catalog, adapters, mocks, factory).
- `d646044` config + shared models, events, audit, migration 0003. Why: no number in code, one shared base for all modules.
- `2dbfb5c` -> `d85d0aa` TDD feature 1 (fee engine): test failed with `ModuleNotFoundError`, then green. Wallet service with ledger-only balance.
- `91c802e` -> `49122fd` TDD feature 2 (state machine + fraud chain): test failed on missing modules, then green. Each state change goes through the table.
- `4e5a60e` -> `bb4934f` payment orchestration, re-query, notifications, reconciliation. Hard cases 1, 2, 3, 5, 6, 7 covered. Bug found by the velocity test: the new payment counted itself in its own window; fixed by excluding the payment id.
- `b36da39` HTTP API: accounts, wallet, payments, callbacks, refunds, inquiries, reconciliation. Admin guard moved to `paylink/auth.py`.
- Hard case 8: adapter registry (`biller_integration/registry.py`); a new biller is an adapter class + a registry line + a config entry.
- Docs: 3 ADRs, `docs/patterns.md`, `docs/deployment-comparison.md`, `docs/electroco-v2.md`, README two-command start, `.env.example`, Dockerfile copies `/config`, CI coverage gate 70% and a hard-cases job.
- Event-bus evolution: PostgreSQL transactional outbox (`event_outbox`, `event_deliveries`) and `reconciliation_watches`, migration `0004_event_bus`, `OutboxPublisher`, `worker-notifications` and `worker-reconciliation` containers in Compose, ADR 0005 updated.
- Verify: local pytest 104 passed, coverage 88.10% (gate 70), 10 hard-case tests pass, Ruff clean, `docker compose --env-file .env.example config --quiet` ok. Migration cycle test passes on SQLite; the PostgreSQL integration job runs in CI.
- Compose verify (16 Dec): api, db, 3 mocks, worker-notifications and worker-reconciliation all up; migration `0004_event_bus` applied on PostgreSQL. Paid 350.00 through ElectroCo -> `event_outbox` PaymentCompleted -> worker-notifications delivered sms and push rows. Stopped mock-aquaco -> payment became Unknown -> worker-reconciliation created a waiting `reconciliation_watches` row. Both workers recorded `event_deliveries`.

## Gap closure pass (17 December 2026)

Addressed the Phase 2 gap report items on top of `main`:

- CI: added `deploy` job on pushes to `main` (Compose start, `/health` +
  `/ready` wait, seeded `/billers` smoke check, rollback procedure on failure);
  `docker-build` now builds all five component images.
- FR-13: `worker-requery` container runs `RequeryService.run_due()` with
  `OutboxPublisher`; registered as `requery` consumer of `paylink.worker`.
- Fresh start catalog: migration `0005_seed_catalog` seeds ElectroCo, AquaCo,
  TopUpNet with services and required inputs (deterministic UUIDs, safe
  downgrade).
- FR-17: `POST /admin/agents`, `GET /admin/agents/{agent_id}`.
- FR-24: `GET /admin/config`, `PATCH /admin/config/fees`,
  `PATCH /admin/config/limits` validate, write YAML atomically and audit;
  fingerprint config cache + runtime rebuild; `./config` bind mount on API.
- FR-28: `GET /admin/reports/daily` (payments by state, fees earned,
  commissions paid, failures per biller).
- FR-25: audit entries for biller/service admin changes and reconciliation
  runs; ledger responses include `created_at` and `description`.
- ElectroCo v2 is the configured default; `tests/conftest.py` sets the test
  signing secret; docs updated.
- Mocks: ElectroCo/AquaCo delay and forced-failure env controls; TopUpNet
  asynchronous callback with delay and failure env controls.
- Per-component Dockerfiles (`Dockerfile.worker`, `Dockerfile.mock-electroco`,
  `Dockerfile.mock-aquaco`, `Dockerfile.mock-topupnet`) and Compose updates.
- Idempotency records are stored right after payment creation so rejected
  payments replay the original result and concurrent unique-key conflicts
  return the stored result or 409.
- CLI client: `python -m paylink.cli` (`health`, `ready`, `billers`, `inquire`,
  `pay`, `payment`, `daily-report`).
- Docs: updated README, architecture, requirements (Q-07 auth actual
  implementation, Q-08 CI/deploy, Q-09 optional email), non-functional results,
  ElectroCo v2, deployment comparison; added `docs/quality-analysis.md`.

Verification (local): 142 unit tests pass, coverage 91.41% (gate 70%),
10 hard-case tests pass, Ruff lint and format clean, Compose and CI YAML parse
(no Docker CLI on this machine to run `docker compose config`). Hosted CI and
the `main` deploy job need a push and have not been run from this working tree.

## Discussion additions (17 December 2026)

Three features for the individual discussion, on top of the console and the
security hardening pass:

| # | Feature | Where |
|---|---|---|
| A1 | Customer authentication: PBKDF2 password on the customer, `POST /customers` and `POST /auth/login` return a 30-minute JWT, `current_principal` resolves the caller, every customer-facing route is scoped to its own records; the admin token keeps full access | `src/paylink/auth.py`, `modules/accounts_wallet/api.py`, `modules/payment_processing/api.py`, migration `0006_customer_auth` |
| A2 | Idempotency keys: the key is scoped to the customer, the request hash and the first response are stored, a repeat replays that response, a changed body is a 409 | `modules/payment_processing/idempotency.py`, `service.py` |
| A3 | Biller resilience: bounded retry with exponential backoff and jitter, a per-biller circuit breaker (closed/open/half open), retryable failures documented in code and in `docs/authentication-idempotency-resilience.md` | `modules/biller_integration/resilience.py`, `config/resilience.yaml`, `payment_retry_safe` in `config/billers.yaml` |

Verification: 224 unit tests pass (181 before, 43 new), coverage 91.81 %, Ruff
lint and format clean, and the three behaviours were exercised against a running
app (uvicorn + the ElectroCo mock, SQLite database):

- customer A reading customer B's wallet -> 403, no credential -> 401, admin -> 200;
- the same payment posted twice with one key -> identical response, one payment
  row, one hold and one capture;
- the mock biller killed -> three payments each retried twice (~450-660 ms) then
  the breaker opened, the next payment failed fast in 17 ms, and after the
  20-second cool-down one probe closed the breaker again (31 ms, completed);
- the mock killed one second into a request -> that payment ended `Unknown` with
  its 12.50 EGP hold still in place for the re-query worker.

Existing tests were updated only where the new authentication forced it: they
now authenticate with the admin token (the same token the console uses), and the
OpenAPI route list and the Alembic head assertion name the two new routes and
migration `0006_customer_auth`.

## Funding sources (17 December 2026, late)

The last gap in the money story: a top-up used to credit the wallet without
taking the money from anywhere.

| # | Feature | Where |
|---|---|---|
| F-1 | Funding source: a mock card or mock bank account owned by the customer or the agent, added through the API and from the console, removable, with an opening balance the provider reports | `modules/accounts_wallet/models.py` (`funding_sources`), `api.py`, migration `0007_funding_sources` |
| F-2 | Mock provider with three outcomes: approved, declined (issuer, or more than the source holds), failed (provider unreachable). Sandbox last four digits `0002` and `0003`; the opening balance and the top-up limits are in `config/funding.yaml` | `modules/accounts_wallet/provider.py` |
| F-3 | Every top-up goes through a source: no source -> 400 and nothing credited; decline -> 402 and no ledger row; failure -> 502 and no ledger row; approval -> one `funding_debit` on the source and one `top_up` credit on the wallet, joined by the `funding_transactions` row | `modules/accounts_wallet/funding.py`, `api.py` |
| F-4 | The same `Idempotency-Key` replays the first funding transaction instead of charging the source twice; a different amount under the same key is a 409 | `funding.py` |
| F-5 | Reconciliation of the two sides (`GET /admin/funding/reconciliation`) and a Funding screen in the console with the add, charge and remove actions | `funding.py`, `admin_console.py`, `frontend/assets/views/funding.js` |
| F-6 | `python -m paylink.cli demo funding`: refusal, decline, failure, success and the retried success, one command | `paylink/demo.py` |

Verification: 242 unit tests pass (224 before, 18 new in `tests/test_funding.py`),
coverage 88.82 %, Ruff lint and format clean, and the flow was exercised against
a running app (uvicorn on SQLite, migrations applied with `alembic upgrade head`)
with the same command the guide gives.

Existing tests were updated only where the new rule forced it: the wallet
helpers that used to top up directly now add a mock card and name it, the
OpenAPI route list names the four new routes, the Alembic head assertion names
`0007_funding_sources`, and one resilience count now looks at wallet-side ledger
rows only.
