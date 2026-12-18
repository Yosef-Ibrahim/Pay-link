# Postman Testing Guide

This guide tests the live PayLink API with Postman. The API uses JWT Bearer
tokens. Registration and login are public. Wallet, payment, inquiry, biller and
admin routes need a token.

## 1. Start the API

From the project folder:

```bash
docker compose -p paylinkauthverify up -d
```

Check that it is ready:

- `GET http://localhost:8000/health` returns `200`.
- `GET http://localhost:8000/ready` returns `200`.

Swagger UI is at `http://localhost:8000/docs`.

The admin account is seeded at startup from `ADMIN_NAME` and `ADMIN_PASSWORD`
in `.env`. If you change those values, restart the stack so the admin password
is updated.

## 2. Import the Collection and Environment

1. Open Postman.
2. Choose **Import** and import
   `API_TESTING/postman/Complete_API_Collection.json`.
3. Import `API_TESTING/postman/Test_Environment.json`.
4. Select **PayLink Test Environment** in the top-right selector.
5. Check these environment values:

| Variable | Use |
|---|---|
| `base_url` | `http://localhost:8000` |
| `user_name`, `user_mobile`, `user_password` | New test user for registration and login |
| `admin_name`, `admin_password` | Seeded admin values from `.env` (fill in `admin_password`) |
| `access_token` | Saved automatically by **Login User** |
| `admin_token` | Saved automatically by **Admin Login** |
| `service_id` | A seeded ElectroCo service id copied from `GET /billers` |
| `adapter_key`, `biller_key` | `electroco` by default |
| `idempotency_key` | Fixed key for payment retry tests (`pay-test-001`) |

Do not put real secrets in a committed file. Keep the admin password only in
your local Postman environment.

## 3. Authentication Rules

- `POST /auth/register` is public. It takes `name`, `mobile`, and `password`.
  It creates a `basic` user and opens a wallet automatically. It returns the
  user `id` and `wallet_id`.
- `POST /auth/login` is public. It takes `name` and `password` and returns
  `access_token`, a signed JWT with user id, role, and expiry.
- Unknown name and wrong password return the same `401` message:
  `Invalid name or password`.
- Protected routes need this header:
  `Authorization: Bearer <token>`.
- A missing, invalid, or expired token returns `401`.
- A normal user token on an admin route returns `403`.
- A normal user token on another user's resource returns `403`.
- Admin uses the same login endpoint. **Admin Login** in the collection saves
  the admin JWT to `admin_token`.
- Admin-only routes in the collection use `Authorization: Bearer {{admin_token}}`.
  Other protected routes use `Authorization: Bearer {{access_token}}`.
- Internal biller callbacks are public and marked `[Internal]`. Do not send a
  user token to them.
- The local `config/auth.yaml` has a very high login lockout limit so you can
  test freely. The normal project setting is 5 failed attempts, then a 15-minute
  lockout (`429`).

## 4. Quick Test Flow

Run these requests in order from the collection.

1. **Authentication → Register User**
   - Success: `201`.
   - The request script saves `customer_id` and `wallet_id`.
   - Error `409`: name or mobile already exists. Change `user_name` or
     `user_mobile`.
   - Error `422`: check mobile format (`01012345678` style) and password rules
     (at least 8 characters, upper case, lower case, and a digit).
2. **Authentication → Login User**
   - Success: `200`.
   - The request script saves `access_token`.
   - Click **Send** again after any login error, then copy the new token if
     needed.
3. **Users → Read Wallet**
   - Success: `200` with `total`, `held`, and `available`.
   - To test missing auth, disable the `Authorization` header and send again.
     Expect `401`.
4. **Users → Top Up Wallet**
   - Body: `{"amount":"500.00"}`.
   - Success: `201`.
5. **Main Features → List Billers**
   - Success: `200`.
   - Expand `electroco` (Electricity), open its service list, and copy the
     service `id` into the `service_id` environment variable.
   - Do not copy the `aquaco` service id unless your body uses `account_number`.
   - The required input depends on the biller:
     - `electroco` (Electricity): `meter_number`
     - `aquaco` (Water): `account_number`
     - `topupnet` (Mobile top-up): `phone`
6. **CRUD Operations → Create Payment**
   - Body for an ElectroCo service:
     `{"service_id":"{{service_id}}","amount":"100.00","customer_inputs":{"meter_number":"12345"}}`.
   - For an AquaCo service, use `{"account_number":"12345"}` instead of
     `{"meter_number":"12345"}`.
   - For a TopUpNet service, use `{"phone":"01012345678"}` instead.
   - Success: `201` when the wallet has enough funds.
   - The request script saves `payment_reference` and `biller_reference`.
   - Send the same request again with the same `Idempotency-Key`: you get the
     same payment, not a second charge.
   - Change the amount and send with the same key: you get `409`.
   - For a new payment, set a new value in `idempotency_key`.
7. **CRUD Operations → Read Payment** and **Read Payment History**
   - Success: `200`.
8. **Authentication → Admin Login**
   - Set `admin_password` in the environment to the `.env` admin password.
   - Success: `200`.
   - The request script saves `admin_token`.
9. **Admin → Read Config**
   - Success: `200`.
   - To check role blocking, temporarily change its `Authorization` header to
     `Bearer {{access_token}}` and send. Expect `403`. Change it back to
     `Bearer {{admin_token}}`.

## 5. Endpoint Reference

### Public endpoints

#### Health and readiness

- `GET {{base_url}}/health` → `200 {"status":"ok"}`
- `GET {{base_url}}/ready` → `200` when the database is ready; `503` when it is
  unavailable.

#### Register

- `POST {{base_url}}/auth/register`
- No Authorization header.
- Body:

```json
{"name":"{{user_name}}","mobile":"{{user_mobile}}","password":"{{user_password}}"}
```

- Success: `201` with `id`, `name`, `mobile`, `role` (`basic`), and `wallet_id`.
- Errors: `409` duplicate name/mobile or admin name; `422` bad mobile, weak
  password, missing field, or a role sent in the body.

#### Login

- `POST {{base_url}}/auth/login`
- No Authorization header.
- Body: `{"name":"{{user_name}}","password":"{{user_password}}"}`
- Success: `200` with `access_token`, `token_type`, `expires_in`, and `user`.
- Errors: `401 Invalid name or password`; `422` missing fields; `429` temporary
  lockout when the configured limit is reached.

#### Internal biller callback

- `POST {{base_url}}/billers/{{biller_key}}/callbacks`
- No Authorization header. This endpoint is for biller servers and is marked
  `[Internal]` in Swagger.
- Body: `{"reference":"{{biller_reference}}","status":"paid","message":"Payment completed"}`
- Success: `200`; unknown status: `422`; unknown payment: `404`.

### Customer and wallet endpoints

Registration already creates the customer record and wallet. Use the returned
`customer_id` and `wallet_id`.

#### Create a bare customer (admin only)

- `POST {{base_url}}/customers`
- Header: `Authorization: Bearer {{admin_token}}`
- Body: `{"verification_level":"basic"}` or `{"verification_level":"verified"}`
- Success: `201`. Normal users should use `/auth/register` instead.
- Errors: `401` missing/bad token; `403` user token; `422` bad level.

#### Read customer

- `GET {{base_url}}/customers/{{customer_id}}`
- Header: `Authorization: Bearer {{access_token}}`
- Success: `200`; another user's id gives `403`; missing gives `404`.

#### Upgrade customer (admin only)

- `POST {{base_url}}/customers/{{customer_id}}/verification`
- Header: `Authorization: Bearer {{admin_token}}`
- Body: `{"level":"verified"}`
- Success: `200`; other levels give `422`.

#### Block or unblock customer (admin only)

- `POST {{base_url}}/admin/customers/{{customer_id}}/block`
- Header: `Authorization: Bearer {{admin_token}}`
- Body: `{"blocked":true}` or `{"blocked":false}`
- Success: `200`.

#### Open wallet (idempotent)

- `POST {{base_url}}/wallets`
- Header: `Authorization: Bearer {{access_token}}`
- Body: `{"owner_type":"customer","owner_id":"{{customer_id}}"}`
- Success: `201`; if the wallet exists, it returns the existing wallet.
- A normal user can open only their own customer wallet. Another owner gives
  `403`.

#### Read wallet

- `GET {{base_url}}/wallets/{{wallet_id}}`
- Header: `Authorization: Bearer {{access_token}}`
- Success: `200` with `total`, `held`, and `available`.
- Errors: `401` missing token; `403` another user's wallet; `404` missing
  wallet; `422` bad UUID.

#### Top up wallet

- `POST {{base_url}}/wallets/{{wallet_id}}/top-ups`
- Header: `Authorization: Bearer {{access_token}}`
- Body: `{"amount":"500.00"}`
- Success: `201` with the new balance.
- Errors: `422` zero/negative/too many decimals; `403` another user's wallet;
  `404` missing wallet.

#### Read wallet ledger

- `GET {{base_url}}/wallets/{{wallet_id}}/ledger`
- Header: `Authorization: Bearer {{access_token}}`
- Success: `200` array with `entry_type`, `amount`, `created_at`, and
  `description`.

### Biller and service endpoints

#### List billers

- `GET {{base_url}}/billers`
- Header: `Authorization: Bearer {{access_token}}`
- Success: `200` array. Seeded billers are `electroco`, `aquaco`, and
  `topupnet`. Copy a service `id` into `service_id`.

#### Get biller

- `GET {{base_url}}/billers/{{adapter_key}}`
- Header: `Authorization: Bearer {{access_token}}`
- Success: `200`; unknown key: `404`.

#### Create biller (admin only)

- `POST {{base_url}}/admin/billers`
- Header: `Authorization: Bearer {{admin_token}}`
- Body: `{"name":"Audit Biller","adapter_key":"audit-biller"}`
- Success: `201`; duplicate: `409`.

#### Update biller (admin only)

- `PATCH {{base_url}}/admin/billers/{{adapter_key}}`
- Header: `Authorization: Bearer {{admin_token}}`
- Body: `{"name":"ElectroCo","active":true}`
- Success: `200`.

#### Create biller service (admin only)

- `POST {{base_url}}/admin/billers/{{adapter_key}}/services`
- Header: `Authorization: Bearer {{admin_token}}`
- Body:

```json
{"name":"Manual Test Service","minimum_amount":"5.00","maximum_amount":"10000.00","required_inputs":[{"field_name":"meter_number","data_type":"string"}]}
```

- Success: `201`; duplicate or invalid range: `409` or `422`.
- The request script saves the new service `id` to `service_id`.

#### Update service (admin only)

- `PATCH {{base_url}}/admin/services/{{service_id}}`
- Header: `Authorization: Bearer {{admin_token}}`
- Body: `{"name":"Electricity","active":true}`
- Success: `200`; missing: `404`.

### Inquiry and payment endpoints

#### Inquiry

- `POST {{base_url}}/inquiries`
- Header: `Authorization: Bearer {{access_token}}`
- Body: `{"biller_key":"electroco","customer_inputs":{"meter_number":"12345"}}`
- Success: `200` with `amount`, `service_fee`, `total`, and
  `biller_reference`.
- Errors: `401` missing token; `404` unknown biller; `502` biller failure.

#### Create payment

- `POST {{base_url}}/payments`
- Headers:
  - `Authorization: Bearer {{access_token}}`
  - `Idempotency-Key: {{idempotency_key}}`
- Body:

```json
{"service_id":"{{service_id}}","amount":"100.00","customer_inputs":{"meter_number":"12345"}}
```

- This body uses an ElectroCo service. `customer_inputs` must match the service:
  - `electroco` (Electricity): `meter_number`
  - `aquaco` (Water): `account_number`
  - `topupnet` (Mobile top-up): `phone`
- If the response says `Missing required inputs: account_number`, you selected
  an AquaCo service. Copy an ElectroCo service id, or change `customer_inputs`
  to `{"account_number":"12345"}`.
- Success: `201` with state `completed` when the wallet has enough funds.
- A normal user pays from the token user only. Do not send another
  `customer_id`; it returns `403`.
- Admin can pay for a customer created by `POST /customers`. Add
  `"customer_id":"<customer_id>"` to the body. Without `customer_id`, admin
  pays from the admin's own wallet. If that wallet has no money, the response
  has state `rejected` and reason `Insufficient funds`.
- Example admin body for a customer with a funded wallet:

```json
{"customer_id":"<customer_id>","service_id":"{{service_id}}","amount":"100.00","customer_inputs":{"meter_number":"12345"}}
```

- Use a new `Idempotency-Key` for a new customer or a new body.
- Repeat with the same `Idempotency-Key` and same body to get the original
  result.
- Reuse the same key with different data to get `409`.
- Other errors: `401` missing token; `404` unknown service; `422` bad input or
  limit rule.

#### Read payment

- `GET {{base_url}}/payments/{{payment_reference}}`
- Header: `Authorization: Bearer {{access_token}}`
- Success: `200`; another user's payment gives `403`; unknown gives `404`.

#### Read payment history

- `GET {{base_url}}/payments/{{payment_reference}}/history`
- Header: `Authorization: Bearer {{access_token}}`
- Success: `200` with payment, attempts, and audit entries.

#### Request refund

- `POST {{base_url}}/payments/{{payment_reference}}/refund-requests`
- Header: `Authorization: Bearer {{access_token}}`
- Body: `{"reason":"Paid twice"}`
- Success: `201` for a completed payment. The request script saves
  `refund_request_id`.
- Errors: `401` missing token; `403` another user's payment; `404` missing
  payment; `409` payment not completed or refund already exists.

#### Review refund (admin only)

- `POST {{base_url}}/admin/refund-requests/{{refund_request_id}}/review`
- Header: `Authorization: Bearer {{admin_token}}`
- Body: `{"approve":true,"reviewer":"support"}`
- Success: `200`. Approval credits the customer wallet.

### Admin, report, and reconciliation endpoints

All routes below need `Authorization: Bearer {{admin_token}}`.

#### Create agent

- `POST {{base_url}}/admin/agents`
- Body: none
- Success: `201`; the request script saves `agent_id`.

#### Get agent

- `GET {{base_url}}/admin/agents/{{agent_id}}`
- Success: `200`; missing: `404`.

#### Read configuration

- `GET {{base_url}}/admin/config`
- Success: `200` with fees and limits.

#### Update limits

- `PATCH {{base_url}}/admin/config/limits`
- Body:

```json
{"single_payment":{"minimum":"10.00","maximum":"500.00"},"daily":{"basic":"2500.00","verified":"20000.00"}}
```

- Success: `200`; invalid range or missing change: `422`.

#### Update fees

- `PATCH {{base_url}}/admin/config/fees`
- Body: `{"commission_rate":"0.10"}`
- Success: `200`; out-of-range negative or above 1: `422`.

#### Daily report

- `GET {{base_url}}/admin/reports/daily`
- Optional query: `?date=2026-12-18` (UTC date, `YYYY-MM-DD`).
- Success: `200`; bad date: `422`.

#### Start reconciliation run

- `POST {{base_url}}/admin/reconciliation/runs`
- Body: `{"biller_key":"electroco","settlement_file":"reference,status\n{{payment_reference}},paid\n"}`
- Success: `201`; the request script saves `reconciliation_run_id`.
- Bad biller or settlement file: `404` or `422`.

#### Get reconciliation run

- `GET {{base_url}}/admin/reconciliation/runs/{{reconciliation_run_id}}`
- Success: `200`; missing: `404`.

## 6. Common Errors and Fixes

| Status | Meaning | Fix |
|---|---|---|
| `401` | Missing, invalid, or expired token; or wrong login | Run **Login User** or **Admin Login** again. Check the `Authorization` header uses `Bearer <token>`. |
| `403` | Token role or owner does not allow this action | Use `admin_token` for admin routes. Use the owner's token for customer and wallet routes. |
| `404` | Unknown id, reference, or biller | Copy the saved environment value again. |
| `409` | Duplicate name/mobile, idempotency conflict, or duplicate refund | Change the user or idempotency key, or use a new payment. |
| `422` | Field validation failed | Check the body examples above. Use an Egyptian mobile such as `01012345678` and a strong password. |
| `429` | Too many failed logins | Wait for the lockout time in `config/auth.yaml`. Local testing uses a very high limit. |

If admin login fails after changing `.env`, restart the stack. The admin account
is seeded or updated only at startup.

## 7. Mock Biller Endpoints

Mock services are only reachable inside the Compose network.

- ElectroCo: `http://mock-electroco:8000`
- AquaCo: `http://mock-aquaco:8000`
- TopUpNet: `http://mock-topupnet:8000`

ElectroCo v2 requests require `X-Signature`. The signature is HMAC-SHA256 over
`METHOD\nPATH\n` plus the exact request body, using
`ELECTROCO_V2_SIGNING_SECRET`.
