# Postman Testing Guide

## 1. Import the Collection

1. Open Postman.
2. Choose **Import**.
3. Import `postman/Complete_API_Collection.json`.
4. Import `postman/Test_Environment.json`.
5. Select **PayLink Test Environment**.
6. Set `base_url` to `http://localhost:8000`.
7. Set `admin_token` to the value of `PAYLINK_ADMIN_TOKEN` in `.env`.
8. Start the stack with `docker compose up --build -d`.

Do not expose or commit the real admin token.

## 2. Recommended First Request

Run **POST `/customers`**:

1. Select **POST**.
2. Enter `{{base_url}}/customers`.
3. Set **Body → raw → JSON**:

```json
{"verification_level":"basic"}
```

4. Click **Send**.
5. Success is `201` with `id`, `verification_level`, and `status`.
6. Copy `id` into the Postman `customer_id` environment variable.

## 3. Main Endpoint Examples

### Health

- GET `{{base_url}}/health`
- Headers: none
- Success: `200 {"status":"ok"}`
- Failure: connection refusal means the API is stopped.

### Ready

- GET `{{base_url}}/ready`
- Headers: none
- Success: `200 {"status":"ready","database":"ok"}`
- Failure: `503 {"detail":"Database is unavailable"}`

### Create customer

- POST `{{base_url}}/customers`
- Body: `{"verification_level":"basic"}`
- Success: `201`
- Errors: `422` for an unsupported verification level
- Database: row appears in `customers`

### Get customer

- GET `{{base_url}}/customers/{customer_id}`
- Change `customer_id` to the created ID
- Success: `200`
- Errors: `404 Customer not found`, `422` invalid UUID

### Upgrade customer

- POST `{{base_url}}/customers/{customer_id}/verification`
- Body: `{"level":"verified"}`
- Success: `200`
- Errors: `422` for a level other than `verified`

### Block/unblock customer

- POST `{{base_url}}/admin/customers/{customer_id}/block`
- Header: `X-Admin-Token: {{admin_token}}`
- Body: `{"blocked":true}` or `{"blocked":false}`
- Success: `200`
- Errors: `401 Invalid administrator credentials`

### Create agent

- POST `{{base_url}}/admin/agents`
- Header: `X-Admin-Token`
- Body: none
- Success: `201`
- Copy `id` to `agent_id`

### Get agent

- GET `{{base_url}}/admin/agents/{agent_id}`
- Header: `X-Admin-Token`
- Success: `200`; nonexistent: `404`

### Open wallet

- POST `{{base_url}}/wallets`
- Body: `{"owner_type":"customer","owner_id":"{{customer_id}}"}`
- Success: `201`
- Duplicate owner wallet: the existing wallet is returned
- Copy `id` to `wallet_id`

### Get wallet

- GET `{{base_url}}/wallets/{wallet_id}`
- Success: `200` with `total`, `held`, and `available`
- Errors: `404 Wallet not found`, `422` invalid UUID

### Top up wallet

- POST `{{base_url}}/wallets/{wallet_id}/top-ups`
- Body: `{"amount":"500.00"}`
- Success: `201`
- Errors: `422` zero/negative/too many decimal places; `404` missing wallet
- Database: wallet ledger gains a `top_up` entry

### Get wallet ledger

- GET `{{base_url}}/wallets/{wallet_id}/ledger`
- Success: `200` array with `entry_type`, `amount`, `created_at`, and `description`

### List billers

- GET `{{base_url}}/billers`
- Success: `200` array
- Seed billers are `electroco`, `aquaco`, and `topupnet`

### Get biller

- GET `{{base_url}}/billers/{adapter_key}`
- Success: `200`; unknown: `404`

### Create biller

- POST `{{base_url}}/admin/billers`
- Header: `X-Admin-Token`
- Body: `{"name":"Audit Biller","adapter_key":"audit-biller"}`
- Success: `201`; duplicate: `409`

### Update biller

- PATCH `{{base_url}}/admin/billers/electroco`
- Header: `X-Admin-Token`
- Body: `{"name":"ElectroCo","active":true}`
- Success: `200`

### Create biller service

- POST `{{base_url}}/admin/billers/electroco/services`
- Header: `X-Admin-Token`
- Body:

```json
{"name":"Electricity","minimum_amount":"5.00","maximum_amount":"10000.00","required_inputs":[{"field_name":"meter_number","data_type":"string"}]}
```

- Success: `201`; duplicate/invalid range: `409` or `422`
- Copy `id` to `service_id`

### Update service

- PATCH `{{base_url}}/admin/services/{service_id}`
- Header: `X-Admin-Token`
- Body: `{"name":"Electricity","active":true}`
- Success: `200`; missing: `404`

### Inquiry

- POST `{{base_url}}/inquiries`
- Body: `{"biller_key":"electroco","customer_inputs":{"meter_number":"12345"}}`
- Success: `200` with `amount`, `service_fee`, `total`, and `biller_reference`
- Unknown biller: `404`; integration failure: `502`

### Create payment

- POST `{{base_url}}/payments`
- Header: `Idempotency-Key: use-a-unique-value`
- Body:

```json
{"customer_id":"{{customer_id}}","service_id":"{{service_id}}","amount":"100.00","customer_inputs":{"meter_number":"12345"},"agent_id":null}
```

- Success: `201`
- Missing input: `422`; unknown customer/service: `404`; changed data with repeated key: `409`
- Copy `reference` to `payment_reference`

### Get payment

- GET `{{base_url}}/payments/{payment_reference}`
- Success: `200`; unknown: `404`

### Get payment history

- GET `{{base_url}}/payments/{payment_reference}/history`
- Success: `200` with payment, attempts, and audit entries

### Refund request

- POST `{{base_url}}/payments/{payment_reference}/refund-requests`
- Body: `{"reason":"Paid twice"}`
- Success: `201` only for completed payments
- Errors: `404` missing payment, `409` payment not completed

### Review refund

- POST `{{base_url}}/admin/refund-requests/{request_id}/review`
- Header: `X-Admin-Token`
- Body: `{"approve":true,"reviewer":"support"}`
- Approved refund credits the customer wallet

### Callback

- POST `{{base_url}}/billers/electroco/callbacks`
- Body: `{"reference":"{{biller_reference}}","status":"paid","message":"Payment completed"}`
- Success: `200`
- Unknown status: `422`; unknown payment: `404`

### Daily report

- GET `{{base_url}}/admin/reports/daily?date=2026-12-17`
- Header: `X-Admin-Token`
- Success: `200`
- Invalid date: `422`

### Reconciliation

- POST `{{base_url}}/admin/reconciliation/runs`
- Header: `X-Admin-Token`
- Body: `{"biller_key":"electroco","settlement_file":"reference,status\n{{payment_reference}},paid\n"}`
- Success: `201`
- Invalid/unknown biller or bad settlement file: `404` or `422`

### Get reconciliation run

- GET `{{base_url}}/admin/reconciliation/runs/{run_id}`
- Header: `X-Admin-Token`
- Success: `200`; missing: `404`

### Get configuration

- GET `{{base_url}}/admin/config`
- Header: `X-Admin-Token`
- Success: `200` with fees and limits

### Update limits

- PATCH `{{base_url}}/admin/config/limits`
- Header: `X-Admin-Token`
- Body: `{"single_payment":{"minimum":"10.00","maximum":"500.00"},"daily":{"basic":"2500.00","verified":"20000.00"}}`
- Success: `200`; invalid range or missing change: `422`

### Update fees

- PATCH `{{base_url}}/admin/config/fees`
- Header: `X-Admin-Token`
- Body: `{"commission_rate":"0.10"}`
- Success: `200`; out-of-range negative or >1: `422`

## Mock Biller Endpoints

Mock services are only reachable inside the Compose network.

- ElectroCo: `http://mock-electroco:8000`
- AquaCo: `http://mock-aquaco:8000`
- TopUpNet: `http://mock-topupnet:8000`

ElectroCo v2 requests require `X-Signature`. The signature is HMAC-SHA256 over `METHOD\nPATH\n` plus the exact request body, using `ELECTROCO_V2_SIGNING_SECRET`.
