# API testing guide

Set the base URL and test data:

```bash
BASE=http://localhost:8000
```

## Register

```bash
curl -i -X POST "$BASE/auth/register" \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Ahmed Hassan",
    "mobile": "01012345678",
    "password": "Strong#Pass1"
  }'
```

Success returns `201` with the user id, role `basic`, and `wallet_id`.
Duplicate name/mobile returns `409`; invalid mobile, weak password or missing fields return `422`.

## Login and use the token

```bash
curl -s -X POST "$BASE/auth/login" \
  -H "Content-Type: application/json" \
  -d '{"name": "Ahmed Hassan", "password": "Strong#Pass1"}'
```

Copy `access_token` from the response, then call a protected endpoint:

```bash
TOKEN=<access_token>
curl -i "$BASE/wallets/<wallet_id>" \
  -H "Authorization: Bearer $TOKEN"
```

Protected endpoints accept only `Authorization: Bearer <token>`. Missing, invalid or expired tokens return `401`.
Wrong password and unknown name return the same `401` message `Invalid name or password`.
Repeated failures return `429` for a temporary lockout.

## Admin login

The admin account is seeded at startup from `ADMIN_NAME` and `ADMIN_PASSWORD` in `.env`.

```bash
curl -s -X POST "$BASE/auth/login" \
  -H "Content-Type: application/json" \
  -d '{"name": "'"$ADMIN_NAME"'", "password": "'"$ADMIN_PASSWORD"'"}'

ADMIN_TOKEN=<admin access_token>
curl -i "$BASE/admin/config" \
  -H "Authorization: Bearer $ADMIN_TOKEN"
```

A normal user token gets `403` on admin endpoints.

## Payment with idempotency

```bash
curl -i -X POST "$BASE/payments" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: pay-7f3c2a9e-001" \
  -d '{
    "service_id": "<service_id>",
    "amount": "100.00",
    "customer_inputs": {"meter_number": "12345"}
  }'
```

Repeat with the same key and body to get the original result. Change the body with the same key to get `409`.

## Testing from Swagger UI

1. Open `http://localhost:8000/docs`.
2. Use `POST /auth/register` with **Try it out** to create an account (use a valid Egyptian mobile such as `01012345678` and a password that meets the rules).
3. Click the **Authorize** button (top right). Enter your account **name** in the username field and your **password** in the password field, then click **Authorize**. This uses the OAuth2 password flow at `/auth/login`.
4. Expand a protected endpoint such as `GET /wallets/{wallet_id}` or `POST /payments`, click **Try it out**, fill the pre-filled example values, and click **Execute**. Swagger sends `Authorization: Bearer <token>` automatically.
5. Public endpoints (`/auth/register`, `/auth/login`, `/health`, `/ready`, internal callbacks) show no lock icon; protected endpoints show the lock.
