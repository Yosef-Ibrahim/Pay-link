# PayLink End-to-End Postman Scenario

## Scenario A: Complete Payment Flow

1. Run `GET /health`; confirm `200 {"status":"ok"}`.
2. Run `GET /ready`; confirm PostgreSQL is ready.
3. Run `POST /customers` with a basic customer.
4. Save the returned `id` as `customer_id`.
5. Run `POST /customers/{customer_id}/verification` with `{"level":"verified"}`.
6. Run `POST /wallets` with customer owner and save `wallet_id`.
7. Run `POST /wallets/{wallet_id}/top-ups` with `500.00`.
8. Run `GET /wallets/{wallet_id}/ledger` and verify `top_up` exists.
9. Run `GET /billers/electroco` and copy the first service ID as `service_id`.
10. Run `POST /inquiries` with meter number `12345`.
11. Confirm `service_fee`, `total`, and biller reference.
12. Run `POST /payments` with a unique `Idempotency-Key`.
13. Save `reference` as `payment_reference`.
14. Run `GET /payments/{payment_reference}` and confirm the state.
15. Run `GET /payments/{payment_reference}/history`.
16. Run `GET /wallets/{wallet_id}` and verify hold/capture values and the updated balance.
17. Run `GET /wallets/{wallet_id}/ledger` and verify hold/capture entries.
18. Run `POST /payments/{payment_reference}/refund-requests`.
19. Save the returned refund request ID.
20. Run `POST /admin/refund-requests/{request_id}/review` with admin token and approval true.
21. Run `GET /wallets/{wallet_id}` and verify the approved refund was credited.

## Scenario B: Admin and Configuration

1. Run an admin request without `X-Admin-Token`; expect `401`.
2. Set `X-Admin-Token` to the `.env` value.
3. Run `GET /admin/config`.
4. Patch limits without changing existing values.
5. Patch fees without changing existing values.
6. Create an agent and save `agent_id`.
7. Open an agent wallet.
8. Create a test biller and service.
9. Run a daily report.
10. Start and read a reconciliation run.

## Scenario C: Negative and Security

1. POST `/customers` with null or unsupported `verification_level`.
2. GET `/customers/not-a-uuid`.
3. GET `/wallets/00000000-0000-0000-0000-000000000000`.
4. POST a top-up with `0`.
5. POST `/payments` with missing `customer_inputs`.
6. Repeat a payment with the same Idempotency-Key but a different amount.
7. Call an admin route with no token and with `invalid-token`.
8. Call `/billers/electroco%27%20OR%201=1--`; expect `404`.
9. Send a null or empty callback status.
10. Verify no data is created or modified unexpectedly.

## Database Verification

Use Docker Desktop terminal or run:

```powershell
docker exec pay-link-main-db-1 psql -U paylink -d paylink -c "select count(*) from payments;"
docker exec pay-link-main-db-1 psql -U paylink -d paylink -c "select count(*) from ledger_entries;"
docker exec pay-link-main-db-1 psql -U paylink -d paylink -c "select count(*) from refund_requests;"
```
