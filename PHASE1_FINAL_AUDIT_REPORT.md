# PayLink Phase 1 Final Audit

**Audit date:** 2026-11-24
**Workspace:** `D:\College\Level 3 first term CS\Advanced Software engineering\Assignment paylink`
**Verdict:** **NOT READY to tag or submit as Phase 1.**
**Score:** **NOT DETERMINED**; no points are assigned without the required evidence.

## Status update after the original audit

The original findings below describe the repository at the time of that audit.
On 2026-11-24, the project user supplied a replacement
`PayLink-Phase1-Requirements-Design.pdf`; it has been copied to `docs/` and
validated as a 17-page PDF. The original invalid-PDF finding is superseded;
course upload remains unverified.

The six NFRs and measurement methods have been transcribed into
`docs/non-functional-requirements.md` and assessed there. The targets are
appropriate and measurable, but payment-domain results are still absent.
`docs/architecture.md` now describes the intended hexagonal modular monolith,
with an editable diagram at `docs/design/architecture.mmd`.
`docs/requirements.md` now treats the PDF's unanswered decision-register items
as open questions rather than approved decisions. Some execution, CI, and
historical prompt-log findings below are time-specific; use current files and
test output when determining current status.

The current checkout is `feature/docker-foundation`; the local branch has
history, but no `phase-1` tag is present locally. The current rerun has
**10 passed and 7 PostgreSQL integration tests skipped**, with Ruff lint and
format checks passing. The all-branch workflow is configured. Run #28 confirmed
that quality, unit, and PostgreSQL jobs pass, but its Docker Compose validation
failed because CI did not provide required Compose variables; CI-only values
have been added and a rerun is pending. Branch protection and tag acceptance
remain unverified.

## 1. Executive summary

The official brief's 16-page source, [`PayLink Year Work Project - Student Brief.pdf`](PayLink%20Year%20Work%20Project%20-%20Student%20Brief.pdf), was read in full. The repository has a substantial requirements document, the six required editable Mermaid design sources plus an architecture diagram, a FastAPI health/readiness skeleton, PostgreSQL/Alembic scaffolding, Docker configuration, a four-job GitHub Actions workflow, tests, and a prompt log.

That is not enough to claim Phase 1 acceptance:

- At the time of the original audit, `docs/PayLink-Phase1-Requirements-Design.pdf` was plain text and failed parsing. It has since been replaced by the user-supplied 17-page PDF and parses successfully. Course upload remains unverified.
- The workflow is statically parseable and its push trigger now covers all branches. Hosted run #28 passed quality, unit, and PostgreSQL jobs but failed Docker Compose validation because the required environment variables were unset; the workflow now supplies CI-only values and needs another hosted run.
- A prior Docker runtime verification passed locally, but Docker CLI is unavailable in the current shell. Branch protection, repository visibility, staff access, the `phase-1` tag, and clean-clone Docker acceptance remain unverified. GitHub Actions integration tests passed in run #28; local PostgreSQL integration cases skip because no test database is configured.
- The original audit recorded 9 passed and 7 PostgreSQL integration tests skipped. A current rerun passes **10 tests**, skips the same 7 PostgreSQL tests, and reports 100% coverage of only 29 skeleton statements. This does not satisfy the brief's payment-domain or NFR evidence.
- Requirements retain open questions requiring team/instructor decisions. Diagram sources were reconciled for the named missing concepts, but Mermaid rendering was not performed because no Mermaid CLI/renderer is installed.

The absence of wallet/payment implementation is **not** counted as a Phase 1 defect: the brief places the complete working system in Phase 2. The blockers above concern Phase 1 deliverables and acceptance evidence.

## 2. Official scope and phase boundaries

The prompt names `PayLinkYearWorkProject-StudentBrief.pdf`; the repository's corresponding source is `PayLink Year Work Project - Student Brief.pdf` at the root. It parsed as a 16-page PDF and was used as the official brief.

### Phase 1 requirements in the official brief

Section 4 (pages 11–12) requires:

1. A requirements pack in **PDF and** `/docs/requirements.md`: problem summary, stakeholders, at least 25 Given/When/Then user stories, at least six measurable NFRs, priorities, AI questions/ambiguities, and team decisions.
2. Six editable design sources: use case, domain class, pay-a-bill sequence, failed-payment refund sequence, payment state, and database ER.
3. DevOps foundation: protected `main`, PR rules, a Dockerfile and Compose stack that start an empty application and database, and a GitHub Actions workflow that builds, lints, and runs a test on **every push**.
4. A prompt log with at least five entries, including two cases where the first AI answer was wrong and the prompt was improved.
5. Acceptance: a teammate can clone, run `docker compose up`, see the application start, and see a green pipeline on the `phase-1` tag.

### Explicit Phase 2 work

Section 4 places the complete system, six working business modules, three mock billers, TDD evidence, the eight hard-case tests, five implemented design patterns, architecture evolution/event-driven work, ElectroCo v2, local deployment/rollback, final report, and demo in Phase 2. These are **not reported as Phase 1 implementation defects**.

### Timing ambiguities in the brief

- The brief's cover labels the Phase 2 final phase as 70 points, while the detailed weighting allocates 60 points to Phase 2 and 10 to the individual discussion. Phase 1's 30 points and four 10/10/5/5 rubric categories are consistent; the Phase 2 wording appears to include the discussion in the 70-point total but should be confirmed if the team uses it for planning.
- Section 3.4 gives general technical requirements such as at least 10 database tables, 20 REST endpoints, asynchronous behavior, module tests/interfaces, and design patterns. Section 4 assigns the complete working system and patterns to Phase 2 but does not explicitly phase every Section 3.4 item. Do not treat those unphased clauses as definitely Phase 1 or definitely Phase 2 without an instructor ruling. The ER design can be reviewed in Phase 1 without building the business schema.
- Section 3.3 says to “choose and measure” at least six NFRs in Phase 1 and says tests/reports must show the number. Section 4's Phase 1 requirements-pack list asks for six **measurable** NFRs, while payment-domain measurements depend on the Phase 2 system. The current repository documents targets and methods but has no results. This timing conflict needs an instructor decision; do not relabel missing results as completed measurements.
- Section 3.1 says each of the six minimum modules has its own package/service, tests, and clear public interface. Section 4 separates Phase 1 design/DevOps from the Phase 2 working system but does not explicitly state when module test/interface code is due. The six package directories exist; tests and public contracts do not. Ask whether these contracts/test stubs are Phase 1 or Phase 2 deliverables.
- The brief states a 10-second live-biller timeout and uses a 12-second ElectroCo hard case. These can coexist if the payment becomes `Unknown` after 10 seconds and the late answer resolves it at 12 seconds. The requirements pack should make that test sequence explicit rather than describe the figures as necessarily contradictory.

**Source precedence:** The official student brief controls phase scope and grading; prior reports and README checkboxes do not override it. The Markdown requirements file and its PDF deliverable must be synchronized to team-confirmed decisions. Neither conflicting project-file version can independently prove that an unverified decision was approved.

### Section 3.4 technical requirement timing

| Technical requirement | Phase interpretation from Sections 3–4 | Current evidence |
|---|---|---|
| At least 10 relational tables and versioned migrations | Timing is not explicit in §3.4; Phase 2 working system implies schema implementation. Ask the instructor whether the table count is required on the Phase 1 tag. | ERD has 16 conceptual entities; baseline migration creates no business tables. |
| At least 20 REST/OpenAPI endpoints | Full API belongs with the Phase 2 working system; not listed as a Phase 1 deliverable in §4. | Two foundation routes only. |
| One asynchronous payment/biller flow | Working flow/callback behavior is part of the Phase 2 system; the sequence/design can be prepared in Phase 1. | TopUpNet is documented as asynchronous; no implementation. |
| Five design patterns | Explicitly a Phase 2 deliverable in §4. | No pattern implementation claimed. |
| Adapter isolation for billers | Design constraint for future integrations; working adapters are Phase 2. | Adapter concept appears in the class diagram only. |
| Dockerfile for runnable components and Compose with mocks | Phase 1 explicitly requires empty app + database; mock billers belong to the full Phase 2 system unless clarified otherwise. | API/db Compose services only. |
| CI build/lint/test/coverage/image/deployment | Phase 1 explicitly requires build/lint/test on every push; coverage/images are additional configured checks. Local deployment/rollback is Phase 2 in §4. | Workflow now triggers on every branch push; updated hosted result is pending. |
| Unit/integration tests and eight hard cases | A minimal CI test is Phase 1; the eight business hard-case tests are explicitly Phase 2. Generic API/database integration timing is not explicit. | Nine foundation tests pass; seven PostgreSQL cases skip. |

## 3. Requirements pack audit

### Content present in `docs/requirements.md`

- The problem summary is concise, written in the team's own words, and describes the wallet, billers, money safety, and reconciliation problem.
- Seven stakeholder groups are identified: customers, agents, support, administrators, billers, operations/development, and course staff.
- There are 28 stories, covering FR-1–FR-28, with Given/When/Then criteria and the priorities shown in the brief. The priority mapping matches the official table.
- All six expected NFR areas and targets are present: correctness, performance, resilience, modifiability, auditability, and testability.
- Core business rules, lifecycle states, and three clarifying questions are documented.

This is good **requirements documentation**, not evidence that the behaviors have been implemented. The full story-by-story traceability is in §14.

### Material defects and conflicts

1. **The original PDF issue was resolved after this audit.** The original 41,934-byte text artifact failed `pypdf`. It has since been replaced by the user-supplied PDF, which parses as 17 pages. Upload and course-portal receipt are still unverified.
2. **The requirements decision register needed synchronization.** The supplied PDF marks some choices as unconfirmed, while the earlier `docs/requirements.md` presented them as “final team decisions.” The Markdown has since been revised to preserve these as open questions. Examples from the earlier version:
   - Agent-assisted payment funding: Markdown says an agent's pre-funded float wallet; the text file lists the funding source as open.
   - Promotion overlap: Markdown says one active promoted biller; the text file says not to infer a global one-promotion limit.
   - Settlement precedence: Markdown says a confirming settlement immediately completes an `Unknown` payment and cancels retries; the text file calls this proposal unconfirmed.
   - Authentication: Markdown proposes JWT and roles as a team decision; the text file says the mechanism/permissions remain open.
   - Decimal precision/rounding details are implementation choices not specified by the brief; distinguish them from confirmed team decisions.
3. The NFR documentation now records the brief's Phase 1 measurement requirement and reports that no payment-domain results exist.
4. The requirements Markdown now includes the nine open questions from the supplied PDF's decision register. The “one active promotion” and “settlement precedence” answers remain unconfirmed because they could alter behavior.

**Status:** A valid PDF and updated requirements Markdown are present. Course upload, team confirmation of decisions, and measured NFR results remain outstanding.

## 4. NFR evidence

| Quality area | Official target documented? | Required evidence/result in this repository |
|---|---|---|
| Correctness | Yes: no duplicate charges or negative balances | Not measured; no payment/concurrency behavior |
| Performance | Yes: 100 payments/second for 60 seconds against mocks | Not measured; no payment API or mock billers |
| Resilience | Yes: outage at one biller does not stop another | Not measured; no biller integrations |
| Modifiability | Yes: new biller only changes integration/configuration | Not measured; no adapter implementation/change exercise |
| Auditability | Yes: 100% of movements with who/when/why | Not measured; no money movements |
| Testability | Yes: at least 70% domain-logic line coverage in CI | Not measured; no domain logic; the 100% result is only 29 skeleton statements |

The targets and proposed measurement methods are useful. They must not be presented as measured results.

## 5. Design pack audit

All six required source files exist under `docs/design/`; the folder also contains an architecture diagram and a separate completed-payment refund sequence. `mmdc`, `mermaid`, and a Mermaid renderer are unavailable. I reviewed the source relationships, but did **not** claim parser validation or actual rendering.

| Required diagram | Source | Content review | Syntax/render evidence |
|---|---|---|---|
| Use case | `docs/design/use-cases.mmd` | Actors cover customer, agent, support, admin, and biller; core catalog/payment/refund/support/reconciliation use cases are represented. | Source present; renderer unavailable; parse/render NOT VERIFIED. |
| Domain class | `docs/design/domain-classes.mmd` | Now includes required inputs, attempts, idempotency, settlement/reconciliation, and completed-payment refund request concepts alongside the core domain classes. | Source present; renderer unavailable; parse/render NOT VERIFIED. |
| Pay a bill | `docs/design/pay-bill-sequence.mmd` | Covers inquiry, fee, fraud, hold, biller response, success/failure/timeout, scheduled re-queries, and an idempotent asynchronous callback. The agent-funding source remains explicitly unresolved. | Source present; renderer unavailable; parse/render NOT VERIFIED. |
| Failed-payment refund | `docs/design/failed-payment-refund-sequence.mmd` | Shows a known refusal, hold release, failure/refunded transitions, audit, and notification. FR-27's completed-payment review flow is separated into its own sequence source. | Source present; renderer unavailable; parse/render NOT VERIFIED. |
| Completed-payment refund request | `docs/design/completed-payment-refund-sequence.mmd` | Shows request creation, support approval/rejection, and ledger/audit/notification effects. It is an additional design source, not a replacement for the required failed-payment sequence. | Source present; renderer unavailable; parse/render NOT VERIFIED. |
| Payment state | `docs/design/payment-state.mmd` | The state transitions align with §2.5/§2.6: `Initiated`, `FundsHeld`, `SentToBiller`, `Completed`, `Rejected`, `Failed`, `Unknown`, and `Refunded`; final states are shown. | Source present; renderer unavailable; parse/render NOT VERIFIED. |
| Database ER | `docs/design/database-er.mmd` | Shows 16 conceptual entities, including attempts, idempotency, notifications, audit, settlement, reconciliation, and refund requests. It is design only; current Alembic migration creates no business tables. Wallet owner IDs are polymorphic (`owner_type`/`owner_id`) without enforceable owner FKs in this diagram. | Source present; renderer unavailable; parse/render NOT VERIFIED. |

### Cross-diagram and requirements consistency

- The class and ER diagrams now include matching settlement/reconciliation, attempt, idempotency, required-input, and refund-request concepts. The additional completed-payment refund sequence shows the support-review flow without changing the original payment's final state.
- The agent-funding note in `pay-bill-sequence.mmd` now identifies the funding source as unresolved rather than asserting an agent float wallet.
- The payment state diagram, failed-refusal sequence, and updated pay-bill sequence document the known-failure, Unknown/re-query, and callback outcomes. Exact callback and refund-policy details still require team decisions where the requirements register is open.
- The use-case diagram's actors are broadly consistent with stakeholders; it does not show a callback/settlement actor flow, which is not one of the six mandatory diagram types.

Manual source review found no remaining mismatch among the specifically reconciled concepts. Mermaid parsing/rendering remains unverified, and the ERD's polymorphic wallet-owner link still has no direct owner foreign key.

### AI design corrections

The prompt log claims two initial AI errors/corrections. The current source contains `agent_id` in the ER, but the available local history does not contain the original AI answers; authenticated PR records were not inspected in this update. The log itself says PR #5 does not prove the initial answer was wrong and PR #6 does not prove the Mermaid syntax error was AI-generated. Thus **zero of the two claimed wrong-first-answer examples was independently verified in this audit**. Team confirmation and source evidence are still needed.

## 6. Docker audit

### Static configuration

- `Dockerfile` uses Python 3.12 slim, installs runtime requirements, copies Alembic/migrations/source, and starts migrations before Uvicorn on `0.0.0.0:8000`.
- `docker-compose.yml` defines `db` (`postgres:16`) and `api`; the API connects to `db:5432` and waits for database health.
- PostgreSQL has `pg_isready`; the API health check calls `/ready`; `postgres_data` is a named persistent volume; API port 8000 is published.
- `.dockerignore` excludes environment files and local build/test artifacts. Compose requires credentials from environment variables; do not use production credentials for local development.
- The compose stack has only API and database. That matches Phase 1's empty app/database foundation; mock billers belong to the full working-system scope unless the instructor says otherwise.

PyYAML parsed Compose and the workflow. This is static configuration evidence only.

### Runtime

The Docker CLI was not initially resolved by command name. A follow-up located Docker Desktop's `docker.exe` and verified the Engine and Compose V2. Full Compose build/start, service health, direct database access, Alembic migration state, API health/readiness, and database restart persistence are now verified in §23. Hosted CI and clean-clone acceptance remain separate outstanding checks.

## 7. GitHub Actions audit

`.github/workflows/ci.yml` contains four jobs: quality (Ruff lint/format), unit tests/coverage, PostgreSQL 16 integration, and Docker build. The YAML parses and local static checks confirmed these jobs and triggers.

**Trigger correction:** the workflow now has an unfiltered `push` trigger, so pushes to feature branches and tags also trigger CI. Pull requests targeting `main` and `workflow_dispatch` remain enabled. Run #28 triggered correctly. Quality, unit, and PostgreSQL jobs passed; Compose validation failed because `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, and `DATABASE_URL` were not provided. The workflow now supplies disposable CI-only values; a follow-up run is pending.

Current local evidence: **10 tests pass and 7 PostgreSQL integration cases skip**; Ruff lint/format pass. Docker Compose runtime passed in the prior recorded verification (§23), but Docker CLI is unavailable in the current shell. Run #28 on this branch had three successful jobs and one failed Docker configuration job.

## 8. GitHub repository delivery

| Official requirement | Audit result |
|---|---|
| One private repository | NOT VERIFIED; repository visibility is not exposed by the available read tools |
| Instructor/TA access | NOT VERIFIED |
| Protected `main` | NOT VERIFIED |
| PR rules and another teammate review | PR #3–#8 were merged through PRs; required review settings are NOT VERIFIED |
| Required status checks | NOT VERIFIED |
| `phase-1` tag and target commit | NOT VERIFIED |
| Required files included in tag | NOT VERIFIED |
| Hosted workflow run/green status | Run #28 triggered on this feature branch; quality, unit, and PostgreSQL passed, Docker Compose validation failed; CI-only variable fix awaits rerun |
| Requirements/design/Docker/CI/prompt-log issues | Issues #1 and #2 are closed (requirements and FastAPI setup); no issues exist yet for design, Docker, CI, or prompt log |

Evidence limitations: the current local Git checkout is available and the feature branch was previously pushed; `gh` is absent. The available GitHub integration can read PRs, issues, and Actions but does not expose branch-protection or repository visibility settings and does not provide issue creation. A direct `git ls-remote` attempt failed due a network connection error. No branch protection, staff access, or course upload was changed or verified.

The repository has several merged PRs (#3–#8), but no PR is open for `feature/docker-foundation`; the current feature branch has not been merged into `main`.

## 9. Prompt log audit

`docs/prompt-log.md` contains fifteen entries and the user-reported AI model/tool inventory. The two claimed first-answer corrections are not verified: P-02 describes a requirements clarification and references PR #5 but lacks the first response; P-03 describes an ER correction but lacks the original AI answer. The team must confirm the details; do not mark the two-corrections requirement complete without that evidence.

The earlier PDF export error remains in the historical prompt record; the new P-14 entry records that the supplied source PDF replaced the invalid artifact and was parsed successfully. The prompt log distinguishes user-reported model names from independently verified model-to-prompt history.

## 10. Source code and architecture

- FastAPI application: `src/paylink/main.py`; only `GET /health` and `GET /ready` are implemented. The test suite verifies their expected payloads, a mocked database failure, `/docs`, OpenAPI, and a 404 route.
- SQLAlchemy: `src/paylink/database.py` creates an engine from `DATABASE_URL`, with a local-development default, `pool_pre_ping=True`, and `SELECT 1` readiness check.
- Six package directories exist (`accounts_wallet`, `biller_catalog`, `biller_integration`, `fees_commissions`, `notifications`, `payment_processing`), each currently a boundary/package only. No business interface, module behavior, or per-module tests exist. Whether Section 3.1's test/public-interface clause is a Phase 1 skeleton requirement or Phase 2 implementation detail is not explicit; obtain instructor clarification rather than inventing interfaces.
- `docs/architecture.md` describes the hexagonal modular-monolith style, layers, dependency direction, and module boundaries; `docs/design/architecture.mmd` provides the editable component view. This closes the earlier architecture-documentation gap; no business module implementation is claimed.
- No auth, business API, UI, payment models, or business tables exist. The brief's Phase 2 working-system scope explains these absences; do not claim the application implements the 28 stories.
- `.gitignore` and `.dockerignore` now exclude `.env*` while allowing `.env.example`. Compose requires DB connection settings from the process environment rather than embedding credentials. No root `.env*` file was present during inspection.

## 11. Database and migration audit

| Verification layer | Result |
|---|---|
| Static PostgreSQL configuration | PASS: `postgresql+psycopg`, Compose PostgreSQL 16, environment override, Alembic URL handling |
| SQLite-based tests | PASS: injected SQLite `SELECT 1` and temporary SQLite baseline upgrade/downgrade/re-upgrade |
| PostgreSQL connectivity | NOT TESTED: no server/client/service |
| Alembic on PostgreSQL | NOT TESTED |
| Migration history | PASS: `alembic history` reports `<base> -> 0001_phase1 (head)` |
| Offline PostgreSQL SQL | PASS: `alembic upgrade head --sql` emits version-table SQL |
| `/ready` against PostgreSQL | NOT TESTED; corresponding integration case skipped |
| Real PostgreSQL failure/recovery | NOT TESTED; three cases skipped |

`migrations/versions/0001_phase1_baseline.py` has no application DDL; it is an empty baseline. The successful SQLite test and offline SQL generation do not prove PostgreSQL runtime behavior. The ER contains 15 *conceptual* entities, not 15 deployed tables. A real 10-table database/migration requirement is ambiguous in phase timing (see §2); no actual business table is implemented.

## 12. Testing audit

Commands executed in this audit:

| Command/check | Result |
|---|---|
| `.venv312\Scripts\python.exe -m pytest tests -vv --cov=paylink --cov-report=term-missing -W error::ResourceWarning` | **10 passed, 7 skipped**, one non-failing Starlette/httpx deprecation warning |
| `.venv312\Scripts\python.exe -m pytest tests\integration -vv` | **7 skipped** because `TEST_DATABASE_URL` is unset; zero PostgreSQL cases executed |
| `.venv313\Scripts\ruff.exe check .` | PASS |
| `.venv312\Scripts\ruff.exe format --check .` | PASS; 24 files already formatted |
| `.venv313\Scripts\python.exe -m pip check` | PASS; no broken requirements |
| `.venv313\Scripts\alembic.exe history` | PASS; baseline history found |
| `.venv313\Scripts\alembic.exe upgrade head --sql` | PASS; offline PostgreSQL version-table SQL generated |

The earlier audit measured **100% of 24 statements**; the current rerun measures **100% of 29 statements** in the Phase 1 skeleton. Neither number is the Phase 2 target of 70% domain-logic coverage. Unit/API tests use mocks or SQLite. PostgreSQL integration tests exist and fail closed, but were skipped. A prior local Docker runtime verification passed (§23); the current shell has no Docker CLI. The latest hosted main run passed, while the corrected all-push workflow is pending a branch run.

## 13. Clean-clone acceptance test

**PARTIAL.** A clean GitHub clone of `feature/docker-foundation` at `0b56f19` was created in a temporary folder and its unit/API suite passed (10 tests). Docker CLI is unavailable in the current environment, so README dependency installation and Docker Compose startup were not run from that clone. No local `phase-1` tag exists, and the intended tag was not checked out. Prior local Docker runtime evidence is in §23; the unrelated/shared Swagger page at `127.0.0.1:8000` is not used as evidence.

The official “done when” criterion—clone the `phase-1` tag, run Compose, see the application start, and see a green pipeline—has not been demonstrated.

## 14. Phase 1 deliverable traceability

| ID | Official requirement | Required phase | Repository evidence | Runtime/test evidence | Status | Missing work |
|---|---|---|---|---|---|---|
| P1-01 | Requirements PDF and `/docs/requirements.md` | Phase 1 | Markdown and user-supplied PDF are present | Replacement parses as a 17-page PDF; upload and full content alignment not verified | PARTIAL | Review alignment and upload the valid PDF |
| P1-02 | Problem summary, stakeholders, ambiguities/decisions | Phase 1 | Sections and open-decision register exist in Markdown | Document review only | PARTIAL | Confirm proposed choices with the team and record approved decisions |
| P1-03 | At least 25 GWT stories, all Must stories, priorities | Phase 1 | 28 FR-1–FR-28 stories and priorities in Markdown | No business runtime is required to prove documentation | PASS as Markdown content; PDF alignment not verified | Confirm the PDF contains the synchronized requirements |
| P1-04 | Six measurable NFRs; §3.3 also says measure them in Phase 1 | Phase 1 / timing ambiguity | Six targets/methods documented | No results; required domain behavior not implemented | PARTIAL / AMBIGUOUS | Get instructor ruling; provide results if Phase 1 measurements are required |
| P1-05 | Six editable design sources | Phase 1 | All six `.mmd` files exist | No Mermaid parser/renderer available | PARTIAL | Render all six; fix cross-diagram omissions |
| P1-06 | Layered or hexagonal modular-monolith design | Design in Phase 1 | `docs/architecture.md` documents hexagonal style, layers, dependencies, and boundaries; editable component diagram exists | Static document review | PASS as architecture documentation | Team review/approval; implementation remains outside this design deliverable |
| P1-07 | Dockerfile + Compose start empty API and database | Phase 1 | Dockerfile, API/db services, env-based configuration, health checks, named volume | Image build, both healthy services, PostgreSQL query/migration, endpoints, and volume persistence verified in §23 | PASS locally | Repeat from the intended clean `phase-1` tag and retain clone/CI evidence for P1-12 |
| P1-08 | GitHub Actions builds, lints, and tests on every push | Phase 1 | Four jobs exist; unfiltered `push` trigger covers all branches | Run #28: quality/unit/PostgreSQL pass; Docker Compose config fails; CI-only env fix added | PARTIAL; fix needs a successful rerun | Observe all jobs succeeding on this branch |
| P1-09 | Protected `main`, PR rules, teammate review | Phase 1 | README describes intended workflow; no repository settings evidence | GitHub access unavailable | NOT VERIFIED | Verify settings, review records, and required checks |
| P1-10 | Prompt log ≥5 entries, including 2 real wrong-first-answer/improved-prompt cases | Phase 1 | Fifteen entries now recorded; two historical cases remain claims | Original-answer evidence remains unavailable | PARTIAL | Team confirms both and supplies source/prompt evidence |
| P1-11 | Tag repository `phase-1`, containing deliverables | Phase 1 | Local checkout available; no local `phase-1` tag | Not verified remotely | NOT VERIFIED | Create tag only after deliverables and CI are ready; verify target and hosted visibility |
| P1-12 | Teammate clean-clone, Compose startup, green pipeline on tag | Phase 1 acceptance | Clean GitHub clone and 10 passing unit/API tests; README Compose instructions | Docker CLI unavailable for clone startup; no `phase-1` tag; hosted feature run pending | PARTIAL | Run Docker setup from clone and verify workflow/tag acceptance |
| P1-13 | Upload one PDF report to course page | Phase 1 | Valid replacement PDF is present; no upload receipt | Not verified | BLOCKED | Upload valid PDF and record upload evidence |
| P1-14 | Six modules have packages, tests, and clear interfaces (§3.1 timing unclear) | Phase scope AMBIGUOUS | Six package folders; no module-level tests/contracts | Not applicable to current health-only runtime | AMBIGUOUS | Ask instructor whether minimal contracts/test stubs are due on Phase 1 tag |

### FR-1–FR-28 traceability

All rows below are requirements-pack items for Phase 1; working behavior belongs to the Phase 2 system in Section 4. “Not implemented” is therefore not a Phase 1 failure by itself.

| ID | Official requirement / priority | Required phase | Repository evidence | Runtime/test evidence | Status | Missing work |
|---|---|---|---|---|---|---|
| FR-1 | Register customer/basic verification — Must | P1 document; P2 behavior | Story in `docs/requirements.md` | No business API; Phase 2 | Documented | None for P1 beyond valid PDF |
| FR-2 | Upgrade verification/limits — Should | P1 document; P2 behavior | Story present | Not implemented | Documented | Phase 2 behavior |
| FR-3 | View wallet balances/history — Must | P1 document; P2 behavior | Story present | Not implemented | Documented | Phase 2 behavior |
| FR-4 | Top up wallet — Must | P1 document; P2 behavior | Story present | Not implemented | Documented | Phase 2 behavior |
| FR-5 | Ledger-derived balances — Must | P1 document; P2 behavior | Story present | Not implemented | Documented | Phase 2 behavior |
| FR-6 | Admin manages billers/services — Must | P1 document; P2 behavior | Story present | Not implemented | Documented | Phase 2 behavior |
| FR-7 | Browse billers and required inputs — Must | P1 document; P2 behavior | Story present | Not implemented | Documented | Phase 2 behavior |
| FR-8 | Bill inquiry shows amount/fee/total — Must | P1 document; P2 behavior | Story present | Not implemented | Documented | Phase 2 behavior |
| FR-9 | Pay bill from wallet — Must | P1 document; P2 behavior | Story present | Not implemented | Documented | Phase 2 behavior |
| FR-10 | Same-key retry returns original result — Must | P1 document; P2 behavior | Story present; PDF-text version has extra payload-reuse constraint | Not implemented | Documented; versions differ in detail | Synchronize requirement text; Phase 2 behavior |
| FR-11 | Enforce allowed payment lifecycle — Must | P1 document; P2 behavior | Story and state source present | No payment state code | Documented; design present | Phase 2 behavior |
| FR-12 | Hold before biller; release on failure — Must | P1 document; P2 behavior | Story present | Not implemented | Documented | Phase 2 behavior |
| FR-13 | Timeout becomes Unknown and is retried — Must | P1 document; P2 behavior | Story and lifecycle rules present | No real timer/retry | Documented; exact late-response test needs clarification | Phase 2 behavior/test |
| FR-14 | Safe asynchronous TopUpNet callbacks — Must | P1 document; P2 behavior | Story present | No callback route/handler | Documented | Phase 2 behavior |
| FR-15 | ElectroCo, AquaCo, TopUpNet adapters — Must | P1 document; P2 behavior | Story/design sources mention all | No adapters/mocks | Documented | Phase 2 behavior |
| FR-16 | Fixed, percentage/minimum, tiered, promotion fees — Must | P1 document; P2 behavior | Story and rules present | No fee implementation | Documented; promotion rule conflict needs decision | Phase 2 behavior |
| FR-17 | Agent-assisted payment/40% commission — Should | P1 document; P2 behavior | Story; sequence assumes agent float | No implementation; funding source unresolved in PDF-text version | Documented; decision conflict | Confirm source, then Phase 2 behavior |
| FR-18 | Single and daily limits rejected clearly — Must | P1 document; P2 behavior | Story and rule values present | No limit code | Documented | Phase 2 behavior |
| FR-19 | Velocity block — Should | P1 document; P2 behavior | Story and threshold present | No fraud code | Documented; counted-event semantics open | Phase 2 behavior |
| FR-20 | Support searches payment history — Must | P1 document; P2 behavior | Story present | No support API | Documented | Phase 2 behavior |
| FR-21 | Support block/unblock account — Should | P1 document; P2 behavior | Story present | No support API | Documented | Phase 2 behavior |
| FR-22 | SMS and push on completion/failure — Must | P1 document; P2 behavior | Story present | No notification implementation | Documented | Phase 2 behavior |
| FR-23 | Retry failed notification three times — Should | P1 document; P2 behavior | Story present | No notification worker | Documented; email scope remains open | Phase 2 behavior |
| FR-24 | Edit fees/limits without redeploy — Should | P1 document; P2 behavior | Story present | No admin config API | Documented | Phase 2 behavior |
| FR-25 | Audit money/admin actions — Must | P1 document; P2 behavior | Story present | No audit implementation | Documented | Phase 2 behavior |
| FR-26 | Daily settlement reconciliation — Should | P1 document; P2 behavior | Story and ER concept present | No settlement processing | Documented; precedence must be confirmed | Phase 2 behavior |
| FR-27 | Support-reviewed completed-payment refund — Could | P1 document; P2 behavior | Story/use case present | No refund API/model; no explicit refund-request ER entity | Documented; design needs completion | Phase 2 behavior/design detail |
| FR-28 | Daily admin totals — Could | P1 document; P2 behavior | Story present | No dashboard/report API | Documented | Phase 2 behavior |

## 15. Rubric evidence summary

| Category | Maximum points | Evidence found | Status | Remaining work |
|---|---:|---|---|---|
| Requirements | 10 | 28 prioritized GWT stories, stakeholders, six NFR targets/methods, valid supplied PDF; decisions and measurements remain open | PARTIAL | Confirm decisions/NFR evidence expectations and upload PDF |
| Diagrams | 10 | Six required Mermaid sources plus architecture and completed-refund sequences; related concepts manually aligned; no render evidence | PARTIAL | Parse/render every Mermaid source and retain evidence |
| Docker and first CI | 5 | Docker runtime passed earlier; all-branch trigger configured; run #28 has three passing jobs and failed Compose validation | PARTIAL | Verify the CI-only variable fix and clean-clone Docker acceptance |
| Prompt log | 5 | At least five structured entries; two correction claims without independently verifiable first answers | PARTIAL | Confirm and substantiate both entries |
| **Total** | **30** | No defensible points can be calculated from current runtime/host evidence | **NOT DETERMINED** | Complete missing evidence; grading belongs to course staff |

## 16. Findings by severity

| ID | Severity | Finding and evidence | Why it matters / blocks submission | Recommended action |
|---|---|---|---|---|
| F-01 | **CRITICAL** | Acceptance proof is incomplete: no clean clone or green pipeline on `phase-1`; local Compose runtime now passes, but hosted GitHub access remains unavailable. | The brief defines clone/start/green-pipeline evidence as the Phase 1 “done when” gate; readiness cannot be asserted. | Run the verified Docker workflow from the intended tag in an authorized clone and retain logs/run URL. |
| F-02 | **RESOLVED / upload pending** | The original PDF was plain text and failed parsing; the replacement supplied by the user parses as 17 pages. | A valid file is present; course submission is still not evidenced. | Review alignment with Markdown, upload the replacement, and retain the portal receipt. |
| F-03 | **TRIGGER RESOLVED / CI FAILURE OPEN** | The unfiltered `push` trigger ran on the feature branch. Run #28's Compose configuration check failed because required variables were absent; CI-only values have been added to the step. | Pipeline is not green until the fix passes hosted CI. | Rerun CI and verify all four jobs pass. |
| F-04 | **OPEN / team confirmation pending** | The requirements Markdown now records agent funding, promotion overlap, settlement precedence, and JWT as open questions rather than confirmed decisions. | The relevant business behavior remains undecided by the team. | Confirm decisions with the team/instructor and update the register only with approved answers. |
| F-05 | **HIGH** | Protected branch, PR review/check rules, repository access, tag, and upload are not verified. | These are Phase 1 delivery requirements, not local file properties. | Repository owner supplies settings/review/tag evidence; do not claim completion from README. |
| F-06 | **HIGH** | Six NFR targets are documented, but no measurement results exist; §3.3 says measure in Phase 1 while §4's Phase 1 deliverable wording is less explicit. | Explicit technical requirement is unresolved and no number/evidence is shown. | Ask instructor which Phase 1 measurements are expected; produce supported results or record the approved phase boundary. |
| F-07 | **RESOLVED IN SOURCE REVIEW** | Class and ER diagrams now include reconciliation, attempts, idempotency, required inputs, and completed-payment refund requests; sequences show the related outcomes without assuming the unresolved agent-funding source. | Manual comparison found these named concepts represented; renderer validation remains separate. | Retain a Mermaid parse/render result for all sources before submission. |
| F-08 | **MEDIUM** | No Mermaid parser/renderer was available; syntax and renderability are unverified. | Editable text alone does not prove required diagrams render. | Run a Mermaid renderer on all Mermaid sources and retain output or CI evidence. |
| F-09 | **RESOLVED IN DOCUMENTATION** | `docs/architecture.md` now defines the hexagonal modular-monolith style, layers, dependency direction, and module boundaries. | The architecture requirement now has a design document and diagram; business implementation remains Phase 2. | Review/approve the design as a team and keep module implementations within these boundaries. |
| F-10 | **MEDIUM** | Prompt log has two claimed wrong-answer corrections, but original answers/improved prompts and corroborating history are unavailable. | The rubric requires two actual, honestly documented corrections. | Ask the named team members to confirm and supply source/prompt evidence; do not fabricate. |
| F-11 | **LOW** | `.gitignore` initially omitted `.env.*`; the Docker follow-up added `.env.*` exclusion and preserved an `.env.example` exception. | Environment files can contain credentials and should not be committed. | RESOLVED in the Docker follow-up; confirm with `git check-ignore` when a Git checkout is available. |

## 17. Consolidated source reports and reconciliation

The following seven Markdown reports have been merged into this document: `PHASE1_REMAINING_TASKS.md`, `PHASE1_EVIDENCE_CHECKLIST.md`, `GITHUB_ACTIONS_CI_REPORT.md`, `POSTGRESQL_INTEGRATION_REPORT.md`, `DOCKER_RUNTIME_VERIFICATION_REPORT.md`, `PHASE1_TESTING_REPORT.md`, and `PROJECT_AUDIT_REPORT.md`. Their findings, verification matrices, blockers, action items, and evidence checklist are consolidated in §§18–24; this audit's requirements, scope, traceability, and severity findings remain in §§1–16.

| Consolidated source | Where its evidence is retained | Reconciliation applied |
|---|---|---|
| `PROJECT_AUDIT_REPORT.md` | §§1–16 and §24 | The original PDF parse failure is retained as historical evidence; the user-supplied replacement now parses as 17 pages. Phase 2 work is kept separate from Phase 1. |
| `PHASE1_TESTING_REPORT.md` | §§12, 19, and 20 | It retains historical test output; the current rerun is 10 passed/7 skipped and 24 files formatted. |
| `DOCKER_RUNTIME_VERIFICATION_REPORT.md` | §§6, 19, and 23 | Its original environment check was accurate at that attempt; a later absolute-path Docker check and full runtime verification supersede the blocked result. Static YAML alone is not runtime proof. |
| `POSTGRESQL_INTEGRATION_REPORT.md` | §§11, 19, and 21 | Seven PostgreSQL tests were collected but skipped; no PostgreSQL runtime result is claimed. |
| `GITHUB_ACTIONS_CI_REPORT.md` | §§7–8, 19, and 22 | The all-branch trigger ran; run #28's Compose check failed, and the CI environment fix awaits rerun. |
| `PHASE1_REMAINING_TASKS.md` | §18 | Phase-boundary decisions and owner/access blockers remain explicit; Phase 2 implementation is excluded. |
| `PHASE1_EVIDENCE_CHECKLIST.md` | §19 | A single consolidated evidence gate is retained here. |
| `README.md` and `docs/prompt-log.md` | §§9, 17, and 23 | The original invalid-PDF finding and later replacement are both recorded; P-14 documents the correction after P-10 through P-13. |

Earlier status claims are not treated as stronger evidence than the latest direct check. In particular, a report that says a check passed does not replace execution output, a rendered diagram, a GitHub run, a Docker runtime, or a valid PDF.

## 18. Prioritized Phase 1 action plan

This action plan is Phase 1 work only. It does not authorize implementation of Phase 2 business features. Work requiring instructor/team decisions or unavailable external access remains blocked until those dependencies are resolved.

| Priority | Action | Evidence and completion criteria |
|---|---|---|
| P0 — Critical | Run clean-clone acceptance from the intended `phase-1` tag using the verified Docker workflow and obtain the green CI run. Do not remove any existing volume. | Local Compose build/start, health, database connectivity, and restart persistence already pass in §23. Record clone/commit/tag identity and hosted Actions run URL; a teammate must reproduce from the tag. |
| P0 — High | Change `.github/workflows/ci.yml` so checks run on every intended push; decide whether the `phase-1` tag needs an explicit workflow run. | Workflow diff plus successful feature-branch push checks and tag status/run on the intended commit. |
| P0 — High | Obtain authorized access to the actual GitHub repository and verify visibility, instructor/TA access, protected `main`, review rules, required checks, PR reviews, workflow runs, and `phase-1` tag contents/target. | Capture evidence from GitHub itself; README claims are not proof. |
| P0 — High | Ask the instructor whether §3.3 requires numerical NFR measurements on the Phase 1 tag or whether documented measurable targets/methods suffice until Phase 2. | Written decision, or valid measurement reports if required now; do not claim measurements that were not run. |
| P0 — High | Confirm agent wallet funding, promotion overlap, settlement precedence, auth/roles, monetary precision, and the 10-second timeout/12-second hard-case timeline with the team. | Dated decisions or an acknowledged open-question list; update Markdown, PDF, and diagrams consistently without inventing approvals. |
| P1 — High | Ask the instructor whether §3.1 module tests/public interfaces and §3.4's 10-table schema/migration requirement must exist on the Phase 1 tag. | Written phase-boundary interpretation recorded in the requirements decision register. |
| P1 — High | Reconcile `docs/requirements.md` with the requirements/design report after team confirmation. | One approved decision register; all open questions remain open until confirmed. |
| P1 — High | Generate a real requirements/design PDF at `docs/PayLink-Phase1-Requirements-Design.pdf`. | Open/parse the PDF, confirm expected pages and synchronization with Markdown/design sources, then upload and retain the course receipt. |
| P1 — Medium | Reconcile `domain-classes.mmd` with `database-er.mmd`, including required inputs, attempts, idempotency, settlement/reconciliation, completed refunds, and confirmed agent-funding assumptions. | Six coherent diagrams with corrected source files. |
| P1 — Medium | Parse and render all Mermaid sources using an approved local renderer or CI. | Retain rendered output or parser logs for each source; do not send private content to an unapproved third party. |
| P1 — Medium | Explicitly document the selected layered or hexagonal modular-monolith design, boundaries, and dependency direction in `docs/architecture.md`. | Architecture description aligns with §3.4 and the six package boundaries. |
| P1 — Medium | Have team members substantiate both prompt-log first-answer corrections. | Original prompt/answer, improved prompt, correction, and outcome are confirmed; no unverifiable claim is promoted to fact. |
| P1 — Medium | Upload the verified PDF to the course page. | Retain the course portal upload receipt. |

## 19. Consolidated submission evidence checklist

| Evidence | Current status | Required to close |
|---|---|---|
| Official brief | PRESENT: 16-page source PDF at repository root | Use as scope/grading authority. |
| Requirements Markdown | PARTIAL | Reconcile decision provenance and open questions with the valid PDF. |
| Requirements/design PDF | REPLACED; UPLOAD PENDING | User-supplied PDF parses as 17 pages; review against Markdown and upload it. |
| Requirements pack | PARTIAL | Twenty-eight stories and six NFR targets exist; resolve document conflicts and NFR measurement timing. |
| Six editable diagram sources | PRESENT; consistency PARTIAL | Reconcile missing entities/flows and unconfirmed wallet-funding assumptions. |
| Diagram parse/render evidence | NOT VERIFIED | Parse and render all six; retain outputs/logs. |
| Architecture design | DOCUMENTED | Hexagonal modular-monolith style, layers, boundaries, dependencies, and editable component diagram are present; team review remains useful. |
| Module interfaces/tests and 10-table schema timing | AMBIGUOUS | Get instructor ruling; current package folders and ERD do not provide module contracts/tests or business tables. |
| Dockerfile | PASS | Built successfully with Docker Desktop Engine. |
| Compose stack | PASS LOCALLY | `docker compose config --quiet` and `docker compose up --build -d` passed; both services became healthy; health/readiness, PostgreSQL query/migration, and restart persistence verified. |
| Ignore/environment files | PASS | `.dockerignore` and `.gitignore` exclude `.env*` while preserving `.env.example`; Compose requires credentials from environment variables. |
| CI workflow | PRESENT; ALL-PUSH TRIGGER CONFIGURED | Verify the successful hosted jobs for the updated branch workflow. |
| Unit/API tests | PASS: 10 passed | Preserve reproducible command output; coverage covers only 29 skeleton statements. |
| PostgreSQL integration tests | BLOCKED: 7 skipped | Run against a disposable local `paylink_test` database or inspect a hosted PostgreSQL service job. |
| Static/quality/migration checks | PASS locally | Retain output if required by the submission evidence bundle. |
| Docker/PostgreSQL runtime | PASS LOCALLY | Docker logs/health, API endpoints, PostgreSQL query/version/migration, named volume, and safe database restart all verified in §23. |
| Prompt log | PRESENT: 13 entries after this Docker foundation task | Team must substantiate the two claimed wrong-first-answer cases. |
| Private repository/staff access | NOT VERIFIED | Confirm visibility and instructor/TA access in GitHub. |
| Protected `main` and PR rules | NOT VERIFIED | Capture protection rules, required reviews/checks, and teammate-review evidence. |
| `phase-1` tag | NOT VERIFIED | Confirm tag exists, targets the intended commit, and contains required deliverables. |
| Clean-clone acceptance | PARTIAL | Clean GitHub clone and unit/API tests passed; run dependency installation and Compose startup when Docker CLI is available. |
| Green pipeline | NOT VERIFIED | Verify build, lint, test, and required jobs on the intended commit/tag. |
| Course upload | NOT VERIFIED | Upload the valid PDF and retain the portal receipt. |

Do not mark Phase 1 complete until requirement decisions are confirmed, the CI trigger requirement is met, and required clean-clone/runtime/hosted evidence is available. Upload the valid replacement PDF and retain its receipt. If phase timing remains ambiguous, retain the instructor's written decision with the evidence package.

## 20. Consolidated local testing record

**Environment:** Windows, Python 3.13.0 for local unit/database tests, and Docker Desktop 29.9.3 with Compose 5.7.1 for container verification. The project Docker image and CI are configured for Python 3.12. These results validate only the Phase 1 foundation, not payment-domain behavior.

| Test/check | Expected and observed result | Status |
|---|---|---|
| `test_health_reports_application_is_running` | `/health` returns 200 and `{"status":"ok"}` | PASS |
| `test_readiness_reports_database_is_ready` | Mocked successful check returns 200 and ready payload | PASS |
| `test_readiness_returns_service_unavailable_when_database_fails` | SQLAlchemy failure returns 503 and generic database message | PASS |
| `test_openapi_documents_only_the_phase_one_routes` | OpenAPI returns 200 and documents `/health` and `/ready` | PASS |
| `test_swagger_ui_is_available` | `/docs` returns Swagger UI HTML | PASS |
| `test_unknown_route_returns_not_found` | Unknown path returns 404 and `{"detail":"Not Found"}` | PASS |
| `test_check_database_executes_query_with_configured_engine` | Injected SQLite engine executes `SELECT 1` | PASS |
| `test_check_database_surfaces_connection_errors` | SQLAlchemy connection failure propagates | PASS |
| `test_baseline_migration_upgrades_and_downgrades_temporary_database` | Temporary SQLite upgrades to `0001_phase1`, downgrades to base, and re-upgrades | PASS |
| Full test collection | Current rerun: 10 passed, 7 PostgreSQL tests skipped; one non-failing Starlette/httpx deprecation warning | PASS with PostgreSQL skips |
| Coverage | Current rerun: 100% of 29 measured Phase 1 skeleton statements; no configured threshold | PASS for skeleton only |
| Ruff lint / format | Current `ruff check .` and `ruff format --check .` passed, 24 files formatted | PASS |
| `pip check` | No broken installed requirements | PASS |
| Alembic history / offline SQL | Baseline revision found; offline `upgrade head --sql` rendered version-table SQL | PASS |
| SQLite migration lifecycle | Temporary database upgrade/downgrade/re-upgrade passed | PASS; SQLite only |
| Local application smoke test | This workspace was started on `127.0.0.1:8001` with temporary SQLite; `/health`, `/ready`, and `/openapi.json` returned expected results | PASS; not PostgreSQL/Docker |
| Docker build/Compose runtime | Image built; API and PostgreSQL services healthy; direct query, migration, endpoints, and restart persistence passed | PASS; details in §23 |
| Hosted workflow/repository checks | Main run #23 succeeded; feature run #28 failed only at Compose validation after other three jobs passed. CI-only env fix awaits rerun; repository visibility/settings remain unverified. | PARTIAL |

Test command used for the unit suite:

```powershell
.\.venv313\Scripts\python.exe -m pytest tests --ignore=tests\integration --cov=paylink --cov-report=term-missing -W error::ResourceWarning
```

The testing report previously mentioned XML coverage output; the current local rerun used terminal coverage. Neither the earlier 100%-of-24 nor the current 100%-of-29 figure is the Phase 2 target of 70% domain-logic coverage. The current formatter reports 24 files already formatted. One initial migration assertion expected the `alembic_version` table to disappear after downgrade-to-base; the test was corrected to assert that the table contains no current revision and then verify re-upgrade.

## 21. PostgreSQL integration evidence

**Dedicated integration suite result: BLOCKED — no test executed by that suite against PostgreSQL.** The seven integration cases were collected and skipped because `TEST_DATABASE_URL` was unset and no PostgreSQL service was available at that test run. The later Docker Foundation run did verify PostgreSQL 16.16, API database connectivity, and the migration revision; that runtime evidence is in §23, but it does not retroactively execute the seven integration tests. SQLite test results and offline SQL generation alone do not establish PostgreSQL runtime compatibility.

| Item | Observed |
|---|---|
| PostgreSQL server/version during integration-suite run | Not available; no server running |
| Host-installed Docker / `psql` / `postgres` / `pg_isready` during integration-suite run | Not available; later Docker CLI access and containerized PostgreSQL verification are recorded in §23 |
| Local package versions at time of report | psycopg 3.3.9, SQLAlchemy 2.1.9, Alembic 1.20.1 |
| Integration test collection | Seven cases collected |
| PostgreSQL identity/version query and connection cleanup | Skipped |
| Alembic upgrade/history/current on PostgreSQL | Skipped |
| Downgrade/re-upgrade on disposable PostgreSQL | Skipped |
| `/ready` against PostgreSQL | Skipped |
| Connection failure/recovery cases | Three skipped |

The test configuration fails closed: `TEST_DATABASE_URL` must use `postgresql+psycopg`; the database name must be `paylink_test`; the host must be local (`localhost`, `127.0.0.1`, or `::1`); `DATABASE_URL` must exactly match `TEST_DATABASE_URL`; connection attempts use a two-second timeout; and the downgrade/re-upgrade test verifies the database contains only the Alembic version table before downgrade. Tests do not fall back to SQLite.

For a disposable local database only, set both variables to the same test-only URL, then run:

```powershell
$env:TEST_DATABASE_URL = "postgresql+psycopg://<test-user>:<test-password>@localhost:5432/paylink_test"
$env:DATABASE_URL = $env:TEST_DATABASE_URL
.\.venv313\Scripts\python.exe -m pytest tests\integration -v
```

Do not use production/shared data or commit credentials. The GitHub Actions workflow configures a PostgreSQL 16 service, but that job has not been run or observed.

## 22. GitHub Actions and delivery evidence

The workflow has four jobs:

1. `quality`: install development requirements; run Ruff lint and format checks.
2. `unit-tests`: run tests outside `tests/integration` and generate coverage.
3. `postgres-integration`: start PostgreSQL 16, configure test-only `paylink_test` credentials, run Alembic checks, then execute integration tests.
4. `docker-build`: validate Compose configuration and build the API image without publishing it.

All branch pushes, pull requests targeting `main`, and `workflow_dispatch` are configured. There is no branch/tag filter on `push`. The hosted jobs target Python 3.12; local verification used Python 3.12.

| CI check | Local/hosted evidence |
|---|---|
| Workflow YAML/static assertions | PASS locally with PyYAML |
| Ruff lint/format and unit tests | PASS locally |
| PostgreSQL service job | NOT VERIFIED hosted; local PostgreSQL unavailable |
| Docker Compose validation/build | PASS locally in §23; hosted CI result unobserved |
| All-branch push, pull-request, manual dispatch | Configuration present; updated feature-branch run not yet verified |
| Coverage enforcement | No minimum threshold configured; coverage output is generated only |

The current local Git checkout is available, but `gh` is absent. Earlier anonymous GitHub API calls returned 404; GitHub Actions MCP access failed with a parameter-header mismatch; a prior read-only `git ls-remote` attempt could not proceed because the credential prompt was unavailable/cancelled. No push, pull request, merge, repository settings change, or hosted-run inspection was performed in this audit. Repository visibility, instructor/TA access, branch protection, review rules, required checks, remote tag target/content, and green pipeline status remain unverified.

## 23. Docker configuration and runtime evidence

**Result: PASS for local Docker Foundation runtime (2026-11-24).** Docker Desktop CLI was installed and the Engine was running; the command-name lookup initially failed, so commands used the executable at `C:\Users\Kareem Ahmed\AppData\Local\Programs\DockerDesktop\resources\bin\docker.exe`. The project has an API and PostgreSQL service; no frontend service exists in this repository.

### Docker environment and build

| Check | Result and evidence |
|---|---|
| Docker CLI | `Docker version 29.9.3, build 5457199` |
| Compose V2 | `Docker Compose version v5.7.1` |
| Engine | `docker info --format ...` returned `Server=29.9.3 OS=Docker Desktop Name=docker-desktop` |
| Existing containers before startup | `docker ps --all` returned an empty list |
| Compose config | `docker compose config --quiet` exited successfully with required process-scoped variables |
| Build/start | `docker compose up --build -d` exited 0; output: `Image pay-link-main-api Built`, containers created/started; database reported healthy before API startup |
| Build context | Docker BuildKit loaded the `.dockerignore`; reported context size was 2.12 kB |
| Credentials | Compose now requires `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, and `DATABASE_URL`; credential literals were removed from `docker-compose.yml`. Runtime values were scoped to the launching PowerShell process and are not recorded here. `.gitignore` now excludes `.env.*` except `.env.example`. |

### Services, API, and database evidence

| Check | Actual result |
|---|---|
| `docker compose ps` | `pay-link-main-api-1` and `pay-link-main-db-1` both `Up` and `(healthy)`; API publishes `0.0.0.0:8000->8000/tcp`, PostgreSQL is internal on 5432 |
| Database image/version | `postgres:16`; `SELECT version()` returned PostgreSQL `16.16` |
| Database connectivity | `psql -U ... -d ... -c 'SELECT 1'` returned `database_connection = 1` |
| Migration | API startup logs show Alembic PostgreSQL context and upgrade to `0001_phase1`; `SELECT version_num FROM alembic_version` returned `0001_phase1` |
| `curl.exe -i http://127.0.0.1:8000/health` | HTTP 200; body `{"status":"ok"}` |
| `curl.exe -i http://127.0.0.1:8000/ready` | HTTP 200; body `{"status":"ready","database":"ok"}`; this endpoint performs the application DB `SELECT 1` check |
| API/database health checks | Both Docker health statuses reported `healthy`; PostgreSQL `pg_isready` reported accepting connections |
| Logs | API startup and requests were successful, without traceback. Database emitted an expected administrator-initiated connection termination during the planned restart; it recovered and became healthy. |

### Volume and restart verification

Compose created `pay-link-main_postgres_data`, mounted at `/var/lib/postgresql/data`. I restarted only the `db` service with `docker compose restart db`; no `down`, `down -v`, or volume deletion was run. After restart, the database returned healthy, `SELECT 1` succeeded, the `0001_phase1` Alembic revision remained, the API remained healthy, and both `/health` and `/ready` returned HTTP 200 with the expected JSON. The service uses a named volume; an explicit host port is not published for PostgreSQL.

### Docker configuration review

| Area | Finding |
|---|---|
| Dockerfile | Python 3.12 slim; installs runtime requirements; copies Alembic/migrations/source; exposes 8000; runs migrations before Uvicorn |
| Compose networking/ports | API uses `db:5432` on the default Compose network; API host port 8000 maps to container 8000; database port is internal |
| Startup order/health | API depends on the database `service_healthy`; PostgreSQL health uses its configured DB/user; API health probes `/ready` |
| Environment handling | Required values are injected from the shell; no credential is hardcoded in Docker configuration; no environment file was created or overwritten |
| `.dockerignore` | Excludes Git metadata, virtual environments, caches, coverage, tests/docs, and `.env*` except `.env.example`; build succeeded with it applied |
| Persistence | Named PostgreSQL volume; migration state survived an explicit DB restart |

The local Task 5 runtime checks are now complete. Hosted GitHub CI, a clean clone of the `phase-1` tag, and any Phase 2 services remain outside this local Docker runtime verification.

## 24. Supplementary findings from the earlier project audit

- The earlier audit found no application-specific frontend; the only visual interface is Swagger UI at `/docs`. It excluded the process previously observed on `127.0.0.1:8000` because that process belonged to another checkout. A separate local smoke test of this workspace used port 8001 and temporary SQLite.
- The earlier codebase audit recorded no critical/high vulnerability in the limited two-endpoint skeleton, and listed development-only database credentials as low risk. This is a limited prior audit note, not a comprehensive security review. No production secret or business authentication/payment code was present to assess.
- The Docker follow-up removed literal database credentials from Compose and added `.env.*` to `.gitignore`; `.venv313/` and environment files are also excluded from Docker build context.
- The prior project-audit remaining-work list included Phase 2 features, schema, endpoints, patterns, hard cases, and NFR measurements. Those are not classified as Phase 1 implementation failures here; only instructor-clarified timing requirements may change that boundary.
- README and prompt-log PDF-export statements were corrected to record the original invalid `.pdf`-named artifact; the user supplied and replaced it with a valid PDF in P-14. The prompt log now has fifteen entries, including P-10 through P-15; the two historical AI-correction examples remain unverified.

## 25. Final verdict

**Official Phase 1 acceptance criteria are not currently satisfied or evidenced.** Requirements Markdown, a valid 17-page PDF, copied NFRs, and editable design sources are present; local foundation tests pass; the architecture document describes the intended hexagonal modular monolith. Course upload, unconfirmed requirements decisions, NFR measurements, incomplete CI push coverage, unverified hosted pipeline/repository controls/tag and clean-clone acceptance, and unproven historical prompt corrections prevent a confident Phase 1 sign-off.

Do not treat the Phase 2 working system (wallet/payment features, 20 endpoints, business schema, biller mocks, patterns, hard-case behavior, or domain coverage) as required Phase 1 implementation unless the instructor clarifies otherwise. The Docker status is based on prior actual runtime evidence in §23; the updated hosted branch CI and clean-clone acceptance still require their own evidence. Do not tag or submit based only on static YAML, SQLite tests, or a 100% coverage number for 29 skeleton statements.
