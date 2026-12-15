# PayLink Phase 2 Execution Plan

## Goal and completion criteria

Deliver the complete Phase 2 PayLink bill-payment system by **18 December**.
The existing Phase 1 FastAPI/PostgreSQL foundation is the starting point.
Keep the hexagonal modular-monolith boundaries and work through reviewed pull
requests; each owner is responsible for understanding and explaining their
code.

The project is complete when:

- Accounts and Wallet, Biller Catalog, Payment Processing, Biller Integration,
  Fees and Commissions, and Notifications work with PostgreSQL and at least
  three mock billers (ElectroCo, AquaCo, TopUpNet).
- The documented OpenAPI API and all eight hard-case tests work.
- The pipeline is green on every push, reports more than 70% coverage of domain
  logic, and builds the application and mock-service images.
- At least three features show test-first, implementation, and cleanup commits.
- Five patterns have a rationale and critique; three ADRs compare alternatives;
  Notifications and Reconciliation use an event bus or equivalent service
  split.
- ElectroCo v2 works by changing only the Biller Integration implementation and
  its tests/configuration.
- The Compose stack deploys locally, exposes a health check, and has a
  documented rollback. The final report, deployment comparison, README,
  prompt-log updates, and eight-minute demo are ready for submission.

## Work ownership

| Owner | Modules and patterns | Required work and evidence |
|---|---|---|
| Person 1 | Accounts and Wallet; Fees and Commissions; Strategy | Ledger-derived available/held balances; top-up, hold, capture, release, refunds; concurrent spend safety; verification levels; fee rules, promotions, and 40% agent commission. Own hard case 4 and its tests. |
| Person 2 — Youssef | Biller Catalog; Biller Integration; Adapter and Factory | Catalog CRUD/activation and required inputs; ElectroCo, AquaCo, TopUpNet mocks/adapters; protocol translation; callback/timeout integration; hard cases 3 and 8; ElectroCo v2 isolation evidence. |
| Person 3 | Payment Processing; Fraud Checks; State and Chain of Responsibility | Payment lifecycle, idempotency, orchestration, limits, and velocity checks; retries after 1, 5, and 15 minutes; hard cases 1, 2, and 6; cross-module PR review. |
| Person 4 | Notifications; Reconciliation; Observer/event bus | Notification templates/retries, settlement ingestion and discrepancy report; hard cases 5 and 7; event bus, three ADRs, pipeline/deployment/rollback, coverage evidence, final report assembly. |
| Shared | Database, migrations, Compose and integration | Person 2 and Person 3 establish PostgreSQL and the shared versioned schema (at least 10 tables; this plan uses the 16 ERD entities). Person 4 owns Compose/CI foundation. All owners integrate through module interfaces and reviewed PRs. |

These are role labels from `steps.pdf`, not replacements for the team's actual
names or instructor-approved role changes. The final report should name the
students who led each workstream.

## Person 2 — Youssef work plan

### Goal

Deliver the Biller Catalog and Biller Integration work so PayLink can discover
services, validate inquiry inputs, and communicate with ElectroCo, AquaCo, and
TopUpNet through one common contract. Keep provider-specific formats inside
`biller_integration`; do not make payment processing depend on any provider's
protocol. Complete hard cases 3 and 8, and prove that the ElectroCo v2 change
does not alter other modules.

### Work sequence and deliverables

#### 1. Shared foundation and contracts — 13 December

- Coordinate with Person 3 on PostgreSQL, the versioned schema, identifiers,
  foreign keys, and table ownership. The shared 16-table Alembic migration is
  now present on this branch; agree how each module will access its owned
  tables before implementing repositories.
- Agree the public catalog operations and common biller adapter contract with
  Payment Processing. At minimum, the contract must cover normalized inquiry,
  payment submission, and status query outcomes; TopUpNet also needs callback
  handling.
- Record decisions about request/response fields and error mapping before
  coding provider-specific behavior.
- **Deliverable:** reviewed module interface/contract and a clean migration to
  head in the shared PostgreSQL development setup.

#### 2. Biller Catalog and mock servers — 14 December

- Implement catalog operations for billers and services, including active /
  disabled status, minimum and maximum amounts, and required input-field
  definitions.
- Ensure disabled billers/services and invalid amounts or missing required
  inputs are rejected before a provider call is attempted.
- Provide configurable mock servers for ElectroCo (fast REST/JSON), AquaCo
  (SOAP-style XML over HTTP, including a refusal error), and TopUpNet
  (asynchronous acceptance followed by a callback). Include controllable
  success, refusal, delay/timeout, and callback outcomes needed by tests.
- Add focused catalog and mock-contract tests.
- **Deliverable:** catalog can be queried and validated; all three mocks can
  run in the team's Compose environment.

#### 3. Adapters, Factory, and failure handling — 15 December

- Implement one adapter per mock biller behind the agreed common interface;
  translate provider-specific requests, success results, refusals, and errors
  into normalized PayLink outcomes.
- Use Adapter for protocol isolation and Factory for selecting the configured
  adapter. Keep selection based on biller configuration rather than
  `if/else` provider logic in Payment Processing.
- Add timeout handling and normalized status-query support for pending
  payments. Implement TopUpNet callback parsing/validation and pass the event
  to the payment contract; payment state/idempotency remains owned by Person 3.
- Add AquaCo hard case 3: refusal gives Payment Processing a clear failure
  outcome so it can mark the payment failed, release the hold once, and queue
  the failure notification.
- Add contract tests for all adapters and integration tests against the mocks.
- **Deliverable:** the same application-facing contract works with all three
  billers, including refusal, timeout, query, and callback cases.

#### 4. ElectroCo v2 change request — 16 December

- Implement the v2 field-name changes, piaster amount conversion, and signed
  requests only inside the ElectroCo integration and its configuration/tests.
- Keep the normalized catalog, payment, wallet, and fee contracts unchanged.
- Add tests for request signing, amount conversion in both directions where
  applicable, and v2 response mapping; retain regression tests for existing
  payment behavior.
- Compare the before/after changed-file list and verify it contains no files
  from other business modules. Record the exact list for the final report.
- **Deliverable:** ElectroCo v2 tests pass and the change-isolation evidence is
  ready for the report.

#### 5. Acceptance, demo, and handoff — 17 December

- Run the catalog and adapter unit/contract/integration tests in the full
  pipeline and resolve regressions from end-to-end integration.
- Verify hard case 3 (AquaCo refusal) and hard case 8 (new biller requires only
  integration/configuration changes) with automated tests.
- Prepare the Person 2 portion of the eight-minute team demo: show a payment
  through a mock biller and how a new biller is isolated behind the adapter
  contract. Coordinate the failed-payment/refund and pipeline segments with
  the other owners.
- Prepare a short pattern note for Adapter and Factory: problem, prior design,
  AI prompt/answer if used, critique, final design, tests, and folder mapping.
- **Deliverable:** reviewed PR(s), green checks, hard-case evidence, pattern
  note, exact ElectroCo v2 diff, and demo segment.

### Person 2 acceptance checklist

- [ ] Catalog exposes billers, services, required inputs, amount bounds, and
  active status through a documented API/interface.
- [ ] Invalid inputs and disabled catalog entries do not reach a mock biller.
- [ ] ElectroCo, AquaCo, and TopUpNet each have a runnable mock and adapter.
- [ ] Adapter responses normalize success, refusal, timeout, and query results.
- [ ] TopUpNet callback is validated and forwarded once to the payment
  processing contract; duplicate-payment effects are verified jointly with
  Person 3.
- [ ] Hard case 3 passes: AquaCo refusal is a clear failure and the hold is
  released exactly once by the wallet/payment workflow.
- [ ] Hard case 8 passes: adding a biller requires only a new adapter and
  configuration, with no change to other modules.
- [ ] ElectroCo v2 signing and piaster conversion pass tests; changed-file
  evidence shows no non-integration module changes.
- [ ] All Person 2 work is reviewed by another teammate and can be explained
  during the individual discussion.

## Schedule and gates

### 13 December — shared foundation

- Persons 2 and 3 establish PostgreSQL and versioned migrations; Person 4
  establishes the Compose/CI foundation. Person 1 starts the fee engine.
- Confirm shared identifiers, schema ownership, repository interfaces, and
  module-to-module contracts before parallel implementation.
- Gate: fresh database can migrate to head; PostgreSQL service and API start
  from Compose; CI validates the branch.

### 14 December — independent module implementation

- Person 1: ledger and wallet operations (hold, capture, release, top-up),
  concurrency test, and fee calculation.
- Person 2: biller/service catalog and three mock servers.
- Person 3: payment State implementation and fraud-check chain.
- Person 4: notification templates, delivery state, and retry design.
- Gate: each module exposes its agreed public interface and focused tests.

### 15 December — adapters and lifecycle integration

- Person 1: verification levels, agent commission, refunds, and audit records.
- Person 2: Adapter/Factory integrations, callback and timeout handling, and
  AquaCo refusal test (hard case 3).
- Person 3: idempotency, Unknown-payment queries at 1/5/15 minutes, and hard
  cases 1 and 2.
- Person 4: settlement ingestion and hard case 7.
- Gate: integration tests cover the module contracts and funds are never
  released for an unresolved payment.

### 16 December — end-to-end flow and architecture

- Persons 1 and 3 integrate wallet holds/capture with payment processing in
  Compose; preserve the non-negative-balance concurrency invariant.
- Person 2 implements ElectroCo v2 behind the existing adapter boundary. Record
  the exact changed-file list and verify other modules remain unchanged.
- Person 4 implements the event bus/equivalent for Notifications and
  Reconciliation and writes three ADRs.
- Gate: successful and failed payment journeys run end to end against mocks.

### 17 December — freeze and acceptance evidence

- Person 4: green pipeline, domain-logic coverage above 70%, local deployment,
  health check, rollback, cloud comparison, and assembled report.
- Person 2: prepare the eight-minute demo of a bill payment, failed-payment
  refund, and pipeline deployment.
- Person 3: finish hard case 6 and review open PRs; Person 1 practices the
  individual live-change discussion.
- Whole team: run all eight hard cases; check prompt logs, pattern folders,
  architecture records, and README instructions.
- Gate: no known failing test or unresolved merge conflict; clean `main`
  deployment procedure is documented.

### 18 December — submission

- Merge reviewed work, verify the final pipeline and all eight hard-case tests,
  then create the final tag on the accepted commit.
- Upload the final PDF report to the course page and verify the submitted tag,
  README, and demo artifacts are accessible to the team and course staff.

## Hard-case test ownership and expected outcomes

1. Repeated request with the same idempotency key creates one payment/charge
   and returns the original result.
2. ElectroCo response after 12 seconds leaves the payment `Unknown`, tells the
   customer it is processing, and keeps funds held until resolution.
3. AquaCo refusal marks the payment failed, releases the hold once, and queues
   a clear failure notification.
4. Two simultaneous spends against funds sufficient for only one produce one
   accepted payment and one rejection; the ledger-derived balance never goes
   negative.
5. SMS provider outage does not block payment completion; retries exhaust and
   mark the message undelivered.
6. Duplicate TopUpNet success callback completes once; the duplicate has no
   additional ledger effect and is logged.
7. Settlement file says paid while PayLink says failed: flag a discrepancy for
   support; do not silently rewrite payment or ledger state.
8. Add a biller by adding an integration and configuration only; existing
   modules remain unchanged.

## Engineering and review rules

- Use TDD for at least three features and preserve the failing-test,
  implementation, and cleanup commit sequence.
- Use exact decimal arithmetic for EGP. Keep configurable rules out of
  hard-coded module logic.
- Keep adapter-specific formats inside `biller_integration`; catalog,
  payment, wallet, and fee modules use common contracts.
- Do not write another module's tables directly. Use its public use case or an
  event.
- Every pull request gets another teammate's review. Do not merge code its
  author cannot explain.
- Record each selected pattern in the prompt log with the problem, original code,
  prompt/AI answer, critique, final code, and folder mapping.
- Keep credentials out of Git; use a disposable local `paylink_test` database
  for destructive migration and integration tests.

## Decisions to resolve before the affected behavior is finalized

- Timeout: reconcile the stated 10-second live timeout with the 12-second
  ElectroCo hard case. A possible interpretation is `Unknown` after 10 seconds
  followed by a late resolution, but the team/instructor must confirm.
- Idempotency: define key scope, retention, and response when a key is reused
  with a different payload.
- Velocity checks: define which payment events count and whether the 60-second
  window is rolling.
- Promotions: define overlap precedence, inclusive boundaries, and timezone.
- Agent payments: confirm whether funds come from the customer or agent wallet.
- Settlement precedence: preserve and flag a settlement-paid/PayLink-failed
  contradiction for support; do not auto-correct it without an approved rule.
- Authentication/authorization: agree the mechanism and exact role permissions.
- Notification channels: FR-22 requires SMS and push; confirm whether email is
  also in scope before making it mandatory.
- Pattern count: `steps.pdf` names Strategy, Adapter, Factory, State, Chain of
  Responsibility, and Observer, while the brief requires five patterns.
  Confirm whether Factory is being grouped with Adapter or select and document
  exactly five; the event bus is an architecture mechanism, not an extra pattern
  by itself.
- Wallet ownership uses `owner_type`/`owner_id` because the ERD shares one
  wallet table across customers and agents; this polymorphic association cannot
  have a direct foreign key. Confirm an alternative if referential integrity
  must be enforced at the database level.

## Final report and handoff checklist

- Architecture overview and performance/availability/modifiability trade-off
  analysis.
- Pattern catalogue and module-to-pattern folder map; three ADRs with at least
  two alternatives and trade-offs each.
- Test strategy/results, hard-case evidence, domain coverage report, and CI
  description.
- Exact ElectroCo v2 file diff proving no non-integration modules changed.
- Local deployment/health/rollback evidence and one-page deployment comparison
  against two cloud options.
- AI prompt log with at least five new entries and five rejected/fixed
  suggestions, including why each was changed.
- README with two-command startup instructions; final report is at most 15
  pages; demo is eight minutes.
