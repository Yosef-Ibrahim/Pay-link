# PayLink

PayLink is a bill-payment and digital-wallet backend project now entering Phase 2. The repository has the FastAPI/PostgreSQL foundation, a shared 16-table schema migration, initial Biller Catalog APIs, and provider adapter interfaces; the complete payment system is still under development.

Wallet and payment processing, notifications, and reconciliation remain Phase 2 work.

## Quick start

The easiest way to run the API, PostgreSQL, and three mock billers together is Docker Compose.

### 1. Install the prerequisites

* Install Git: https://git-scm.com/download/win
* Install Docker Desktop: https://docs.docker.com/desktop/setup/install/windows-install/
* Start Docker Desktop and wait until its engine is running.

### 2. Download the project

After the Phase 1 implementation has been merged into the GitHub `main` branch, open PowerShell and run:

```powershell
git clone [https://github.com/Yosef-Ibrahim/Pay-link.git](https://github.com/Yosef-Ibrahim/Pay-link.git)
Set-Location Pay-link
```

If you are testing a feature branch instead, clone that branch by adding `--branch <branch-name>` to the `git clone` command.

### 3. Start PayLink

Set these variables in the current PowerShell session. Use a unique local development password; it must match the credentials of any existing `postgres_data` volume. The password is URL-encoded for the SQLAlchemy URL and is not stored in the repository:

```powershell
$env:POSTGRES_DB = "paylink"
$env:POSTGRES_USER = "paylink"
$securePassword = Read-Host -AsSecureString "Local development PostgreSQL password"
$env:POSTGRES_PASSWORD = (New-Object System.Net.NetworkCredential("", $securePassword)).Password
$adminToken = Read-Host -AsSecureString "Local development catalog administrator token"
$env:PAYLINK_ADMIN_TOKEN = (New-Object System.Net.NetworkCredential("", $adminToken)).Password
$electrocoSecret = Read-Host -AsSecureString "Local ElectroCo v2 signing secret"
$env:ELECTROCO_V2_SIGNING_SECRET = (New-Object System.Net.NetworkCredential("", $electrocoSecret)).Password
$dbUser = [uri]::EscapeDataString($env:POSTGRES_USER)
$dbPassword = [uri]::EscapeDataString($env:POSTGRES_PASSWORD)
$env:DATABASE_URL = "postgresql+psycopg://${dbUser}:${dbPassword}@db:5432/$($env:POSTGRES_DB)"
docker compose up --build -d
```

`PAYLINK_ADMIN_TOKEN` protects the catalog administration routes. It is
optional for starting the API, but the write routes return `503` until it is
configured. `ELECTROCO_V2_SIGNING_SECRET` enables signed ElectroCo v2 mock
requests. Supply local-only values; do not commit them.

The first run builds the API and mock-biller images, starts PostgreSQL and all
three mock billers, waits for healthy dependencies, applies Alembic migrations,
and starts FastAPI. Mock-biller ports are internal to the Compose network.
When startup finishes, open:

* API health: http://localhost:8000/health
* API and database readiness: http://localhost:8000/ready
* Interactive API documentation: http://localhost:8000/docs

Expected health response:
```json
{"status":"ok"}
```

Expected readiness response:
```json
{"status":"ready","database":"ok"}
```

To stop the services, run:
```powershell
docker compose down
```

PostgreSQL data is kept in a named Docker volume. This deletes the local database and all its data; do not run it unless that is intended:
```powershell
docker compose down --volumes
```

Compose requires `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, and `DATABASE_URL` from the shell environment. Credentials are not hardcoded in Docker configuration; use local-only credentials and never commit them.

## Run without Docker (Windows)

Use this option only if you have Python 3.12 or newer and a PostgreSQL server installed and running.

### 1. Install the prerequisites

* Install Python 3.12 or newer: https://www.python.org/downloads/windows/
* Install PostgreSQL: https://www.postgresql.org/download/windows/
* During PostgreSQL setup, remember the local administrator password.

### 2. Create the local development database

Open `psql` or the PostgreSQL SQL tool as an administrator and run:

```sql
CREATE USER paylink WITH PASSWORD '<choose-a-local-password>';
CREATE DATABASE paylink OWNER paylink;
```

Choose a unique local password; do not commit it or use a production credential.

### 3. Create a virtual environment and install dependencies

From the repository root in PowerShell:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

### 4. Configure the database and start FastAPI

```powershell
$securePassword = Read-Host -AsSecureString "Local development PostgreSQL password"
$dbPassword = [uri]::EscapeDataString((New-Object System.Net.NetworkCredential("", $securePassword)).Password)
$env:DATABASE_URL = "postgresql+psycopg://paylink:${dbPassword}@localhost:5432/paylink"
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\uvicorn.exe paylink.main:app --app-dir src --reload
```

Use the same health and API documentation links from the Docker instructions.

## Tests and code quality

Tests do not require a running PostgreSQL server: database checks use an isolated SQLite engine or mocks, and the migration-cycle test uses a temporary SQLite database.

```powershell
.\.venv\Scripts\python.exe -m pytest tests --ignore=tests\integration --cov=paylink --cov-report=term-missing
.\.venv\Scripts\ruff.exe check .
.\.venv\Scripts\ruff.exe format --check .
```

PostgreSQL integration tests are separate and require a dedicated disposable database named `paylink_test`. Set both variables to the same PostgreSQL URL before running them; replace the placeholders with local test-only credentials and do not commit them:

```powershell
$env:TEST_DATABASE_URL = "postgresql+psycopg://<test-user>:<test-password>@localhost:5432/paylink_test"
$env:DATABASE_URL = $env:TEST_DATABASE_URL
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\alembic.exe history
.\.venv\Scripts\alembic.exe current
.\.venv\Scripts\python.exe -m pytest tests\integration -v
```

Integration tests skip when `TEST_DATABASE_URL` is unset and fail closed unless both URLs match and target `paylink_test`. They may downgrade only that dedicated database; never point them at production or shared data.

The GitHub Actions workflow in `.github/workflows/ci.yml` runs code quality, unit tests with coverage reporting, PostgreSQL integration tests using a PostgreSQL 16 service, and an API Docker image build.

## Project structure

```text
Pay-link/
├── .github/
│   └── workflows/
│       └── ci.yml
├── docs/
│   ├── architecture.md
│   ├── design/
│   │   ├── architecture.mmd
│   │   ├── completed-payment-refund-sequence.mmd
│   │   ├── database-er.mmd
│   │   ├── domain-classes.mmd
│   │   ├── failed-payment-refund-sequence.mmd
│   │   ├── pay-bill-sequence.mmd
│   │   ├── payment-state.mmd
│   │   └── use-cases.mmd
│   ├── PayLink-Phase1-Requirements-Design.pdf
│   ├── non-functional-requirements.md
│   ├── prompt-log.md
│   └── requirements.md
├── PHASE1_FINAL_AUDIT_REPORT.md
├── plan.md
├── migrations/
│   ├── versions/
│   │   ├── 0001_phase1_baseline.py
│   │   └── 0002_phase2_schema.py
│   ├── env.py
│   └── script.py.mako
├── src/
│   └── paylink/
│       ├── modules/
│       │   ├── accounts_wallet/
│       │   ├── biller_catalog/
│       │   ├── biller_integration/
│       │   ├── fees_commissions/
│       │   ├── notifications/
│       │   └── payment_processing/
│       ├── database.py
│       └── main.py
├── tests/
│   ├── test_database.py
│   ├── test_health.py
│   ├── test_migrations.py
│   └── integration/
│       ├── conftest.py
│       └── test_postgres.py
├── .dockerignore
├── .gitignore
├── alembic.ini
├── Dockerfile
├── docker-compose.yml
├── pyproject.toml
├── requirements.txt
└── requirements-dev.txt
```

## What the main parts do

### FastAPI application
* `src/paylink/main.py` creates the FastAPI app and exposes `GET /health` and `GET /ready`.
* `/health` confirms that the API process is running. It does not depend on PostgreSQL.
* `/ready` checks PostgreSQL and returns HTTP 503 if the database is unavailable.
* FastAPI generates the interactive API documentation at `/docs`.

### Database and migrations

- `src/paylink/database.py` configures the SQLAlchemy engine and shared model base, and provides the readiness check.
- `alembic.ini` and `migrations/` configure Alembic database migrations.
- `0001_phase1_baseline.py` preserves the empty Phase 1 starting revision.
- `0002_phase2_schema.py` adds the shared Phase 2 schema for the 16 entities in the ER diagram.
- Add future schema changes as reviewed migrations; do not edit an already-applied migration.

### Planned application modules

The folders under `src/paylink/modules/` define the modular-monolith boundaries:

- `accounts_wallet`: customers, wallets, ledger, holds, and top-ups.
- `biller_catalog`: billers, services, and required inquiry fields.
- `payment_processing`: payment orchestration, state changes, and idempotency.
- `biller_integration`: protocol adapters for ElectroCo, AquaCo, and TopUpNet.
- `fees_commissions`: service fees, promotions, and agent commissions.
- `notifications`: SMS, push, email, and delivery retries.

The Biller Catalog has initial persisted CRUD/read APIs and the Biller
Integration package has the common adapter contract, Factory, and ElectroCo,
AquaCo, and TopUpNet protocol adapters, plus three Compose mock services.
Payment orchestration and callback delivery remain in progress.
These are early Phase 2 implementations, not the complete business system.
See [docs/architecture.md](docs/architecture.md) and
[docs/design/architecture.mmd](docs/design/architecture.mmd) for the selected
hexagonal modular-monolith design, its dependency rule, layers, module
responsibilities, and implementation limits.

### Requirements and design

- `docs/requirements.md` contains the problem summary, stakeholders, 28 prioritized Given/When/Then user stories, business rules, and questions for the team to resolve. [`docs/non-functional-requirements.md`](docs/non-functional-requirements.md) contains the supplied PDF's six NFRs copied without changing their targets or measurement wording, plus a separate assessment.
- The requirements document records confirmed decisions including inclusive UTC promotion boundaries, one globally active promotion, and account-scoped idempotency with a SHA-256 request hash and HTTP 409 on payload mismatch.
- `docs/design/*.mmd` contains editable Mermaid source for the use-case, domain-class, pay-bill and failed-payment sequences, completed-payment refund request, payment state, database ER, and architecture diagrams. These are source files, not exported images.
- `plan.md` maps Phase 2 milestones, team workstreams, acceptance criteria, and unresolved decisions from `steps.pdf` and the official student brief.
- [`docs/design/architecture.mmd`](docs/design/architecture.mmd) is the editable hexagonal modular-monolith architecture diagram.
- `docs/PayLink-Phase1-Requirements-Design.pdf` was replaced with the PDF supplied by the user and validated as a 17-page PDF. Course upload remains outstanding.
- `docs/prompt-log.md` records historical model names as not recorded where there is no evidence, includes the model/tool inventory reported by the user, and records the current task. Historical model mapping and claimed first-answer corrections still need team verification.

### Phase 1 submission status

The `phase-1` tag, passing CI for the final submission commit, instructor and TA access, branch protection, and successful course-page upload were Phase 1 submission checks. Confirm any remaining course submission requirements separately.

### Docker, CI, and tests

- `Dockerfile` builds the FastAPI application image.
- `docker-compose.yml` starts the API and PostgreSQL for local development.
- `requirements-dev.txt` lists runtime and development/test dependencies.
- `requirements.txt` contains runtime dependencies only and is used in the API
  container; development tools are installed only in the test/CI environment.
- `pyproject.toml` configures the Python package, pytest, coverage, and Ruff.
- `tests/test_health.py` tests the health and readiness endpoints;
  `tests/test_biller_catalog.py` and `tests/test_biller_integration.py` cover
  catalog behavior and provider protocol mapping.
- `tests/test_database.py` tests database-check success and failure; `tests/test_migrations.py` exercises the Phase 2 migration cycle on temporary SQLite.
- `tests/integration/` contains PostgreSQL-only integration tests. They have not yet been executed against a PostgreSQL server; see the PostgreSQL section in `PHASE1_FINAL_AUDIT_REPORT.md`.
- `.github/workflows/ci.yml` defines separate quality, unit, PostgreSQL integration, and Docker-build jobs. Pushes to all branches now trigger the workflow; pull requests targeting `main` and manual dispatch are also configured. Hosted run #29 passed all four jobs on this branch.
- `PHASE1_FINAL_AUDIT_REPORT.md` is the consolidated audit, testing record, evidence checklist, and remaining-task report.

## Database migrations

After adding SQLAlchemy models under `src/paylink/`, create and review a migration:
```powershell
.\.venv\Scripts\alembic.exe revision --autogenerate -m "describe the schema change"
```

Apply migrations locally with:
```powershell
.\.venv\Scripts\alembic.exe upgrade head
```

The Docker image applies migrations before starting the API.

## Team workflow

1. Create or choose a GitHub issue for the task.
2. Create a feature branch from the latest `main`.
3. Implement a focused change and add tests/documentation.
4. Run tests and lint locally.
5. Push the feature branch and open a pull request linked to the issue.
6. Ask a teammate to review the pull request; merge only after required checks pass.

## Phase 1 checklist

### 1. Repository setup
- [x] Create/verify a private GitHub repository.
- [ ] Add the instructor and TAs (verify in GitHub repository settings).
- [ ] Protect `main` and require pull-request reviews and passing CI checks before merging.
- [x] Create issues for requirements, design, Docker, CI, and the prompt log.
- [x] Work on a feature branch and merge through a pull request.

### 2. Application setup
- [x] Choose FastAPI and fix it as the framework choice for the rest of the project.
- [x] Create the FastAPI application skeleton with `/health` and `/ready` endpoints.
- [x] Add relational database and migration scaffolding (PostgreSQL, SQLAlchemy, Alembic).
- [x] Add Ruff linter and formatter configuration.
- [x] Add pytest/API test tooling and health endpoint tests.
- [x] Create package boundaries for the six required modules (`accounts_wallet`, `biller_catalog`, `payment_processing`, `biller_integration`, `fees_commissions`, `notifications`).

### 3. Requirements pack
- [x] Create `docs/requirements.md` summarizing the PayLink problem and main stakeholders.
- [x] Document 28 prioritized (`Must`, `Should`, `Could`) user stories with `Given/When/Then` acceptance criteria covering all brief `Must` items.
- [x] Define at least 6 measurable non-functional requirements in `docs/non-functional-requirements.md`.
- [x] Document and resolve all ambiguity questions and team decisions.
- [x] Export the consolidated requirements and design report to `docs/PayLink-Phase1-Requirements-Design.pdf`.
- [ ] Measure the six NFRs or obtain written instructor confirmation of Phase 1 measurement scope; do not treat targets or plans as results.

### 4. Design pack
- [x] Create `docs/design/` with editable Mermaid sources (`use-cases.mmd`, `domain-classes.mmd`, `pay-bill-sequence.mmd`, `failed-payment-refund-sequence.mmd`, `completed-payment-refund-sequence.mmd`, `payment-state.mmd`, `database-er.mmd`, and `architecture.mmd`).
- [x] Document the hexagonal modular-monolith architecture in `docs/architecture.md`.
- [x] Align diagrams with settlement/reconciliation, attempts, idempotency (`HTTP 409`), required inputs, agent float funding, and completed-payment support refunds.
- [x] Parse and render every Mermaid source in GitHub preview and the consolidated Phase 1 PDF.
- [x] Record documented incorrect AI diagram outputs and corrections in `docs/prompt-log.md`.

### 5. Docker foundation
- [x] `Dockerfile` builds the Python 3.12 slim image and runs `alembic upgrade head` before starting Uvicorn.
- [x] `docker-compose.yml` defines `api` and PostgreSQL 16 `db` services with healthchecks and named `postgres_data` volume.
- [x] Credentials are supplied via shell environment variables (not hardcoded) and `.env*` files are excluded via `.gitignore` and `.dockerignore`.

### 6. CI pipeline
- [x] Create `.github/workflows/ci.yml` covering quality (Ruff), unit tests with coverage, PostgreSQL integration tests, and Docker image build.
- [ ] Confirm the hosted GitHub Actions workflow is green on the final `main` commit before creating the `phase-1` tag.

### 7. AI prompt log
- [x] Create `docs/prompt-log.md` with dated entries, tool/model status, prompt/answer summaries, verdicts, and team-confirmed wrong-first-answer corrections.

### 8. Final Phase 1 verification
- [x] Verify clean-clone unit/API tests, Ruff lint/format checks, and local Docker Compose runtime.
- [x] Scan working-tree files to confirm no hardcoded passwords or secrets are committed.
- [ ] Merge the feature branch PR into `main` and confirm green CI on the final commit.
- [ ] Create and push the `phase-1` tag on the final submission commit.
- [ ] Upload `docs/PayLink-Phase1-Requirements-Design.pdf` to the course page.

## Historical validation records

* **2026-11-24 (Docker runtime):** Local Docker Compose verification passed on the foundation branch—`api` and PostgreSQL 16 containers built and became healthy, Alembic applied `0001_phase1_baseline`, `/health` and `/ready` returned HTTP 200, and database state persisted across container restart.
* **2026-11-24 (Clean clone & CI run #29):** Clean-clone unit tests (10 passed, 100% coverage on 29 Phase 1 statements) and Ruff checks passed; hosted CI workflow passed all four jobs (quality, unit tests, PostgreSQL integration, Docker image build) on the feature branch prior to final documentation updates. These records serve as historical evidence and do not replace CI verification on the final `main` commit.

## Project brief

See `PayLink Year Work Project - Student Brief.pdf` for the full assignment requirements.
