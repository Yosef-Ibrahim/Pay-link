# ADR 0003 — Hold funds before the biller call, release on failure

- Status: accepted
- Date: 2026-12-15

## Context

PayLink calls a biller and only then learns the result. If money is taken
after the call, a customer can spend the same balance twice. If money is taken
before the call, a refusal or a timeout must not lose it.

## Options considered

| Option | Pros | Cons |
|---|---|---|
| **A. Hold `amount + fee` before the biller call; capture on success, release on refusal; keep the hold on timeout (chosen)** | Money cannot be spent twice; a timeout never loses the customer's money; the ledger shows held and available separately | One extra ledger state (`hold`) and a release path to test |
| B. Call the biller first, then take the money | No hold state while the biller works | Two parallel payments can both pass the balance check and overdraw the wallet; if the balance drops after the biller confirms, the biller was paid with no money taken |
| C. Capture immediately before the call and refund on every failure | Balance check is simple | A refusal or timeout needs an automatic refund; the brief says `Unknown` is never refunded automatically, and a refund for a timeout could pay the biller and return the money |

## Decision

1. After the fraud checks pass, write a `hold` ledger entry for `amount + fee`
   before any biller call.
2. Biller confirms: write a `capture` entry. The hold becomes a real charge.
3. Biller refuses: write a `release` entry and move the payment to `Refunded`.
4. Biller does not answer in the live timeout: keep the hold, move the payment
   to `Unknown`, and re-query after 1, 5 and 15 minutes. Release only after a
   confirmed refusal or a settlement file that says the payment failed.

The balance is never stored. `available = total - held`, and both come from
the ledger entries.

## Consequences

- Money can never be spent twice.
- A timeout leaves money held, and the customer is told the payment is being
  processed.
- An `Unknown` payment is never refunded automatically.
- Every movement writes an audit record.
- `WalletService.hold()` must lock the wallet row first; the parallel-hold
  test (hard case 4) proves that one of two holds is rejected when the
  available balance covers only one.
