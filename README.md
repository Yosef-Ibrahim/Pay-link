# PayLink

PayLink is a bill-payment and digital-wallet backend project. The current Phase 1 version is a **project foundation**, not a working payment system: it provides a FastAPI application, health checks, PostgreSQL and Alembic scaffolding, Docker configuration, tests, CI configuration, requirements, and design diagrams.

Payment, wallet, biller, notification, and reconciliation business behavior is planned for Phase 2.

## Quick start

The easiest way to run the API and database together is Docker Compose.

### 1. Install the prerequisites

- Install Git: <https://git-scm.com/download/win>
- Install Docker Desktop: <https://docs.docker.com/desktop/setup/install/windows-install/>
- Start Docker Desktop and wait until its engine is running.

### 2. Download the project

After the Phase 1 implementation has been merged into the GitHub `main` branch, open PowerShell and run:

```powershell
git clone https://github.com/Yosef-Ibrahim/Pay-link.git
Set-Location Pay-link
```

If you are testing a feature branch instead, clone that branch by adding `--branch <branch-name>` to the `git clone` command.

### 3. Start PayLink

From the repository folder, run:

```powershell
docker compose up --build
```

The first run builds the API image, starts PostgreSQL, waits for the database to be healthy, applies Alembic migrations, and starts FastAPI. When startup finishes, open:

- API health: <http://localhost:8000/health>
- API and database readiness: <http://localhost:8000/ready>
- Interactive API documentation: <http://localhost:8000/docs>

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

PostgreSQL data is kept in a named Docker volume. To remove the local database and all its data, run:

```powershell
docker compose down --volumes
```

The database username and password in `docker-compose.yml` are development-only values for a local container. Do not use real or production credentials in source control.

## Run without Docker (Windows)

Use this option only if you have Python 3.12 or newer and a PostgreSQL server installed and running.

### 1. Install the prerequisites

- Install Python 3.12 or newer: <https://www.python.org/downloads/windows/>
- Install PostgreSQL: <https://www.postgresql.org/download/windows/>
- During PostgreSQL setup, remember the local administrator password.

### 2. Create the local development database

Open `psql` or the PostgreSQL SQL tool as an administrator and run:

```sql
CREATE USER paylink WITH PASSWORD 'paylink';
CREATE DATABASE paylink OWNER paylink;
```

These credentials are for local development only.

### 3. Create a virtual environment and install dependencies

From the repository root in PowerShell:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

### 4. Configure the database and start FastAPI

```powershell
$env:DATABASE_URL = "postgresql+psycopg://paylink:paylink@localhost:5432/paylink"
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\uvicorn.exe paylink.main:app --app-dir src --reload
```

Use the same health and API documentation links from the Docker instructions.

## Tests and code quality

The health endpoint tests do not require a running database. The readiness success/failure cases use a mocked database check.

```powershell
.\.venv\Scripts\python.exe -m pytest --cov=paylink --cov-report=term-missing
.\.venv\Scripts\ruff.exe check .
.\.venv\Scripts\ruff.exe format --check .
```

The GitHub Actions workflow in `.github/workflows/ci.yml` runs linting, formatting checks, tests with coverage, and a Docker image build on pushes and pull requests.

## Project structure

```text
Pay-link/
├── .github/
│   └── workflows/
│       └── ci.yml
├── docs/
│   ├── design/
│   │   ├── database-er.mmd
│   │   ├── domain-classes.mmd
│   │   ├── failed-payment-refund-sequence.mmd
│   │   ├── pay-bill-sequence.mmd
│   │   ├── payment-state.mmd
│   │   └── use-cases.mmd
│   ├── PayLink-Phase1-Requirements-Design.pdf
│   ├── prompt-log.md
│   └── requirements.md
├── migrations/
│   ├── versions/
│   │   └── 0001_phase1_baseline.py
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
│   └── test_health.py
├── .dockerignore
├── .gitignore
├── alembic.ini
├── Dockerfile
├── docker-compose.yml
├── pyproject.toml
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
- `0001_phase1_baseline.py` is an intentionally empty starting migration. The Phase 1 project has not created wallet/payment tables yet.
- Add future schema changes as reviewed migrations; do not edit an already-applied migration.

### Planned application modules

The folders under `src/paylink/modules/` define the required modular-monolith boundaries:

- `accounts_wallet`: customers, wallets, ledger, holds, and top-ups.
- `biller_catalog`: billers, services, and required inquiry fields.
- `payment_processing`: payment orchestration, state changes, and idempotency.
- `biller_integration`: protocol adapters for ElectroCo, AquaCo, and TopUpNet.
- `fees_commissions`: service fees, promotions, and agent commissions.
- `notifications`: SMS, push, email, and delivery retries.

These are currently **package boundaries only**. Business behavior will be added in Phase 2.

### Requirements and design

- `docs/requirements.md` contains the problem summary, stakeholders, 28 prioritized Given/When/Then user stories, six measurable non-functional requirements, business rules, and questions for the team to resolve.
- `docs/design/*.mmd` contains editable Mermaid source for the use-case, domain-class, payment and refund sequences, payment state, and database ER diagrams. These are source files, not exported images.
- `docs/PayLink-Phase1-Requirements-Design.pdf` is a local export of the requirements pack and Mermaid source appendices; it has not been uploaded for submission.
- `docs/prompt-log.md` contains six dated entries. Tool names are listed, but no per-entry model name was retained; the log explicitly marks models as not recorded rather than guessing. The two claimed first-answer corrections still need team verification.

### Docker, CI, and tests

- `Dockerfile` builds the FastAPI application image.
- `docker-compose.yml` starts the API and PostgreSQL for local development.
- `requirements-dev.txt` lists runtime and development/test dependencies.
- `pyproject.toml` configures the Python package, pytest, coverage, and Ruff.
- `tests/test_health.py` tests the health and readiness endpoints.
- `.github/workflows/ci.yml` defines automated checks for pushes and pull requests.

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

This is the team's working checklist. Checked boxes mean the file/configuration exists in this project or the stated local check passed. Docker runtime, hosted CI, and GitHub settings remain unchecked until the team verifies them. Update these boxes as the work progresses.

### 1. Repository setup

- [ ] Create/verify a private GitHub repository.
- [ ] Add the instructor and TAs.
- [ ] Protect `main`.
- [ ] Require pull-request reviews before merging.
- [ ] Require the CI workflow to pass before merging in branch protection settings.
- [ ] Create issues for requirements, design, Docker, CI, and the prompt log.
- [x] Work on a feature branch and merge through a pull request.

### 2. Application setup

- [x] Choose FastAPI.
- [x] Fix FastAPI as the framework choice for the rest of the project.
- [x] Create the FastAPI application skeleton.
- [x] Add application health and database-readiness endpoints.
- [x] Add relational database and migration scaffolding (PostgreSQL, SQLAlchemy, Alembic).
- [x] Add Ruff linter and formatter configuration.
- [x] Add pytest/API test tooling and health endpoint tests.
- [x] Create package boundaries for the required modules:
  - [x] Accounts and Wallet
  - [x] Biller Catalog
  - [x] Payment Processing
  - [x] Biller Integration
  - [x] Fees and Commissions
  - [x] Notifications

> These module folders are boundaries only; their Phase 2 business behavior has not been implemented.

### 3. Requirements pack

- [x] Create `docs/requirements.md`.
- [x] Summarize the PayLink problem in our own words.
- [x] Identify the main stakeholders.
- [x] Convert at least 25 functional requirements into user stories (28 are documented).
- [x] Write acceptance criteria using Given/When/Then.
- [x] Assign Must, Should, and Could priorities.
- [x] Include the functional requirements marked Must in the brief.
- [x] Choose at least 6 measurable non-functional requirements.
- [x] Document ambiguity questions and initial decisions for team confirmation.
- [x] Record the documented AI clarifying questions and decisions in the requirements work.
- [x] Export the requirements and design sources as a local PDF report (`docs/PayLink-Phase1-Requirements-Design.pdf`); uploading it for submission remains outstanding.

### 4. Design pack

- [x] Create `docs/design/`.
- [x] Create the use-case diagram.
- [x] Create the domain class diagram.
- [x] Create the sequence diagram for "pay a bill".
- [x] Create the sequence diagram for "refund a failed payment".
- [x] Create the payment-state diagram for the transitions in the brief.
- [x] Create the database ER diagram.
- [x] Use editable Mermaid source files instead of screenshots.
- [x] Review the diagrams against the requirements; align agent-payment relationships, ledger/audit foreign keys, refund cases, and failed-payment state transitions.
- [x] Record the documented incorrect AI diagram outputs and corrections in `docs/prompt-log.md` (team confirmation of their accuracy is still needed).

### 5. Docker foundation

- [x] Add the application `Dockerfile`.
- [x] Add `docker-compose.yml`.
- [x] Start the application and relational database with Docker.
- [x] Configure database migrations to run before the application starts.
- [x] Expose a health endpoint.
- [x] Add persistent local database storage using a named Docker volume.
- [x] Run `docker compose up --build` successfully.
- [x] Verify the running application and database health endpoints.

### 6. CI pipeline

- [x] Create `.github/workflows/ci.yml`.
- [x] Configure the workflow for pushes and pull requests.
- [x] Configure dependency installation.
- [x] Configure Ruff linting and formatting checks.
- [x] Configure automated API tests.
- [x] Configure coverage reporting.
- [x] Configure the Docker image build.
- [ ] Confirm the hosted GitHub Actions workflow is green before creating the phase tag.

### 7. AI prompt log

- [x] Create `docs/prompt-log.md`.
- [x] Add at least 5 dated entries (six are currently recorded; the team still needs to verify their completeness and accuracy).
- [x] Record the AI tool and model-recording status for every entry; unavailable model names are explicitly marked "not recorded".
- [x] Include prompt summaries, answer summaries, and verdicts in all six entries (team verification of accuracy remains).
- [ ] Confirm the two logged first-answer corrections are real and accurately describe the prompts, answers, and human corrections (PR #5 confirms a requirements revision, but not the original AI answer; the 2026-11-23 ER correction remains unverified).
- [x] Document the improved prompts and human corrections for the two logged corrections (team verification remains).
- [x] Record fixed AI suggestions and why in the prompt log (team verification remains).

### 8. Final Phase 1 verification

- [ ] Clone the repository into a clean folder.
- [ ] Follow the setup commands in this README from that clean clone.
- [x] Verify Docker Compose starts the application and database.
- [x] Verify the health endpoint returns a successful response in the automated API tests.
- [ ] Verify the GitHub Actions pipeline passes.
- [ ] Review every checklist item against the grading rubric (the rubric review is not complete).
- [x] Scan working-tree text files for likely credential and personal-data patterns; see the findings below.
- [ ] Confirm no passwords or personal data are committed; this working copy has no commits, and it contains documented local-only database credentials and author identifiers that need team review.
- [ ] Create and push the `phase-1` tag after all requirements are complete.
- [ ] Upload the requirements/design PDF report to the course page.

### Phase 1 acceptance criteria

- [ ] A teammate can clone the repository and start it with Docker Compose.
- [x] The application, database, and health endpoint start successfully together.
- [ ] An automated test runs locally and in CI.
- [ ] CI builds, lints, tests, reports coverage, and builds the image successfully.
- [x] Requirements contain at least 25 prioritized stories.
- [x] At least 6 non-functional requirements are measurable.
- [x] The design pack contains all required editable diagrams.
- [ ] `main` is protected and pull requests are used with required reviews/checks.
- [ ] The prompt log contains at least 5 entries and 2 corrected wrong answers.
- [ ] The `phase-1` tag contains every required deliverable.

### Validation already run

- 2026-11-24: `docker compose up --build --detach` built the API image and started the API and PostgreSQL services; both containers reported healthy.
- 2026-11-24: `/health` returned `{"status":"ok"}` and `/ready` returned `{"status":"ready","database":"ok"}`.
- 2026-11-24: 3 API tests passed locally with 92% total coverage; Ruff lint and format checks passed.
- 2026-11-24: Alembic migration configuration was checked in offline SQL mode.
- 2026-11-24: Reviewed requirements and diagrams for consistency; aligned the agent-payment and ledger/audit references and corrected the pay-bill failure transition. The local PDF report was generated and visually inspected.
- 2026-11-24: Scanned working-tree text files for likely credential and personal-data patterns. The prompt log contains author identifiers, and Docker Compose uses documented local-only development credentials; this repository has no commits, so Git history could not be checked.
- 2026-11-24: Read-only GitHub review confirmed merged PR #5 (requirements revision) and PR #6 (Mermaid semicolon fix). Neither establishes the model names for the prompt-log entries; PR #6 is not counted as a wrong-first-answer example without evidence that the syntax error came from AI.
- GitHub Actions and GitHub repository settings have not yet been verified.

## Project brief

See [PayLink Year Work Project - Student Brief.pdf](PayLink%20Year%20Work%20Project%20-%20Student%20Brief.pdf) for the full assignment requirements.
