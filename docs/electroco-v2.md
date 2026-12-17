# ElectroCo v2 — changed files

ElectroCo v2 is a second protocol version for one biller. It lives in the
default run with `api_version: v2` in `/config/billers.yaml`, and it does not
change the payment, wallet, fee or notification modules.

## What changes in v2

- Paths move to `/v2/inquiries`, `/v2/payments`, `/v2/payments/{biller_txn_id}`.
- Every request is signed: HMAC-SHA256 over `METHOD\nPATH\n` + raw body, sent
  in the `X-Signature` header. The key comes from `ELECTROCO_V2_SIGNING_SECRET`.
- Amounts are integer piasters (`due_piasters`, `amount_piasters`) instead of
  decimal EGP strings.
- Field names change: `service_code`, `customer_data`, `client_reference`,
  `biller_txn_id`, `result`.
- Responses use `result` instead of `status`.

## Changed files

| File | Change |
|---|---|
| `src/paylink/modules/biller_integration/adapters.py` | `ElectroCoAdapter` gains `api_version` and `signing_secret`, request signing, v2 paths, piaster conversion, v2 response mapping. v1 behaviour is unchanged. |
| `src/paylink/modules/biller_integration/mocks/electroco.py` | v2 mock routes, signature check against `ELECTROCO_V2_SIGNING_SECRET`, piaster amounts. |
| `src/paylink/modules/biller_integration/registry.py` | Builds the ElectroCo adapter from the configured `api_version` and the secret. |
| `config/billers.yaml` | `electroco.api_version: v2` is the default; set `v1` to switch back with no code change. |
| `docker-compose.yml` | Passes `ELECTROCO_V2_SIGNING_SECRET` to the API, `worker-requery` (which also calls the adapter) and the ElectroCo mock. |
| `tests/conftest.py` | Sets a test `ELECTROCO_V2_SIGNING_SECRET` so the default v2 runtime works in tests. |
| `tests/test_biller_mocks.py` | v2 signing and piaster tests (`test_electroco_v2_signing_and_piaster_conversion`, `test_electroco_v2_rejects_missing_signing_secret`). |

## Branch note

The v2 code was merged through pull request #13 (`youssef-phase-2-work`,
commit `e72f12a`). Further v2 work goes on `feature/electroco-v2`; the list
above is the complete set of files that v2 touches.

## How to switch

v2 is the default configuration; there is no code change to switch versions.

1. Set `ELECTROCO_V2_SIGNING_SECRET` in `.env` (same value for API,
   `worker-requery` and mock). Compose passes it through; `.env.example`
   contains a local placeholder value.
2. `config/billers.yaml` has `api_version: v2` for `electroco`. To fall back
   to the legacy protocol, set `api_version: v1` (no secret is needed for v1).
3. Restart with `docker compose up -d --build`. The per-component
   `Dockerfile.mock-electroco` and `Dockerfile.worker` build the mock and
   re-query worker that use the adapter.
