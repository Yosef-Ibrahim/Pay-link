# ADR 0002 — Same idempotency key with different data returns 409

- Status: accepted
- Date: 2026-12-15

## Context

A slow mobile network can send the same payment twice (hard case 1). The client
sends an `Idempotency-Key` header. The key is scoped to the account that sends
it. Two cases must be told apart:

1. The same key and the same request data: a safe retry.
2. The same key and different request data: a client bug or a key reuse.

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
  payload changes the hash.
