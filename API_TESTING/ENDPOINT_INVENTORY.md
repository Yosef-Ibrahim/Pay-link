# PayLink Endpoint Inventory

## Technology and Runtime

- Backend: Python 3.12, FastAPI, Uvicorn
- Database: PostgreSQL 16 with SQLAlchemy 2 and Alembic
- Authentication: static `X-Admin-Token` for administrator routes; no customer JWT/login system exists in this project
- Base URL: `http://localhost:8000`
- Interactive docs: `http://localhost:8000/docs`
- Frontend: no frontend application is present

## Application API Routes

| # | Method | Path | Folder | Auth |
|---|---|---|---|---|
| 1 | GET | `/health` | Other | None |
| 2 | GET | `/ready` | Other | None |
| 3 | POST | `/customers` | Users | None |
| 4 | GET | `/customers/{customer_id}` | Users | None |
| 5 | POST | `/customers/{customer_id}/verification` | Users | None |
| 6 | POST | `/admin/customers/{customer_id}/block` | Admin | `X-Admin-Token` |
| 7 | POST | `/admin/agents` | Admin | `X-Admin-Token` |
| 8 | GET | `/admin/agents/{agent_id}` | Admin | `X-Admin-Token` |
| 9 | POST | `/wallets` | Users | None |
| 10 | GET | `/wallets/{wallet_id}` | Users | None |
| 11 | POST | `/wallets/{wallet_id}/top-ups` | Users | None |
| 12 | GET | `/wallets/{wallet_id}/ledger` | Users | None |
| 13 | GET | `/billers` | Main Features | None |
| 14 | GET | `/billers/{adapter_key}` | Main Features | None |
| 15 | POST | `/admin/billers` | Admin | `X-Admin-Token` |
| 16 | PATCH | `/admin/billers/{adapter_key}` | Admin | `X-Admin-Token` |
| 17 | POST | `/admin/billers/{adapter_key}/services` | Admin | `X-Admin-Token` |
| 18 | PATCH | `/admin/services/{service_id}` | Admin | `X-Admin-Token` |
| 19 | GET | `/admin/config` | Admin | `X-Admin-Token` |
| 20 | PATCH | `/admin/config/limits` | Admin | `X-Admin-Token` |
| 21 | PATCH | `/admin/config/fees` | Admin | `X-Admin-Token` |
| 22 | POST | `/inquiries` | Main Features | None |
| 23 | POST | `/payments` | CRUD Operations | Optional `Idempotency-Key` |
| 24 | GET | `/payments/{reference}` | CRUD Operations | None |
| 25 | GET | `/payments/{reference}/history` | CRUD Operations | None |
| 26 | POST | `/payments/{reference}/refund-requests` | CRUD Operations | None |
| 27 | POST | `/admin/refund-requests/{request_id}/review` | Admin | `X-Admin-Token` |
| 28 | POST | `/billers/{biller_key}/callbacks` | Main Features | None |
| 29 | GET | `/admin/reports/daily` | Reports | `X-Admin-Token` |
| 30 | POST | `/admin/reconciliation/runs` | Reports | `X-Admin-Token` |
| 31 | GET | `/admin/reconciliation/runs/{run_id}` | Reports | `X-Admin-Token` |

## Mock Biller Routes

ElectroCo (7): `GET /health`, `POST /inquiries`, `POST /payments`, `GET /payments/{payment_reference}`, `POST /v2/inquiries`, `POST /v2/payments`, `GET /v2/payments/{biller_reference}`.

AquaCo (2): `GET /health`, `POST /soap` with XML `Inquiry`, `Payment`, or `Query` roots.

TopUpNet (4): `GET /health`, `POST /inquiries`, `POST /topups`, `GET /topups/{biller_reference}`.

## Framework Documentation Routes

| Method | Path | Purpose |
|---|---|---|
| GET | `/docs` | Swagger UI |
| GET | `/redoc` | ReDoc UI |
| GET | `/openapi.json` | OpenAPI 3 schema |

## Database Tables Verified

`customers`, `agents`, `wallets`, `ledger_entries`, `payments`, `payment_attempts`, `refund_requests`, `settlement_runs`, `billers`, `biller_services`, `audit_records`, `event_outbox`, `event_deliveries`.
