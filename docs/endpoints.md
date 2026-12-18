# PayLink API endpoints

See Swagger UI at `/docs` or the exported schema at `docs/openapi.json`.

## Public endpoints (no token)

| Method | Path | Auth | Purpose |
|---|---|---|---|
| POST | `/auth/register` | Public | Register a user (name, mobile, password) and open the wallet |
| POST | `/auth/login` | Public | Log in with name and password; returns Bearer JWT |
| GET | `/health` | Public | Liveness health check |
| GET | `/ready` | Public | Database readiness health check |
| POST | `/billers/{biller_key}/callbacks` | Public (internal) | Internal biller asynchronous callback; doc-only marked `[Internal]` |
| GET | `/docs`, `/redoc`, `/openapi.json` | Public in dev | API docs; disable with `PAYLINK_DOCS_ENABLED=false` or `docs.enabled` config |

## Protected endpoints

Legend: `user` = any authenticated user (`basic` role), `admin` = admin role only, `self` = owner or admin.
All protected endpoints return 401 for a missing, expired or invalid Bearer token and 403 for an insufficient role or another user's resource.

| Method | Path | Auth | Role | Notes |
|---|---|---|---|---|
| GET | `/billers` | Bearer | user | List active billers and services |
| GET | `/billers/{adapter_key}` | Bearer | user | Read one active biller |
| POST | `/inquiries` | Bearer | user | Bill amount, fee and total before paying |
| POST | `/customers` | Bearer | admin | Create a bare customer record (normal users register through `/auth/register`) |
| GET | `/customers/{customer_id}` | Bearer | self | Read customer; 403 for another user |
| POST | `/customers/{customer_id}/verification` | Bearer | admin | Upgrade customer to verified |
| POST | `/admin/customers/{customer_id}/block` | Bearer | admin | Block or unblock a customer |
| POST | `/wallets` | Bearer | self | Open own customer wallet (admin may open any; idempotent) |
| GET | `/wallets/{wallet_id}` | Bearer | self | Wallet total, held and available |
| POST | `/wallets/{wallet_id}/top-ups` | Bearer | self | Add a ledger top-up |
| GET | `/wallets/{wallet_id}/ledger` | Bearer | self | Wallet ledger entries |
| POST | `/payments` | Bearer + `Idempotency-Key` | user | Create a payment tied to the token user; 409 for key reuse with different data |
| GET | `/payments/{reference}` | Bearer | self | Payment state |
| GET | `/payments/{reference}/history` | Bearer | self | Attempts and audit trail |
| POST | `/payments/{reference}/refund-requests` | Bearer | self | Request refund for a completed payment |
| POST | `/admin/agents` | Bearer | admin | Create an agent |
| GET | `/admin/agents/{agent_id}` | Bearer | admin | Read an agent |
| POST | `/admin/billers` | Bearer | admin | Create a biller |
| PATCH | `/admin/billers/{adapter_key}` | Bearer | admin | Update or disable a biller |
| POST | `/admin/billers/{adapter_key}/services` | Bearer | admin | Add a service with required inputs |
| PATCH | `/admin/services/{service_id}` | Bearer | admin | Update a service |
| GET | `/admin/config` | Bearer | admin | Read fee and limit configuration |
| PATCH | `/admin/config/limits` | Bearer | admin | Update limits and persist YAML |
| PATCH | `/admin/config/fees` | Bearer | admin | Update fees and persist YAML |
| POST | `/admin/refund-requests/{request_id}/review` | Bearer | admin | Approve or reject a refund |
| GET | `/admin/reports/daily?date=YYYY-MM-DD` | Bearer | admin | Daily totals report |
| POST | `/admin/reconciliation/runs` | Bearer | admin | Start settlement reconciliation |
| GET | `/admin/reconciliation/runs/{run_id}` | Bearer | admin | Read a reconciliation run |
