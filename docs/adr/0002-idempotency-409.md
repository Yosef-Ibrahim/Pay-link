# ADR 0002 — Same idempotency key with different data returns 409

- Status: accepted
- Date: 2026-12-15

## Context

A slow mobile network can send the same payment twice (hard case 1). The client
sends an `Idempotency-Key` header. The key is scoped to the account that sends
it. Two cases must be told apart:

1. The same key and the same request data: a safe retry.
2. The same key and different request data: a client bug or a key reuse.

## Options considered

| Option | Pros | Cons |
|---|---|---|
| **A. Store the key and a request hash; same hash returns the first result, different hash returns HTTP 409 (chosen)** | A retry is safe; a changed request fails loudly and never charges a second amount | Clients must send a new key for a new payment; the payload hash must include every field that changes the payment |
| B. Same key always returns the first result, even with different data | Simple; no conflict path to handle | Hides a client bug: a customer could approve 100 EGP and the server returns an old 50 EGP payment; support cannot see the mismatch |
| C. Same key with different data starts a new payment or overwrites the old one | No conflict for the client | Breaks the purpose of the key and can charge twice; rejected |

## Decision

Store `account_id:key` with a SHA-256 hash of the canonical request payload in
`idempotency_records` (unique key).

- Same key and same hash: return the first payment and its state. No new
  charge and no new biller call.
- Same key and different hash: raise `IdempotencyConflict`, which the API
  returns as `HTTP 409 Conflict`.

The record is saved before the biller call, so a retry during a slow call
still finds the first payment.

## Consequences

- A repeated request never charges twice.
- A changed payload with an old key fails loudly instead of silently.
- Clients must send a new key for a new payment.
- The hash covers amount, service, customer and inputs; adding a field to the
  payload changes the hash, so old records may need a migration if the payload
  shape changes.
