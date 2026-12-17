# The payment lifecycle

A payment is a row in `payments` with a `state` column, and only one function
changes that column: `next_state()` in
`src/paylink/modules/payment_processing/states.py`. This page follows one
payment from the request to its final state, including every way it can fail.

## States and events

```text
initiated ──funds_held──> funds_held ──sent_to_biller──> sent_to_biller
    │                                                        │
    └──reject──> rejected                             ┌──────┼──────────────┐
                                                 completed  failed        unknown
                                                      │       │              │
                                                      │       └─release_funds─┴─> refunded
                                                      │                      │
                                              (biller_confirmed)     (biller_confirmed)
                                                      │                      │
                                                   completed              completed
                                                      │
                                              (biller_refused)
                                                      │
                                                    failed ──release_funds──> refunded

funds_held ──release_funds──> refunded      (only when the process died before the send)
```

The transition table itself, copied from `states.py`:

| From | Event | To |
|---|---|---|
| `initiated` | `funds_held` | `funds_held` |
| `initiated` | `reject` | `rejected` |
| `funds_held` | `sent_to_biller` | `sent_to_biller` |
| `funds_held` | `release_funds` | `refunded` |
| `sent_to_biller` | `biller_completed` | `completed` |
| `sent_to_biller` | `biller_failed` | `failed` |
| `sent_to_biller` | `biller_timeout` | `unknown` |
| `unknown` | `biller_confirmed` | `completed` |
| `unknown` | `biller_refused` | `failed` |
| `failed` | `release_funds` | `refunded` |

Anything else raises `IllegalTransition`. `completed`, `rejected` and `refunded`
have no outgoing rows, so they are terminal. `failed` is in the table only so a
refusal can pass through it: `OutcomeApplier._fail()` releases the hold and
immediately applies `release_funds`, in the same transaction, so a payment the
biller refused is stored as **`refunded`**, not `failed`.

`funds_held --release_funds--> refunded` is the same idea one step earlier: a
payment that was held and then abandoned before the send never reached the
biller, so its hold is given back and it ends `refunded`. Only
`RequeryService.recover_orphaned_holds()` takes that edge.

`TERMINAL_STATES` in `payment_processing/service.py` is
(`completed`, `failed`, `rejected`, `refunded`) and is what the callback route
uses to ignore a repeat.

## One payment, step by step

`PaymentService.create()` in `payment_processing/service.py`, reached from
`POST /payments`:

1. **Request hash.** SHA-256 over the canonical JSON of `customer_id`,
   `service_id`, `amount`, `customer_inputs` and `agent_id`.
2. **Idempotency.** With an `Idempotency-Key`, look up the scoped record
   (`<customer id>:<key>`). Same hash: replay the stored response and stop.
   Different hash: `IdempotencyConflict` → HTTP 409. Details in
   [authentication-idempotency-resilience.md](authentication-idempotency-resilience.md#2-idempotency-keys-on-payment-creation).
3. **Validation.** The customer must exist (404), the service must exist and be
   active (404), its biller must exist and be active (404), and every
   `required_inputs` field of the service must be present and non-blank (422).
4. **Fee.** `FeeEngine.quote(adapter_key, amount, at=now)` returns the service
   fee, the total, the rule name and whether the promotion applied.
5. **The payment row.** Created in state `initiated` with reference
   `PL-<12 uppercase hex>`, `biller_key` = the biller's adapter key, `fee` = the
   quoted fee. Flushed, not committed.
6. **Remember the key.** The `idempotency_records` row is written right after the
   payment row, so a rejected or under-funded result is replayed too. A unique
   violation means a concurrent request won the race: roll back, read the
   winner, replay it or answer 409.
7. **The wallet.** `_wallet_for_payer()` calls
   `wallet_for_owner(customer | agent, id)`. A customer registered with
   `POST /customers` has no wallet until one is opened, and there is nowhere to
   hold the money until then: that is a **409** "The payer has no wallet yet.
   Open one with POST /wallets and try again. Nothing was charged." No payment
   row is written. The lookup runs before the payment row so a refused request
   leaves nothing behind.
8. **Fraud chain.** `FraudChain.evaluate` runs four checks in order and stops at
   the first rejection: blocked account (status or `blocked_until`), single
   payment range from `config/limits.yaml`, daily limit for the customer's
   verification level, velocity (`config/fraud.yaml`: more than 5 payments in
   60 s). The queries exclude the payment being created and every `rejected`
   payment, and count the current one as one.
9. **Rejection.** `initiated --reject--> rejected`, one audit row with the
   reason, and if the check asked for it `customers.blocked_until = now + 10 min`
   plus a second audit row. The route answers **201** with
   `state: "rejected"` and the reason; a rejected payment is a stored fact, not
   an HTTP error.
10. **The hold.** `WalletService.hold(wallet, amount + fee)` locks the wallet row
    (`SELECT … FOR UPDATE`), recomputes the balance from the ledger, and refuses
    when `available < amount + fee`. `InsufficientFunds` rejects the payment the
    same way ("Insufficient funds"). Nothing is sent to the biller.
11. **`funds_held`, committed.** The money is now reserved and durable.
12. **`sent_to_biller`, committed.** Committed separately, so the row shows the
    payment left the building even if the next step dies.
13. **The biller call.** `BillerCallGuard.pay(adapter_key, adapter.pay(...))`:
    retried only when the biller contract is idempotent by reference
    (`payment_retry_safe`), and failed fast while the breaker is open.
    - `CircuitOpenError` → `PaymentResult(UNKNOWN, None, "Biller is failing fast:
      the circuit breaker is open")`.
    - any `BillerIntegrationError` → `PaymentResult(UNKNOWN, None, "Biller
      response could not be read")`.
14. **The attempt row.** One `payment_attempts` row with `result` = the outcome
    word (`completed`, `failed`, `unknown`, `accepted`).
15. **Apply the outcome.** `OutcomeApplier.apply()` moves the state, moves the
    money, writes the audit row and publishes the event, then the transaction
    commits and the response is stored on the idempotency row.

## The hold, and what settlement does with it

The hold is `amount + fee`: the customer's wallet must cover the bill and the
service fee before anything is sent to a biller. Settlement is the moment the
hold becomes a real debit, and it happens in one of three ways.

| Outcome | Ledger | State | Money after |
|---|---|---|---|
| `completed` | `capture(amount + fee)` | `completed` | The hold is consumed: `total` drops by the payment, `held` back to 0. If the payment has an `agent_id`, `credit_commission(40% of fee)` goes to the agent's wallet in the same transaction. |
| `failed` | `release(amount + fee)`, then `release_funds` | `refunded` | The hold is released: `total` unchanged, `held` back to 0, `available` restored. |
| `unknown` | nothing | `unknown` | The money stays held. It is not refunded automatically. |
| `accepted` | nothing | stays `sent_to_biller` | Asynchronous billers (TopUpNet) answer "accepted"; the payment waits for the callback. |

Every branch writes an audit row (`Payment completed`, `Payment failed; hold
released: <reason>`, `Biller did not answer in time; payment is Unknown`) and
publishes `PaymentCompleted`, `PaymentFailed` or `PaymentUnknown` to the outbox.
A payment whose outcome word maps to no event (for example `accepted` in state
`sent_to_biller`) simply keeps its state and publishes nothing.

## Re-query: what happens to `unknown`

`RequeryService` (`payment_processing/requery.py`) is driven by
`worker-requery`, which polls every `events.poll_interval_seconds` (1 s).

- The offsets are `biller.requery_minutes` from `config/timeouts.yaml`: **1, 5
  and 15 minutes**.
- `next_due(payment)` finds the first attempt with result `unknown`, counts the
  attempts whose result starts with `query_`, and returns
  `unknown_attempt_time + offsets[already_queried]`. Once three queries have been
  made it returns `None` and the payment is left alone.
- A due payment is queried through the guard (a re-query is read-only, so it is
  retried), and the result is stored as `query_<outcome>` in
  `payment_attempts`. A biller error is recorded as `query_unknown`.
- The outcome is then applied exactly like a first call: `completed` captures,
  `failed` releases and ends `refunded`, `unknown` leaves it where it is.
- The offsets are measured from the original `unknown` attempt, not from the
  previous query. If a query runs late, the next offset can already be due, and
  the following tick runs it immediately.

### Recovery of a payment stuck in `funds_held`

The same worker runs one pass before the re-query pass:
`RequeryService.recover_orphaned_holds()`, called from `run_due()`.

- It selects every payment in `funds_held` whose `created_at` is older than the
  **first re-query offset** (1 minute). The two commits that lead to the biller
  call happen milliseconds apart, so a payment that is still `funds_held` after
  a minute was left there by a process that died before the send.
- The biller call is only made *after* the `sent_to_biller` commit, so such a
  payment provably never reached the biller: the worker releases the hold, moves
  the payment `funds_held --release_funds--> refunded`, writes the audit row
  `Payment never reached the biller: the process stopped after the hold, so the
  hold was released` and publishes `PaymentFailed`.
- `sent_to_biller` is not swept. An asynchronous biller answers `accepted` and
  the payment waits there for a callback, so a worker cannot tell a crashed send
  from a pending one; those are resolved by the callback or a settlement file.

A callback can beat the re-query. `POST /billers/{key}/callbacks` looks the
payment up by `(biller_reference, biller_key)`, and:

- a terminal payment (or any state the outcome cannot move) is **ignored**, with
  an audit row `Duplicate callback ignored: <outcome>` and the payment returned
  unchanged;
- otherwise it records a `callback_<outcome>` attempt and applies the outcome.

The callback status words are mapped in `payment_processing/api.py`:
`paid`/`completed`/`success` → completed, `failed`/`refused`/`rejected` → failed,
`unknown`/`processing` → unknown. Anything else is 422.

## Refunds

Two different things are called a refund here, and they are not the same path.

**1. The automatic hold release on a refused payment** is part of the state
machine (`failed --release_funds--> refunded`) and happens without a human. The
money was never taken, so nothing is credited back.

**2. A refund of a completed payment** is a request a human approves:

```text
POST /payments/{reference}/refund-requests   (customer or admin, own payment)
    -> only when state = completed, else 409
    -> one refund_requests row, status pending
POST /admin/refund-requests/{id}/review      (admin token)
    -> approve: WalletService.refund(amount + fee) credits the customer wallet
       once; a second approval raises AlreadyRefunded -> 409
    -> status approved or rejected, reviewed_at, reviewed_by, one audit row
```

A refund credits the ledger; it does **not** change `payments.state`, which stays
`completed`. The payment history therefore shows a completed payment and a
refund entry in the wallet ledger, not a `refunded` state. Partial refunds are
not supported: the amount is always `amount + fee`, and a payment can be
refunded at most once (checked by looking for an existing `refund` entry with
that `payment_id`).

## Reconciliation

`ReconciliationService.run(biller_key, settlement_text)` is called from
`POST /admin/reconciliation/runs`. The file is `reference,status` per line, with
an optional `reference` header line; the paid and failed status words come from
`config/reconciliation.yaml` (`paid`, `completed` / `failed`, `refused`).

| PayLink state | File says paid | File says failed |
|---|---|---|
| `unknown` | resolves to `completed` (capture) | resolves to `refunded` (release) |
| `failed` or `refunded` | **flagged** as a difference, nothing changes | matches, nothing to do |
| `completed` | matches, nothing to do | **flagged** as a difference, nothing changes |
| any other | flagged as an unknown status word | flagged |

A reference in the file that PayLink does not know is flagged too. Each run is a
`settlement_runs` row (`matched` or `differences_found`) with one
`reconciliation_items` row per difference, and any `reconciliation_watches` row
for a payment in the file is marked `resolved`. PayLink never rewrites the
history of a payment it already failed; a human decides.

## Failure paths, all of them

| What happens | Where it is decided | Payment state | Money |
|---|---|---|---|
| Account blocked, or inside the velocity block | `fraud.BlockedAccountCheck` | `rejected` | none held |
| Amount outside 5.00–10,000.00 EGP | `fraud.SinglePaymentLimitCheck` | `rejected` | none held |
| Daily total would exceed the level's limit | `fraud.DailyLimitCheck` | `rejected` | none held |
| More than 5 payments in 60 s | `fraud.VelocityCheck` | `rejected`, account blocked 10 min | none held |
| Wallet cannot cover `amount + fee` | `WalletService.hold` | `rejected` | none held |
| The payer has no wallet | `PaymentService._wallet_for_payer` | no row is created (409) | none |
| Missing required input | `PaymentService._check_inputs` | no row is created (422) | none |
| Unknown customer, service or biller | `PaymentService.create` | no row is created (404) | none |
| Biller refuses | adapter → `failed` outcome | `refunded` | hold released |
| Biller does not answer in 10 s | adapter returns `UNKNOWN` | `unknown` | held |
| Biller answers 4xx | `BillerProtocolError` → `UNKNOWN` | `unknown` | held |
| Connection refused | `BillerUnavailableError`, retried, then `UNKNOWN` | `unknown` | held |
| Circuit breaker open | `BillerCallGuard` raises before calling | `unknown` ("failing fast") | held |
| Biller answers `accepted` (async) | adapter → `accepted` | `sent_to_biller` until the callback | held |
| Duplicate callback | `handle_callback` terminal check | unchanged | unchanged |
| Callback for an unknown reference | `handle_callback` | 404, nothing changes | none |
| Re-query confirms payment | `OutcomeApplier` | `completed` | captured |
| Re-query confirms refusal | `OutcomeApplier` | `refunded` | released |
| Settlement file resolves `unknown` | `ReconciliationService` | `completed` or `refunded` | captured or released |
| Settlement file disagrees with a final state | `ReconciliationService` | unchanged, flagged | unchanged |
| Refund approved | `POST /admin/refund-requests/{id}/review` | stays `completed` | wallet credited once |

## Where the numbers live

| Number | Value | File |
|---|---|---|
| Live biller timeout | 10 s | `config/timeouts.yaml` → `biller.live_timeout_seconds` |
| Re-query offsets | 1, 5, 15 min | `config/timeouts.yaml` → `biller.requery_minutes` |
| Single payment range | 5.00 – 10,000.00 EGP | `config/limits.yaml` |
| Daily limits | 5,000.00 basic / 30,000.00 verified | `config/limits.yaml` |
| Velocity | 5 payments / 60 s → 10 min block | `config/fraud.yaml` |
| Retry and breaker | 3 attempts, 200 ms base, 20 s open | `config/resilience.yaml` |
| Settlement status words | paid/completed, failed/refused | `config/reconciliation.yaml` |
| Notification retries | 3 | `config/notifications.yaml` |

All of them are editable from the console (Settings, Fees) or by editing the
YAML, with no code change. See [operations.md](operations.md).
