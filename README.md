# PayLink

PayLink is a proposed bill-payment and digital-wallet backend. This repository is the team's Phase 1 foundation: requirements, editable design diagrams, and a small FastAPI service that can be run with PostgreSQL using Docker Compose.

> **Current scope:** The health endpoints and project tooling are implemented. Payment, wallet, biller, and other business functionality is not implemented yet; those are Phase 2 work.

## Phase 1 progress

These checkboxes reflect files and behavior currently present in this repository. GitHub settings and actions that require team/repository access are not marked done until verified by the team.

- [x] Select FastAPI and record the choice.
- [x] Add a FastAPI application skeleton and health/readiness endpoints.
- [x] Add the six required module boundaries as planned package areas.
- [x] Add PostgreSQL, SQLAlchemy, and Alembic migration scaffolding.
- [x] Add a requirements pack with 28 prioritized Given/When/Then user stories and six measurable quality requirements.
- [x] Add editable Mermaid source diagrams for the Phase 1 design deliverables.
- [x] Add Dockerfile and Docker Compose configuration for the application and database.
- [x] Add a GitHub Actions workflow for lint, tests, coverage, and image build.
- [x] Add an initial prompt log; it still needs the required five entries and two documented corrected AI answers.
- [ ] Run Docker Compose and verify the service/database health (Docker is not installed in the current authoring environment).
- [ ] Verify the GitHub Actions run is green.
- [ ] Configure protected `main`, required reviews/checks, and team access in GitHub.
- [ ] Export the requirements/design pack as PDF and submit it.
- [ ] Complete the prompt log with at least five real entries, including two corrected first answers.
- [ ] Clean-clone verification and create/push the `phase-1` tag after all requirements are complete.

## Repository layout

```text
.
├── .github/workflows/ci.yml
├── docs/
│   ├── design/                 # Editable Mermaid diagrams
│   ├── prompt-log.md
│   └── requirements.md
├── migrations/                 # Alembic migration environment
├── src/paylink/
│   ├── modules/                # Planned Phase 2 module boundaries
│   ├── database.py
│   └── main.py
├── tests/
├── Dockerfile
├── docker-compose.yml
├── alembic.ini
└── requirements-dev.txt
```

## FastAPI setup for teammates

### Option A: Run the complete Phase 1 environment with Docker (recommended)

Install Docker Desktop and make sure its engine is running. From the repository root:

```powershell
docker compose up --build
```

The first start builds the API image, starts PostgreSQL, applies Alembic migrations, and starts the API. Open:

- API health: <http://localhost:8000/health>
- Dependency readiness (includes database): <http://localhost:8000/ready>
- Interactive API docs: <http://localhost:8000/docs>

Stop the containers with `Ctrl+C`, or in another terminal run:

```powershell
docker compose down
```

The database uses a named Docker volume and keeps its data when containers stop. To delete the local development database and all its data, run `docker compose down --volumes`.

### Option B: Run FastAPI on your computer

Install Python 3.12 or newer and have a PostgreSQL database available. In PowerShell, from the repository root:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
$env:DATABASE_URL = "postgresql+psycopg://paylink:paylink@localhost:5432/paylink"
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\uvicorn.exe paylink.main:app --app-dir src --reload
```

Use the same health and docs URLs listed above. The `DATABASE_URL` above is for local development only; never use real credentials in source control.

### Tests and lint

```powershell
.\.venv\Scripts\python.exe -m pytest --cov=paylink --cov-report=term-missing
.\.venv\Scripts\ruff.exe check .
.\.venv\Scripts\ruff.exe format --check .
```

The tests for the Phase 1 health endpoints do not require a running database. `/ready` checks PostgreSQL when the service is running.

### Adding a database migration

After defining SQLAlchemy models under `src/paylink/`, generate a migration and review it before committing:

```powershell
.\.venv\Scripts\alembic.exe revision --autogenerate -m "describe the schema change"
```

Apply migrations with:

```powershell
.\.venv\Scripts\alembic.exe upgrade head
```

Do not edit an already-applied migration to change the database schema; create a new migration instead.

## Team workflow

1. Pick an issue and create a branch from the latest `main`.
2. Make a focused change and add/update tests and documentation.
3. Run tests and lint locally.
4. Open a pull request; ask another teammate to review it.
5. Merge only after required checks pass and the reviewer approves.

The team still needs to enable branch protection, add instructor/TA access, and configure required reviews/checks in GitHub repository settings.

## Project documents

- [Requirements pack](docs/requirements.md)
- [Design diagrams](docs/design/)
- [AI prompt log](docs/prompt-log.md)
- [Phase 1 brief](PayLink%20Year%20Work%20Project%20-%20Student%20Brief.pdf)
