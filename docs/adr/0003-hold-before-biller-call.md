# ADR 0003 — Hold funds before the biller call, release on failure

- Status: accepted
- Date: 2026-12-15

## Context

PayLink calls a biller and only then learns the result. If money is taken
after the call, a customer can spend the same balance twice. If money is taken
before the call, a refusal or a timeout must not lose it.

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
