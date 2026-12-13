
# PayLink

PayLink is a bill-payment and digital-wallet backend project now entering Phase 2. The repository has the FastAPI/PostgreSQL foundation, a shared 16-table schema migration, initial Biller Catalog APIs, and provider adapter interfaces; the complete payment system is still under development.

Wallet and payment processing, running mock-biller services, notifications, and reconciliation remain Phase 2 work.

## Quick start

The easiest way to run the API, PostgreSQL, and three mock billers together is Docker Compose.

### 1. Install the prerequisites

- Install Git: [https://git-scm.com/download/win](https://git-scm.com/download/win)
- Install Docker Desktop: [https://docs.docker.com/desktop/setup/install/windows-install/](https://docs.docker.com/desktop/setup/install/windows-install/)
- Start Docker Desktop and wait until its engine is running.

### 2. Download the project

After the Phase 1 implementation has been merged into the GitHub `main` branch, open PowerShell and run:

```powershell
git clone https://github.com/Yosef-Ibrahim/Pay-link.git
Set-Location Pay-link
```

If you are testing a feature branch instead, clone that branch by adding `--branch <branch-name>` to the `git clone` command.

### 3. Start PayLink

Set these variables in the current PowerShell session. Use a unique local
development password; it must match the credentials of any existing
`postgres_data` volume. The password is URL-encoded for the SQLAlchemy URL and
is not stored in the repository:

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

- API health: [http://localhost:8000/health](http://localhost:8000/health)
- API and database readiness: [http://localhost:8000/ready](http://localhost:8000/ready)
- Interactive API documentation: [http://localhost:8000/docs](http://localhost:8000/docs)

Expected health response:

```json
{"status":"ok"}
```

Expected readiness response:

```json
{"status":"ready","database":"ok"}
```

To stop the services, press `Ctrl+C`, then run:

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

- Install Python 3.12 or newer: [https://www.python.org/downloads/windows/](https://www.python.org/downloads/windows/)
- Install PostgreSQL: [https://www.postgresql.org/download/windows/](https://www.postgresql.org/download/windows/)
- During PostgreSQL setup, remember the local administrator password.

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

PostgreSQL integration tests are separate and require a dedicated disposable
database named `paylink_test`. Set both variables to the same PostgreSQL URL
before running them; replace the placeholders with local test-only credentials
and do not commit them:

```powershell
$env:TEST_DATABASE_URL = "postgresql+psycopg://<test-user>:<test-password>@localhost:5432/paylink_test"
$env:DATABASE_URL = $env:TEST_DATABASE_URL
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\alembic.exe history
.\.venv\Scripts\alembic.exe current
.\.venv\Scripts\python.exe -m pytest tests\integration -v
```

Integration tests skip when `TEST_DATABASE_URL` is unset and fail closed unless
both URLs match and target `paylink_test`. They may downgrade only that
dedicated database; never point them at production or shared data.

The GitHub Actions workflow in `.github/workflows/ci.yml` runs code quality,
unit tests with coverage reporting, PostgreSQL integration tests using a
PostgreSQL 16 service, and an API Docker image build.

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
│   │   ├── database-er.mmd
│   │   ├── domain-classes.mmd
│   │   ├── completed-payment-refund-sequence.mmd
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

- `src/paylink/main.py` creates the FastAPI app and exposes `GET /health` and `GET /ready`.
- `/health` confirms that the API process is running. It does not depend on PostgreSQL.
- `/ready` checks PostgreSQL and returns HTTP 503 if the database is unavailable.
- FastAPI generates the interactive API documentation at `/docs`.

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
AquaCo, and TopUpNet protocol adapters. Payment orchestration and the complete
mock-server stack remain in progress.
These are early Phase 2 implementations, not the complete business system.
See [docs/architecture.md](docs/architecture.md) and
[docs/design/architecture.mmd](docs/design/architecture.mmd) for the selected
hexagonal modular-monolith design, its dependency rule, layers, module
responsibilities, and implementation limits.

### Requirements and design

- `docs/requirements.md` contains the problem summary, stakeholders, 28 prioritized Given/When/Then user stories, business rules, and questions for the team to resolve. [`docs/non-functional-requirements.md`](docs/non-functional-requirements.md) contains the supplied PDF's six NFRs copied without changing their targets or measurement wording, plus a separate assessment.
- `docs/design/*.mmd` contains editable Mermaid source for the use-case, domain-class, pay-bill and failed-payment sequences, completed-payment refund request, payment state, database ER, and architecture diagrams. These are source files, not exported images.
- `plan.md` maps Phase 2 milestones, team workstreams, acceptance criteria, and unresolved decisions from `steps.pdf` and the official student brief.
- [`docs/design/architecture.mmd`](docs/design/architecture.mmd) is the editable hexagonal modular-monolith architecture diagram.
- `docs/PayLink-Phase1-Requirements-Design.pdf` was replaced with the PDF supplied by the user and validated as a 17-page PDF. Course upload remains outstanding.
- `docs/prompt-log.md` records historical model names as not recorded where there is no evidence, includes the model/tool inventory reported by the user, and records the current task. Historical model mapping and claimed first-answer corrections still need team verification.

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

The repository owners still need to configure protected `main`, required reviews/checks, and instructor/TA access in GitHub settings.

## Phase 1 checklist

This is the team's working checklist. Checked boxes mean the file/configuration exists in this project or the stated local check passed. Docker runtime, PostgreSQL integration, hosted CI, and GitHub settings remain unchecked until the team verifies them. Update these boxes as the work progresses.

### 1. Repository setup

- [ ] Create/verify a private GitHub repository.
- [ ] Add the instructor and TAs.
- [ ] Protect `main`.
- [ ] Require pull-request reviews before merging.
- [ ] Require the CI workflow to pass before merging in branch protection settings.
- [ ] Create issues for requirements, design, Docker, CI, and the prompt log. Existing closed issues #1 and #2 cover requirements and FastAPI setup; design, Docker, CI, and prompt-log issues still need creation. The available GitHub integration is read-only for issues and the browser is signed out.
- [X] Work on a feature branch and merge through a pull request.

### 2. Application setup

- [X] Choose FastAPI.
- [X] Fix FastAPI as the framework choice for the rest of the project.
- [X] Create the FastAPI application skeleton.
- [X] Add application health and database-readiness endpoints.
- [X] Add relational database and migration scaffolding (PostgreSQL, SQLAlchemy, Alembic).
- [X] Add Ruff linter and formatter configuration.
- [X] Add pytest/API test tooling and health endpoint tests.
- [X] Create package boundaries for the required modules:
  - [X] Accounts and Wallet
  - [X] Biller Catalog
  - [X] Payment Processing
  - [X] Biller Integration
  - [X] Fees and Commissions
  - [X] Notifications

> These module folders are boundaries only; their Phase 2 business behavior has not been implemented.

### 3. Requirements pack

- [X] Create `docs/requirements.md`.
- [X] Summarize the PayLink problem in our own words.
- [X] Identify the main stakeholders.
- [X] Convert at least 25 functional requirements into user stories (28 are documented).
- [X] Write acceptance criteria using Given/When/Then.
- [X] Assign Must, Should, and Could priorities.
- [X] Include the functional requirements marked Must in the brief.
- [X] Choose at least 6 measurable non-functional requirements.
- [X] Document ambiguity questions and initial decisions for team confirmation.
- [X] Record the documented AI clarifying questions and decisions in the requirements work.
- [X] Replace the invalid report with the supplied requirements/design PDF and verify it as a valid 17-page PDF.
- [X] Copy all six NFR targets, measurement methods, and stated status from the supplied PDF into `docs/non-functional-requirements.md` without changing their substantive wording.
- [ ] Measure the six NFRs or obtain written instructor confirmation of the expected Phase 1 measurement evidence; do not treat targets or plans as results.

### 4. Design pack

- [X] Create `docs/design/`.
- [X] Create the use-case diagram.
- [X] Create the domain class diagram.
- [X] Create the sequence diagram for "pay a bill".
- [X] Create the sequence diagram for "refund a failed payment".
- [X] Create the payment-state diagram for the transitions in the brief.
- [X] Create the database ER diagram.
- [X] Document the hexagonal modular-monolith architecture and add its editable diagram.
- [X] Use editable Mermaid source files instead of screenshots.
- [X] Align the class and ER diagrams with settlement/reconciliation, attempts, idempotency, required inputs, and completed-payment refund requests; document pay-bill timeout/re-query/callback behavior.
- [X] Add a separate sequence source for the support-reviewed refund request on a completed payment.
- [ ] Parse and render every Mermaid source; the diagrams have not yet been rendered by a Mermaid tool.
- [X] Record the documented incorrect AI diagram outputs and corrections in `docs/prompt-log.md` (team confirmation of their accuracy is still needed).

### 5. Docker foundation

**Runtime status: PASS (2026-11-24).** Docker Desktop CLI was resolved at
`C:\Users\Kareem Ahmed\AppData\Local\Programs\DockerDesktop\resources\bin\docker.exe`
because this shell's PATH did not resolve `docker`. Docker Engine, Compose,
image build, both services, PostgreSQL connectivity, migrations, restart
persistence, and API health/readiness were verified. See the Docker evidence
section in `PHASE1_FINAL_AUDIT_REPORT.md`.

| Requirement | Status | Implementation | Test | Actual result / evidence |
|---|---|---|---|---|
| Dockerfile builds application | PASS | Python 3.12 slim image installs runtime requirements, copies Alembic/migrations/source, starts migrations then Uvicorn | `docker compose up --build -d` | `Image pay-link-main-api Built`; exit code 0 |
| Compose defines API and relational database | PASS | `api` + PostgreSQL 16 `db`, API connects via Compose DNS on `db:5432`; API host port is 8000 | `docker compose ps` | Both services running; API publishes `0.0.0.0:8000->8000/tcp`, DB is internal |
| Services start successfully | PASS | Startup waits for DB health before API | `docker compose up --build -d`; `docker compose ps` | API and DB report `Up`; both health checks show `healthy` |
| Migrations run before API startup | PASS | Dockerfile command runs `alembic upgrade head` before Uvicorn | `docker compose logs --tail=200`; PostgreSQL query on `alembic_version` | Log shows upgrade to `0001_phase1`; database reports `version_num=0001_phase1` |
| Health endpoint | PASS | `/health` confirms API process | `curl.exe -i http://127.0.0.1:8000/health` | HTTP 200; `{"status":"ok"}` |
| Readiness and DB connectivity | PASS | `/ready` runs `SELECT 1` against PostgreSQL | `curl.exe -i http://127.0.0.1:8000/ready`; `docker exec ... psql ... SELECT 1` | HTTP 200; `{"status":"ready","database":"ok"}`; SQL returned `1` |
| Persistent database volume | PASS | PostgreSQL data stored in named `postgres_data` volume | Compose volume creation plus database restart and migration-state query | Named volume created; migration state remains after database restart |
| No credentials hardcoded in Docker configuration | PASS | Compose requires DB and URL variables from the shell; `.env*` is gitignored except an example | `docker compose config --quiet`; inspect Compose source; successful startup using process-scoped env vars | Config validates; credentials are not literals in `docker-compose.yml` |
| `.dockerignore` excludes local/test files | PASS | Excludes venvs, caches, coverage, tests/docs, and `.env*` | Docker build | Image build completed successfully |

### 6. CI pipeline

- [X] Create `.github/workflows/ci.yml`.
- [X] Configure the workflow for every branch push and pull requests targeting `main`.
- [X] Configure dependency installation.
- [X] Configure Ruff linting and formatting checks.
- [X] Configure automated API tests.
- [X] Configure coverage reporting.
- [X] Configure the Docker image build.
- [X] Confirm the hosted GitHub Actions workflow is green on this branch before creating the phase tag (run [#29](https://github.com/Yosef-Ibrahim/Pay-link/actions/runs/45501914736) passed all four jobs).

### 7. AI prompt log

- [X] Create `docs/prompt-log.md`.
- [X] Add at least 5 dated entries (fifteen are recorded; the team still needs to verify historical details).
- [X] Record the AI tool and model-recording status for every entry; historical model names without evidence remain "not recorded".
- [X] Include prompt summaries, answer summaries, and verdicts in all fifteen entries (team verification of historical accuracy remains).
- [ ] Confirm the two logged first-answer corrections are real and accurately describe the prompts, answers, and human corrections (PR #5 confirms a requirements revision, but not the original AI answer; the 2026-11-23 ER correction remains unverified).
- [X] Document the improved prompts and human corrections for the two logged corrections (team verification remains).
- [X] Record fixed AI suggestions and why in the prompt log (team verification remains).

### 8. Final Phase 1 verification

- [X] Clone `feature/docker-foundation` from GitHub into a clean temporary folder and run the unit/API tests (10 passed).
- [ ] Follow all setup commands in this README from that clean clone; Docker Compose could not be run because Docker CLI is unavailable in this environment.
- [X] Verify Docker Compose starts the application and database locally (see the runtime evidence above; clean-clone acceptance remains pending).
- [X] Verify the health endpoint returns a successful response in the automated API tests.
- [X] Verify the updated GitHub Actions pipeline passes on this branch (run #29 passed all four jobs).
- [X] Review every checklist item against the grading rubric; remaining blockers are left unchecked below and detailed in `PHASE1_FINAL_AUDIT_REPORT.md`.
- [X] Scan working-tree text files for likely credential and personal-data patterns; see the findings below.
- [ ] Confirm no passwords or personal data are committed; the working-tree scan does not cover the full branch history. Local credentials must be supplied through environment variables and author identifiers still need team review.
- [ ] Create and push the `phase-1` tag after all requirements are complete.
- [ ] Upload the requirements/design PDF report to the course page.

### Phase 1 acceptance criteria

- [ ] A teammate can clone the repository into a clean folder and start it with Docker Compose.
- [X] The application, database, and health endpoint have started successfully together in local Docker verification; repeat from a clean clone for acceptance.
- [X] An automated test runs locally and in CI for the current branch (unit and PostgreSQL CI jobs passed in run #29).
- [X] CI builds, lints, tests, reports coverage, and builds the image successfully on the current branch (run #29).
- [X] Requirements contain at least 25 prioritized stories.
- [X] At least 6 non-functional requirements are measurable.
- [X] The design pack contains all required editable diagrams.
- [ ] `main` is protected and pull requests are used with required reviews/checks.
- [ ] The prompt log contains at least 5 entries and 2 corrected wrong answers.
- [ ] The `phase-1` tag contains every required deliverable.

### Validation records and current evidence

- A prior Docker runtime verification passed: the API and PostgreSQL services built and became healthy; PostgreSQL, migrations, health/readiness endpoints, and named-volume persistence after a database restart were verified. Docker CLI is unavailable in the current environment, so this run was not repeated from the clean clone. See `PHASE1_FINAL_AUDIT_REPORT.md`.
- A clean GitHub clone of `feature/docker-foundation` was tested: 10 unit/API tests passed. This does not substitute for installing dependencies or running the README's Docker Compose startup steps from the clone.
- Earlier local SQLite smoke checks recorded `/health` returning `{"status":"ok"}` and `/ready` returning `{"status":"ready","database":"ok"}`. These remain separate from the later PostgreSQL-in-Docker verification.
- Current unit tests: 10 passed with 100% measured coverage of 29 Phase 1 statements on Python 3.12. Seven PostgreSQL integration tests were collected but skipped because no test database was available.
- Current Ruff lint and format checks passed.
- CI run #28 first exposed missing Compose variables; after adding CI-only values, run #29 passed all four jobs: quality, unit tests, PostgreSQL integration, and Docker image build.
- Alembic migration configuration was previously checked in offline SQL mode; migration cycle testing used SQLite, not PostgreSQL.
- 2026-11-24: Replaced the invalid PDF with the file supplied by the user and verified it as a 17-page PDF. Copied the six NFR targets, measurement methods, and statuses without changing substantive wording into `docs/non-functional-requirements.md`; payment-related measurements remain unrun.
- 2026-11-24: Scanned working-tree text files for likely credential and personal-data patterns. The prompt log contains author identifiers, and Docker Compose uses documented local-only development credentials; the full Git history has not been audited for secrets or personal data.
- 2026-11-24: Read-only GitHub review confirmed merged PR #5 (requirements revision) and PR #6 (Mermaid semicolon fix). Neither establishes the model names for the prompt-log entries; PR #6 is not counted as a wrong-first-answer example without evidence that the syntax error came from AI.
- The CI workflow passed all four hosted jobs on feature-branch run [#29](https://github.com/Yosef-Ibrahim/Pay-link/actions/runs/45501914736). Repository visibility and branch-protection settings remain unverified.

## Project brief

See [PayLink Year Work Project - Student Brief.pdf](<PayLink%20Year%20Work%20Project%20-%20Student%20Brief.pdf>) for the full assignment requirements.
