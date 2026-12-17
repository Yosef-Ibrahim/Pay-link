# PayLink documentation

This folder is the documentation set for the PayLink code in this repository.
Every page describes the code as it is in this tree. Where a page and the code
disagree, the code is right and the page is the thing that needs changing.

## Start here

| Document | What it answers |
|---|---|
| [getting-started.md](getting-started.md) | What you need installed, how to start the stack with Docker Compose or without Docker, every environment variable the code reads, and the first three things to try once it is up. |
| [architecture.md](architecture.md) | The module map, what each module owns, how modules talk to each other, and the boundaries between them. |
| [payment-lifecycle.md](payment-lifecycle.md) | The payment state machine end to end: the hold before the biller call, settlement, refunds, re-query, and every failure path. |
| [authentication-idempotency-resilience.md](authentication-idempotency-resilience.md) | Customer JWT login, the admin token, who can reach what, the own-records rule, idempotency keys, and the biller retry/breaker rules. |
| [money-and-ledger.md](money-and-ledger.md) | Wallets, funding sources, the ledger and why both sides always match, fees and commissions, and how balances are derived instead of stored. |
| [billers.md](billers.md) | The biller catalog, the protocol adapters, callback signing, the three mock billers, and what is retried and what never is. |
| [admin-console.md](admin-console.md) | Every screen of the operations console, what it can change, and where each change is persisted. |
| [data-model.md](data-model.md) | Every table, its columns, its relationships, and the migrations that built it. |
| [operations.md](operations.md) | The configuration files and what lives in each, logging, health and readiness, the workers, the outbox, and deployment. |
| [testing.md](testing.md) | How the test suite is organised, how to run each kind, the coverage gate, and how the eight hard cases are exercised. |
| [troubleshooting.md](troubleshooting.md) | The failures a person actually hits, with the fix. |
| [limitations.md](limitations.md) | What the system does not do yet, stated plainly. |

## Project records

These were written during the course project and are kept as they are, with the
corrections listed at the bottom of this page.

| Document | What it is |
|---|---|
| [requirements.md](requirements.md) | The Phase 1 requirements pack: stakeholders, the 28 functional requirements, business rules, the payment lifecycle, and the question register Q-01 to Q-09. |
| [non-functional-requirements.md](non-functional-requirements.md) | The six selected non-functional requirements with their targets, measurements and evidence. |
| [quality-analysis.md](quality-analysis.md) | One page on performance, resilience and modifiability, with the measured numbers. |
| [patterns.md](patterns.md) | The five design patterns (Strategy, Adapter + Factory, State, Chain of Responsibility, Observer), each with the problem, the code before, the prompt, the critique and the final code. |
| [prompt-log.md](prompt-log.md) | The AI prompt log the brief asks for. |
| [deployment-comparison.md](deployment-comparison.md) | Three deployment options, the chosen one, the health check and the rollback runbook. |
| [electroco-v2.md](electroco-v2.md) | The ElectroCo v2 protocol and the exact list of files it touches. |
| [adr/](adr/) | Six architecture decision records: [0001 PostgreSQL + Alembic](adr/0001-postgres-alembic.md), [0002 idempotency 409](adr/0002-idempotency-409.md), [0003 hold before the biller call](adr/0003-hold-before-biller-call.md), [0004 architecture style](adr/0004-architecture-style.md), [0005 module communication](adr/0005-module-communication.md), [0006 data ownership](adr/0006-data-ownership.md). |
| [design/](design/) | The Mermaid sources: [use cases](design/use-cases.mmd), [architecture](design/architecture.mmd), [payment state](design/payment-state.mmd), [pay-bill sequence](design/pay-bill-sequence.mmd), [failed-payment refund](design/failed-payment-refund-sequence.mmd), [completed-payment refund](design/completed-payment-refund-sequence.mmd), [domain classes](design/domain-classes.mmd), [database ER](design/database-er.mmd). |
| [PayLink-Phase1-Requirements-Design.pdf](PayLink-Phase1-Requirements-Design.pdf) | The Phase 1 report submitted for the course. |
| [../README.md](../README.md) | The repository README: quick start, the API in one page, the mock controls, and the module map. |
| [../PROGRESS.md](../PROGRESS.md) | The build checklist kept during Phase 2. History, not a description of the current code. |

## Corrections made in this pass

Two statements in the records above had gone stale against the code, and the
audit asked for them to be fixed:

- `non-functional-requirements.md` said the suite had 142 tests at 91.41%
  coverage. It now states the measured numbers of the current suite: **253 unit
  tests, 92.04% line coverage** (4416 of 4798 statements, 382 missed), with the
  command and the environment that produced them.
- `requirements.md` Q-07 said the customer routes were open for the course
  demo. They are JWT-protected: every customer route resolves the caller from
  `Authorization: Bearer <token>` and refuses another customer's records.

The same pass also brought three older pages back in line with the code:
`architecture.md` (21 tables in seven migrations, the funding module, the
customer authentication, the console), `quality-analysis.md` (the admin token
is no longer "future work" for customer identity) and
`authentication-idempotency-resilience.md` (the route-by-route permission
table, and the funding top-up that also takes an idempotency key).
