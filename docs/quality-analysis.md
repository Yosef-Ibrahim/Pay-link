# PayLink quality analysis (1 page)

Summary of the three quality attributes the brief cares about most, with the
measured evidence recorded in this repository.

## 1. Performance (NFR-2)

Target: sustain 100 payments per second for 60 seconds against the mock
billers.

| Run (16 December 2026, local Compose stack) | Result |
|---|---|
| Baseline, 1 Uvicorn API worker, 100 offered/s | 49.16 payments/s over 122.0 s (3,042 inside the 60 s window), 0 failures |
| Tuned, 4 Uvicorn API workers, 100 offered/s | 6,000 of 6,000 completed, 5,987 inside 60 s, 99.79 payments/s overall, 0 failures |
| Tuned headroom, 120 offered/s | 7,200 of 7,200 completed, 119.78 payments/s, 0 failures |

Tuned latency at 100 offered/s: p50 139.3 ms, p95 264.9 ms, p99 352.6 ms,
max 569.4 ms. The stack met the target by running four API worker processes
against PostgreSQL with connection pooling, while wallet holds/captures stay
serialized per wallet with row locks. Tradeoff: more API workers increase
database connections and idempotency-key unique conflicts are resolved in
application code by returning the stored result.

## 2. Availability and resilience (NFR-3, hard cases)

- **Biller outage isolation:** stopping `mock-aquaco` left the AquaCo payment
  in `Unknown` with funds held, while 5 of 5 ElectroCo payments still completed
  in 0.062-0.068 s.
- **No answer within the 10 s live timeout:** payment becomes `Unknown`, the
  hold remains, the customer is told it is being processed, and the dedicated
  `worker-requery` service re-queries at 1, 5 and 15 minutes.
- **Atomic state + ledger + events:** holds, captures, releases and the
  transactional outbox commit together; the outbox workers retry pending
  events and record `event_deliveries` per consumer.
- **Notification failures:** SMS/push failures are retried three times and
  marked `undelivered`; they never change the payment outcome.
- **Recovery:** `GET /ready` checks PostgreSQL and returns 503 when the
  database is unavailable, without leaking connection details. Compose and CI
  health checks call it before declaring the API healthy.
- **Safe worker startup:** four API workers seed the admin account at the same
  time; concurrent unique-name conflicts are retried, so startup stays stable.
- **Login protection:** failed logins are rate-limited by name and IP using
  configured lockout values, and unknown name and wrong password return the
  same `401` message.

## 3. Modifiability (NFR-4, FR-24)

- **New biller (hard case 8):** adding GasCo required one adapter class, one
  registry line and one config entry. Payment, wallet and fee modules were
  unchanged.
- **New biller protocol (ElectroCo v2):** signing, piaster amounts and new
  paths live in the ElectroCo adapter/mock; v2 is the configured default and
  switching back to v1 is one YAML value (`api_version: v1`). No payment,
  wallet, fee or notification code changed.
- **Runtime fee/limit changes (FR-24):** `PATCH /admin/config/fees` and
  `PATCH /admin/config/limits` validate the candidate config, persist the YAML
  file atomically and audit the change. The fingerprint-based config cache and
  runtime rebuild let the API workers pick up the new values without a
  redeploy; a fresh `docker compose` start keeps the edited YAML.
- **Configuration over code:** fees, limits, fraud thresholds, timeouts,
  retry counts, templates, biller URLs, settlement status words, password and
  mobile rules, token lifetime and lockout values all come from `/config/*.yaml`
  and environment variables.

## Tradeoffs and remaining limits

- Single PostgreSQL database and one regional Compose host: simple and
  consistent, but not highly available across zones; option B in
  `docs/deployment-comparison.md` is the next step.
- Authorization uses JWT Bearer tokens with roles: `basic` users reach only
  their own resources and `admin` reaches admin endpoints. The admin account is
  seeded from `ADMIN_NAME` and `ADMIN_PASSWORD` at startup, and missing or
  default JWT secrets fail startup. Tokens cannot be revoked before they expire,
  and internal biller callbacks stay public because biller servers do not hold
  user tokens.
- Settlement reconciliation is a nightly admin-triggered file comparison, not
  an automated biller feed.
- Hosted GitHub Actions results depend on a push; the workflow now includes a
  `main` deploy job that starts Compose, checks `/health`, `/ready` and the
  seeded catalog, and runs a rollback procedure step on failure.
