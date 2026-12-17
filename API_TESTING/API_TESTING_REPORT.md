# API Testing Report

## Executive Result

- Application routes discovered: 31
- Mock-biller routes discovered: 13
- Framework documentation routes discovered: 3
- Total HTTP routes discovered: 47
- Live HTTP requests executed: 92
- Live PASS: 92
- Live FAIL: 0
- Live BLOCKED: 0
- Existing automated tests: 143 PASS
- Existing automated test FAIL: 0
- Bugs fixed: 1 (payment request with no wallet now returns HTTP 404 rather than 500)

## Services

All Compose services were running and healthy during the final audit:

- API
- PostgreSQL
- ElectroCo mock
- AquaCo mock
- TopUpNet mock
- Notifications worker
- Reconciliation worker
- Re-query worker

The project contains no frontend. Communication is direct HTTP to `http://localhost:8000`.

## Database Verification

Direct PostgreSQL counts were queried after live testing:

| Table | Rows |
|---|---:|
| customers | 5 |
| agents | 3 |
| wallets | 4 |
| ledger_entries | 13 |
| payments | 3 |
| payment_attempts | 3 |
| refund_requests | 3 |
| settlement_runs | 3 |
| billers | 4 |
| biller_services | 4 |

Created wallet, ledger, payment, refund, catalog, and reconciliation data was persisted. The live audit also verified wallet balances and ledger entries through API reads.

## Test Categories Executed

- Health/readiness
- Customer and agent operations
- Wallet, top-up, and ledger operations
- Biller catalog CRUD
- Inquiry and payment flows
- Callback handling
- Refund request/review
- Reconciliation runs
- Daily reports
- Fee/limit configuration
- Invalid UUIDs and malformed/empty values
- Missing and invalid admin tokens
- SQL-injection-style URL/body probes
- Cross-resource access checks
- Mock-biller success paths

## Security and Authorization Findings

No SQL-injection-style probe succeeded. No injected query executed as SQL.

The application has no customer login, JWT issuance, refresh, or logout mechanism. Customer, wallet, payment, inquiry, and callback routes are therefore unauthenticated. For a production system this is a broken-access-control risk and should be addressed with customer identity and authorization; it is a documented architecture gap rather than a code defect introduced or fixed by this audit.

Admin routes are protected by `X-Admin-Token`. Missing and invalid tokens returned `401`.

## Status Definitions

- PASS: request executed and observed status/body matched the intended result.
- FAIL: request executed but produced an unexpected status or body.
- BLOCKED: request could not run because of environment or missing prerequisites.
