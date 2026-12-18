# PayLink Requirements Pack — Phase 1

## Problem summary

PayLink is an Egyptian bill-payment and digital wallet backend service. Customers and agents can inquire about and pay supported utility bills (electricity, water, mobile top-up, and internet) from a wallet, while the platform coordinates heterogeneous biller protocols, protects funds against duplicate or concurrent transactions, and maintains full auditability. A bill payment may complete immediately, fail, or enter an `Unknown` state when a biller does not respond within the configured timeout. PayLink preserves a ledger-based record of every financial movement and reconciles its records against daily biller settlement files.

Phase 1 establishes the functional and non-functional requirements, system architecture, UML/Mermaid design models, and the containerized CI/CD skeleton. All payment execution, biller integration and operational modules described here are implemented in Phase 2; see [`architecture.md`](architecture.md) and [`../PROGRESS.md`](../PROGRESS.md).

## Stakeholders

- **Customers:** register, verify identity, manage wallet funds, inquire about and pay bills, and receive payment updates.
- **Agents:** top up customer wallets or execute payments on a customer's behalf and earn commissions.
- **Support employees:** investigate payment histories, manage account blocks, approve post-completion refund requests, and review reconciliation discrepancies.
- **Administrators:** manage billers, services, fee rules, transaction limits, promotions, and operational configurations.
- **Billers:** receive inquiries and payment requests using their respective protocols and provide synchronous responses, asynchronous callbacks, or daily settlement files.
- **Operations / development team:** build, deploy, and monitor PayLink, maintain biller integrations, and ensure correctness and auditability.
- **Course staff:** evaluate phase deliverables, architectural decisions, and team implementation.

## Functional requirements and user stories

Acceptance criteria follow the **Given / When / Then** format. Priorities (`Must`, `Should`, `Could`) align with the project brief and cover all 28 functional requirements.

| ID | Priority | User story and acceptance criteria |
|---|---|---|
| FR-1 | Must | As a customer, I want to register with basic verification. **Given** valid registration details, **when** I register, **then** an account and basic verification level are created. |
| FR-2 | Should | As a customer, I want to become verified. **Given** my verification is approved, **when** the level is upgraded, **then** the higher configured limits apply. |
| FR-3 | Must | As a customer, I want to inspect my wallet and history. **Given** wallet activity, **when** I request my wallet, **then** available and held balances and transaction history are returned. |
| FR-4 | Must | As a customer, I want to add wallet funds by simulated card or agent cash. **Given** a valid top-up, **when** it is accepted, **then** a top-up is recorded in the ledger and the balance reflects it. |
| FR-5 | Must | As an auditor, I want balance changes represented by ledger entries. **Given** any money movement, **when** the balance is calculated, **then** it is derived from ledger entries and not overwritten directly. |
| FR-6 | Must | As an admin, I want to manage billers and services. **Given** admin authorization, **when** I add, edit, or disable a biller/service, **then** the catalog reflects the change and disabled entries cannot be selected for new payments. |
| FR-7 | Must | As a customer, I want to discover available billers and their required inputs. **Given** active billers, **when** I view the catalog, **then** each biller's services and required fields are shown. |
| FR-8 | Must | As a customer, I want to inquire before paying. **Given** valid service inputs, **when** I request an inquiry, **then** the bill amount, service fee, and total are returned before payment. |
| FR-9 | Must | As a customer, I want to pay a bill from my wallet. **Given** an eligible bill and sufficient funds, **when** I confirm payment, **then** PayLink starts a payment and returns its reference and current state. |
| FR-10 | Must | As a customer, I want safe retries. **Given** a payment request was already accepted with an idempotency key, **when** I repeat it with the same key and payload, **then** PayLink returns the original result without creating another charge. |
| FR-11 | Must | As a system operator, I want legal payment state changes only. **Given** a payment in a particular state, **when** an event arrives, **then** only a transition defined by the payment lifecycle is accepted. |
| FR-12 | Must | As a customer, I want funds reserved while payment is pending. **Given** a payment passes checks and has sufficient funds, **when** PayLink sends it to the biller, **then** funds are held atomically and released if payment fails. |
| FR-13 | Must | As a customer, I want an honest outcome when a biller does not answer. **Given** the biller does not respond within the 10-second live timeout, **when** the timeout is reached, **then** payment becomes `Unknown`, funds remain held, the customer is notified it is being processed, and the payment is re-queried after 1, 5, and 15 minutes. |
| FR-14 | Must | As a system, I want to handle asynchronous top-up callbacks safely. **Given** a callback is received, **when** it is processed, **then** the payment is updated once and duplicate callbacks are ignored and logged. |
| FR-15 | Must | As a product owner, I want three different biller protocols supported. **Given** ElectroCo, AquaCo, and TopUpNet integrations, **when** users inquire or pay, **then** each integration translates its protocol and response into PayLink's common contract. |
| FR-16 | Must | As a customer, I want fees to follow the agreed rules. **Given** biller, amount, and date, **when** the fee is calculated, **then** fixed, percentage/minimum, tiered, and configured promotion rules are applied correctly. |
| FR-17 | Should | As an agent, I want to pay on behalf of a customer and earn commission. **Given** a completed agent-assisted payment, **when** commission is calculated, **then** 40% of the service fee is credited to the agent wallet. |
| FR-18 | Must | As a customer, I want unsafe amounts rejected clearly. **Given** a payment exceeds a configured single or daily limit, **when** I submit it, **then** it is rejected with a reason and no biller payment is sent. |
| FR-19 | Should | As a fraud-control operator, I want excessive payment velocity blocked. **Given** an account makes more than five payments in 60 seconds, **when** the threshold is exceeded, **then** it is blocked for 10 minutes. |
| FR-20 | Must | As support, I want to investigate by payment reference. **Given** a valid reference, **when** I search for it, **then** the payment's full history is displayed. |
| FR-21 | Should | As support, I want to block and unblock accounts. **Given** authorized support access, **when** an account's block status is changed, **then** the change is enforced and audited. |
| FR-22 | Must | As a customer, I want payment outcome notifications. **Given** a payment completes or fails, **when** its outcome is finalized, **then** an SMS and push message are queued with that outcome. |
| FR-23 | Should | As a customer, I want transient notification failures retried. **Given** a notification delivery attempt fails, **when** the retry policy is exhausted after three retries, **then** the notification is marked undelivered. |
| FR-24 | Should | As an admin, I want to adjust fees and limits without redeployment. **Given** valid admin changes, **when** new configuration is saved, **then** new operations use it without rebuilding or redeploying the app. |
| FR-25 | Must | As an auditor, I want money movements and admin actions traceable. **Given** a money movement or admin action, **when** it occurs, **then** an audit record captures who, when, and why. |
| FR-26 | Should | As support, I want a daily reconciliation report. **Given** a settlement file, **when** daily reconciliation runs, **then** PayLink and biller records are compared and differences are reported. |
| FR-27 | Could | As a customer, I want to request a refund for a completed payment. **Given** an eligible completed payment, **when** I request a refund, **then** support can review and approve or reject it and approved refunds are ledgered. |
| FR-28 | Could | As an admin, I want daily operational totals. **Given** daily payment activity, **when** I view the dashboard, **then** payment count, fees, commissions, and per-biller failures are shown. |

## Non-functional requirements

The six selected non-functional requirements, their target thresholds, measurement methods, and current results are detailed in [`non-functional-requirements.md`](non-functional-requirements.md). All six have been measured in Phase 2 and are recorded there with their evidence (performance and resilience against the running Compose stack, correctness/auditability/modifiability/testability from local tests and changed-file analysis).

## Core business rules

- Currency is EGP; all monetary calculations use exact decimal types (`NUMERIC(12, 2)`), never binary floating point.
- Single payment range: 5.00 EGP to 10,000.00 EGP (inclusive).
- Daily limits: 5,000.00 EGP for basic accounts and 30,000.00 EGP for verified accounts.
- Electricity/water fee: 2.50 EGP; mobile top-up: 1.5% with 1.00 EGP minimum; internet: 2.00 EGP up to 200.00 EGP and 4.00 EGP above.
- A configured promotion may set one chosen biller's fee to 0.00 EGP within its active start and end dates.
- Agent commission is 40% of the service fee, credited to the agent's wallet upon payment completion.
- More than 5 payments in 60 seconds from one account blocks the account for 10 minutes.
- Live biller timeout is 10 seconds; `Unknown` payments are re-queried after 1, 5, and 15 minutes (up to three retries).
- `Unknown` payments are never refunded automatically; funds are released only after PayLink confirms the biller did not receive the payment.
- Failed notifications are retried 3 times, then marked `undelivered`.

## Payment lifecycle

The state machine is defined in [`design/payment-state.mmd`](design/payment-state.mmd). Allowed transitions:
- `Initiated -> FundsHeld` (fraud checks pass and funds available) or `Initiated -> Rejected` (fraud check fails or insufficient funds)
- `FundsHeld -> SentToBiller` (request dispatched to biller)
- `SentToBiller -> Completed` (biller confirms), `SentToBiller -> Failed` (biller refuses), or `SentToBiller -> Unknown` (timeout / no response)
- `Unknown -> Completed` (later confirmation via callback, retry, or settlement file) or `Unknown -> Failed` (later refusal or reconciliation confirms no payment)
- `Failed -> Refunded` (held funds released back to available balance)

`Completed`, `Rejected`, and `Refunded` are terminal states.

## Ambiguities, AI questions, and team decisions

During requirements analysis and AI-assisted reviews, the team identified edge cases and ambiguities in the brief and established the following architectural and implementation decisions:

### Architectural and implementation decisions

- **Architecture style:** PayLink is designed as a **Hexagonal Modular Monolith** (rather than microservices) with six isolated domain modules (`Accounts & Wallet`, `Biller Catalog`, `Payment Processing`, `Biller Integration`, `Fees & Commissions`, and `Notifications`), evolving Notifications and Reconciliation to event-driven communication in Phase 2. See [`architecture.md`](architecture.md).
- **Technology stack:** The team explicitly selected **Python FastAPI** as the backend framework and **PostgreSQL** as the relational database (`NUMERIC(12, 2)` with `ROUND_HALF_UP` rounding and Alembic schema migrations).
- **Dual refund paths:** Known biller failures automatically release held funds (`Failed -> Refunded`). Refunding an already `Completed` payment is handled as a separate customer request requiring Support approval and a compensating ledger entry (FR-27).

### Questions and decisions

| ID | Question / clarification | Brief rule / team decision |
|---|---|---|
| Q-01 | How does the 10-second live biller timeout rule relate to Hard Case #2 (a 12-second biller response)? | **Settled by brief rules:** Live biller timeout is fixed at **10 seconds**. When a biller takes 12 seconds to answer, the 10-second timeout expires, the payment transitions to `Unknown`, funds remain held, and the customer is informed that the payment is being processed. |
| Q-02 | What happens when an idempotency key is reused with a different request payload, and what is the key scope? | **Team decision:** Idempotency keys are scoped per initiating account (`account_id + idempotency_key`) and stored with a SHA-256 hash of the request payload. Replaying the same key with an identical payload returns the original response; reusing the key with a different payload is rejected with `HTTP 409 Conflict`. |
| Q-03 | Which payment events count toward the velocity rule ("more than 5 payments in 60 seconds"), and is the window rolling? | **Team decision:** Any payment submission passing initial payload validation counts toward a **rolling 60-second window** per initiating account; the 6th submission triggers the 10-minute account block and an audit record. |
| Q-04 | Can promotions overlap across billers, and how are start/end dates evaluated? | **Team decision:** Only **one active promotion** may be configured globally at a time for a single chosen biller, evaluated inclusively (`starts_at <= timestamp <= ends_at`) in **UTC**. |
| Q-05 | For agent-assisted payments (FR-17), is the payment deducted from the customer's wallet or an agent float wallet? | **Team decision:** Agent-assisted payments debit the **agent's float wallet** (funded via cash collection from the customer) and credit the **40% service fee commission** to the agent's wallet upon `Completed` status. |
| Q-06 | How do `Unknown` transitions and reconciliation discrepancies behave when a settlement file arrives? | **Settled by brief rules:** An `Unknown` payment transitions to `Completed` upon later biller confirmation (via callback, retry, or settlement file), or to `Failed` if the biller refuses or reconciliation confirms no payment was received. However, if a settlement file lists a payment as `Paid` while PayLink already has it as `Failed`, the discrepancy is flagged in the reconciliation report for Support review without automatically changing payment state or ledger balances. |
| Q-07 | Which authentication and authorization mechanism secures the API endpoints? | **Team decision / current implementation:** `POST /auth/register` and `POST /auth/login` are public. Registration accepts name, mobile number and password, requires a unique case-insensitive name and unique normalized Egyptian mobile number, stores an Argon2id password hash with a per-password salt, gives the new user role `basic`, and opens a wallet automatically. Login accepts name and password and returns a short-lived HS256 JWT Bearer token containing user id, role and expiry; unknown name and wrong password return the same generic `401` message, and repeated failures lock the name/IP temporarily (`429`). Every other endpoint except `/health`, `/ready`, dev docs and internal biller callbacks requires `Authorization: Bearer <token>`. A `basic` user can access only their own customer record, wallet, payments, refunds and history; an `admin` can access admin endpoints (biller management, fee/limit config, agents, customer blocks, refund review, daily reports and reconciliation) and any user resource. The admin account is seeded or updated at startup from `ADMIN_NAME` and `ADMIN_PASSWORD` (stored hashed) and logs in through the same login endpoint; nobody can register with the admin name. `JWT_SECRET` is required from the environment and missing or default secrets stop startup. See [`adr/0007-authentication.md`](adr/0007-authentication.md). |
| Q-08 | What is the exact scope of Phase 1 DevOps, CI/CD, and NFR verification? | **Brief requirement & current status:** the repository provides Dockerfiles, `docker-compose.yml` starting the full stack (PostgreSQL, API, three mock billers, three workers), and GitHub Actions workflows with six jobs: `quality`, `unit-tests` (coverage gate 70%), `hard-cases`, `postgres-integration`, `docker-build` and `deploy` on pushes to `main`. The deploy job starts Compose locally on the runner, waits for `/health` and `/ready`, smoke-checks the seeded biller catalog, and runs a rollback procedure step on failure. The six NFRs have been measured and are reported in [`non-functional-requirements.md`](non-functional-requirements.md); the hosted GitHub run still requires a push. |
| Q-09 | Is Email an additional mandatory notification channel alongside SMS and Push? | **Current implementation / open clarification:** FR-22 requires `SMS` and `Push` notifications on payment completion and failure, and both are implemented as the core channels (`SMS` + `Push`). Email is supported as an optional configured channel in `config/notifications.yaml` (the worker builds a sender for each configured channel; a channel with no sender is recorded as `undelivered` after the retry policy). The 3-retry (`undelivered`) rule applies to every configured channel. Whether Email must be mandatory still depends on instructor clarification. |

## Implementation status

The requirements pack above is the Phase 1 baseline. Phase 2 implements every functional module and operational feature: accounts/wallets, fee engine and commission, biller catalog (seeded on a fresh database), three biller adapters and mocks, payment state machine with fraud checks, idempotency, outbox event bus with notification/reconciliation/re-query workers, admin agents/config/daily-report routes, reconciliation, refunds, the CLI client, and JWT authentication with Argon2id password hashing, role-based authorization and admin seeding from the environment. All six selected non-functional requirements have measured results in [`non-functional-requirements.md`](non-functional-requirements.md). See [`architecture.md`](architecture.md) for the as-built design and [`../PROGRESS.md`](../PROGRESS.md) for the task checklist.

## Implemented counting and authorization clarifications

- Transaction limits are exact and inclusive: 5.00–10,000.00 EGP per payment,
  5,000.00 EGP per UTC day for basic accounts, and 30,000.00 EGP per UTC day
  for verified accounts.
- Daily totals include submitted, pending, completed, failed, unknown and
  refunded payments. Rejected payments are excluded. Refunded and partially
  refunded payments do not reduce their original payment amount in the daily
  total.
- Velocity counts submissions after initial payload validation within a rolling
  60-second UTC window. More than five submissions trigger a 10-minute block.
- Authentication uses signed JWT Bearer tokens from `POST /auth/login` with
  `JWT_SECRET` from the environment. Tokens carry user id, role and expiry.
  Passwords are stored only as salted Argon2id hashes; hashes are never returned
  in API responses.
- Registered users get role `basic`. Admin has role `admin`, is seeded or
  updated at startup from `ADMIN_NAME` and `ADMIN_PASSWORD`, and uses the same
  login endpoint. Admin-only routes return `403` for normal users; missing,
  invalid or expired tokens return `401`.
- Payments, holds, captures and refunds are tied to the authenticated token
  user id, not to a user id sent in the request body. Agent refunds require the
  refunding agent to match `payment.agent_id`. Refund approval and all other
  admin operations require role `admin`.
- Internal biller callback routes stay public because biller servers do not
  hold user tokens; they are marked `[Internal]` in OpenAPI.
