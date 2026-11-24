# PayLink Requirements Pack — Phase 1

## Problem summary

PayLink is an Egyptian bill-payment and wallet service. A customer should be able to check and pay supported bills from a wallet, while the platform coordinates different biller protocols, protects money from duplicate or unsafe transactions, and provides traceable outcomes. A bill payment may complete immediately, fail, or remain unknown while PayLink waits for a biller response. The system must preserve a ledger-based record of money movements and reconcile its records with biller settlement data.

Phase 1 defines the required behavior and design. This repository currently contains only the FastAPI health/readiness foundation; payment and wallet behavior is planned for Phase 2.

## Stakeholders

- **Customers:** register, verify identity, manage wallet funds, inquire about and pay bills, and receive payment updates.
- **Agents:** top up wallets or make payments on a customer's behalf and receive commissions.
- **Support employees:** investigate payment histories, manage account blocks, and review reconciliation differences.
- **Administrators:** manage billers, services, fees, limits, and operational configuration.
- **Billers:** receive inquiries/payments using their own protocols and provide synchronous responses, callbacks, or settlement files.
- **Operations / development team:** deploy and monitor PayLink, maintain integrations, and ensure correctness and auditability.
- **Course staff:** review the phase deliverables and assess system behavior, design, and team understanding.

## Functional requirements and user stories

Acceptance criteria use Given/When/Then. Priorities reflect the student brief. Stories cover all 28 listed functional requirements.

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
| FR-10 | Must | As a customer, I want safe retries. **Given** a payment request was already accepted with an idempotency key, **when** I repeat it with the same key, **then** PayLink returns the original result without creating another charge. |
| FR-11 | Must | As a system operator, I want legal payment state changes only. **Given** a payment in a particular state, **when** an event arrives, **then** only a transition defined by the payment lifecycle is accepted. |
| FR-12 | Must | As a customer, I want funds reserved while payment is pending. **Given** a payment passes checks and has funds, **when** PayLink sends it to the biller, **then** funds are held and released if payment fails. |
| FR-13 | Must | As a customer, I want an honest outcome when a biller does not answer. **Given** the biller times out, **when** PayLink reaches the timeout, **then** payment becomes Unknown, funds remain held, and the payment is re-queried per retry rules. |
| FR-14 | Must | As a system, I want to handle asynchronous top-up callbacks safely. **Given** a callback is received, **when** it is processed, **then** the payment is updated once and duplicate callbacks are ignored. |
| FR-15 | Must | As a product owner, I want three different biller protocols supported. **Given** ElectroCo, AquaCo, and TopUpNet integrations, **when** users inquire or pay, **then** each integration translates its protocol and response into PayLink's common contract. |
| FR-16 | Must | As a customer, I want fees to follow the agreed rules. **Given** biller, amount, and date, **when** the fee is calculated, **then** fixed, percentage/minimum, tiered, and configured promotion rules are applied correctly. |
| FR-17 | Should | As an agent, I want to pay on behalf of a customer and earn commission. **Given** a completed agent-assisted payment, **when** commission is calculated, **then** 40% of the service fee is credited to the agent wallet. |
| FR-18 | Must | As a customer, I want unsafe amounts rejected clearly. **Given** a payment exceeds a configured single or daily limit, **when** I submit it, **then** it is rejected with a reason and no biller payment is sent. |
| FR-19 | Should | As a fraud-control operator, I want excessive payment velocity blocked. **Given** an account makes more than five payments in 60 seconds, **when** the threshold is exceeded, **then** it is blocked for 10 minutes. |
| FR-20 | Must | As support, I want to investigate by payment reference. **Given** a valid reference, **when** I search for it, **then** the payment's full history is displayed. |
| FR-21 | Should | As support, I want to block and unblock accounts. **Given** authorized support access, **when** an account's block status is changed, **then** the change is enforced and audited. |
| FR-22 | Must | As a customer, I want payment outcome notifications. **Given** a payment completes or fails, **when** its outcome is finalized, **then** an SMS and push message are queued with that outcome. |
| FR-23 | Should | As a customer, I want transient notification failures retried. **Given** an SMS or email delivery attempt fails, **when** retry policy is exhausted after three retries, **then** it is marked undelivered. |
| FR-24 | Should | As an admin, I want to adjust fees and limits without redeployment. **Given** valid admin changes, **when** new configuration is saved, **then** new operations use it without rebuilding or redeploying the app. |
| FR-25 | Must | As an auditor, I want money movements and admin actions traceable. **Given** a money movement or admin action, **when** it occurs, **then** an audit record captures who, when, and why. |
| FR-26 | Should | As support, I want a daily reconciliation report. **Given** a settlement file, **when** daily reconciliation runs, **then** PayLink and biller records are compared and differences are reported. |
| FR-27 | Could | As a customer, I want to request a refund for a completed payment. **Given** an eligible completed payment, **when** I request a refund, **then** support can review and approve or reject it and approved refunds are ledgered. |
| FR-28 | Could | As an admin, I want daily operational totals. **Given** daily payment activity, **when** I view the dashboard, **then** payment count, fees, commissions, and per-biller failures are shown. |

## Non-functional requirements

The six NFRs and their measurement methods are transcribed from the supplied
requirements/design PDF in
[`non-functional-requirements.md`](non-functional-requirements.md). That source
states that the team must choose and measure at least six in Phase 1. Its
assessment also makes clear that the current health-only skeleton cannot
demonstrate the payment-related targets; the team must resolve timing with the
instructor and must not present unrun measurements as results.

## Core business rules

- Currency is EGP; use exact decimal arithmetic, never binary floating point.
- Single payment range: 5 EGP to 10,000 EGP.
- Daily limits: 5,000 EGP for basic accounts and 30,000 EGP for verified accounts.
- Electricity/water fee: 2.50 EGP; mobile: 1.5% with 1 EGP minimum; internet: 2 EGP through 200 EGP and 4 EGP above.
- A configured promotion may make one chosen biller's fee zero within its start/end dates.
- Agent commission is 40% of the service fee, credited on completion.
- More than five payments in 60 seconds blocks the account for 10 minutes.
- Live biller timeout is 10 seconds; Unknown payments are re-queried after 1, 5, and 15 minutes (up to three retries).
- Unknown payments are not refunded automatically. Funds are returned only after PayLink knows the biller did not receive payment.
- Notification delivery retries three times, then becomes undelivered.

## Payment lifecycle

The design source is [payment-state.mmd](design/payment-state.mmd). Allowed transitions: Initiated -> FundsHeld or Rejected; FundsHeld -> SentToBiller; SentToBiller -> Completed, Failed, or Unknown; Unknown -> Completed or Failed; Failed -> Refunded. Completed, Rejected, and Refunded are final.

## Ambiguities, AI questions, and team decisions

The supplied PDF's decision register distinguishes facts from recorded choices
and unresolved questions. Use that register as the current source of truth;
the previous draft incorrectly presented some AI-proposed answers as approved
team decisions. No answer below is called a confirmed team decision unless the
team records its approval.

### Facts and recorded choices

- The brief requires a modular monolith, not a microservices deployment. The
  repository records the choice of a hexagonal modular monolith; see
  [`architecture.md`](architecture.md) and
  [`design/architecture.mmd`](design/architecture.mmd).
- A known biller failure releases the hold (`Failed -> Refunded`). A refund
  request for an already completed payment is a separate support-reviewed
  request (FR-27).
- TopUpNet is modeled as an asynchronous mobile top-up provider using the
  common payment lifecycle and callback handling.
- FastAPI and PostgreSQL are present in the repository; approval beyond that
  repository state is not independently evidenced.
- Exact decimal monetary values are required. `NUMERIC(12, 2)` and
  half-up rounding are recorded implementation choices that require team
  confirmation.

### Open questions requiring team/instructor confirmation

| ID | Question / conflict | Current safe requirement |
|---|---|---|
| Q-01 | The live timeout is 10 seconds, while the hard case uses a 12-second response. Which threshold governs transition to `Unknown`? | Keep timeout behavior configurable; do not claim a settled numeric threshold or mark its test complete. |
| Q-02 | What happens when an idempotency key is reused with a different payload? What are key scope and retention? | Same-key/same-payload replay must be side-effect free. A different payload must not mutate the existing payment; exact response, scope, and retention remain unresolved. |
| Q-03 | Which payment statuses/events count toward more than five payments in 60 seconds, and is the window rolling? | Enforce the threshold only after the counted event and window semantics are agreed. |
| Q-04 | Can promotions overlap, how is the applicable promotion selected, are start/end boundaries inclusive, and which timezone applies? | Keep the chosen biller and configured start/end dates as stated; do not impose a global one-active-promotion restriction without confirmation. |
| Q-05 | For agent-assisted payments, is the debit from the customer's wallet or an agent float wallet? | The 40% commission applies on completion; the funding source remains unresolved. |
| Q-06 | How should support adjudicate a settlement file that says “paid” when PayLink says `Failed`? Does a settlement-confirmed payment override `Unknown` immediately? | Flag the `Failed`/paid contradiction for support and preserve evidence; do not silently alter payment state or ledger. `Unknown` precedence remains unresolved. |
| Q-07 | Which authentication mechanism and exact role permissions are required? | Require authorization for protected actions; JWT is a proposal, not a brief-mandated or confirmed choice. |
| Q-08 | Which CI/local deployment steps belong to Phase 1 versus Phase 2? | Track build, lint, test, coverage, image, and deployment evidence separately; hosted CI and deployment are not verified here. |
| Q-09 | Are email notifications in scope? FR-22 lists SMS and push, while an earlier FR-23 draft listed SMS or email. | Retry every enabled channel consistently; do not claim email as required until confirmed. |

### AI clarifying questions

Previously recorded AI questions about agent funding, promotion overlap, and
settlement precedence remain questions, not team decisions, until confirmed.
See the AI prompt log and the supplied PDF's decision register.

## Phase 1 implementation status

The repository includes editable requirements and design sources plus a FastAPI/PostgreSQL skeleton. Business requirements remain planned and must not be interpreted as implemented. The current service has `/health` and `/ready`; see the root README for teammate setup instructions.
