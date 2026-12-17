# Known limitations

What this build does not do, stated plainly. Each item is something a reader
would otherwise assume works.

## A crash after `sent_to_biller` is committed waits for the callback

The flow commits twice before calling the biller (`funds_held`, then
`sent_to_biller`). A payment left in `funds_held` is recovered automatically:
`worker-requery` releases its hold once the first re-query offset has passed,
because the biller call is only made after the `sent_to_biller` commit, so a
payment still in `funds_held` never reached the biller
([payment-lifecycle.md](payment-lifecycle.md#recovery-of-a-payment-stuck-in-funds_held)).

`sent_to_biller` is not swept, and deliberately so: it is also where an
asynchronous biller (TopUpNet) leaves a payment while it waits for its callback,
so no worker can tell a crashed send from a pending one. A payment stuck there
keeps its hold until the biller calls back or a settlement file resolves it. A
reconciliation run does not touch it either (it only resolves `unknown`), so
until one of those arrives a human has to inspect the payment and release the
hold.

## A velocity rejection writes another module's column

`PaymentService._reject()` sets `customers.blocked_until` when the velocity check
asks for a block. That column belongs to Accounts and Wallet. It is recorded as a
known boundary gap in [adr/0006-data-ownership.md](adr/0006-data-ownership.md);
moving it would be a behaviour change, so it stays.

## The circuit breaker lives in one process

Breaker state is a dictionary in the process that built the runtime. With four
Uvicorn workers, the API keeps four independent breaker states, and each worker
container keeps its own. One worker can be failing fast while another still sends
calls. A shared breaker would need a store (Redis, the database) that this
project does not have.

For the demo and the video, `docker-compose.demo.yml` starts the API with one
worker (`--workers 1`) so the breaker is a single object and `demo breaker` is
deterministic. The default stack keeps its four workers.

## Notifications are logged, not sent

`LoggingSender` is the only `NotificationSender` implementation. It writes
`[sms] to <customer id>: <body>` to the log. There is no SMS gateway, no push
service, and no email provider. The recipient it is given is the customer's
**UUID**, because the `customers` table has no phone number or email address.

Consequences: the `notifications` rows are a faithful record of what the system
*would* have sent, the `channels` list in `config/notifications.yaml` can name
`email` but there is no sender for it, and a channel with no sender is recorded
as `undelivered` immediately.

Retries are immediate: `NotificationService` loops `max_retries + 1` times with no
delay and no backoff. `retry_count` ends at the configured maximum (3).

## The outbox has no dead-letter queue

An event whose handler raises stays pending and is retried on every poll, forever,
with a log line each time. There is no retry counter, no backoff and no
dead-letter table, so a permanently failing event means a permanently noisy
worker. Two smaller consequences of the design: delivery is at-least-once (both
consumers are safe to replay), and a notification can lag a payment by up to one
poll interval (1 s).

The two outbox workers also read `config/notifications.yaml` and
`config/reconciliation.yaml` once at startup. A template change made from the
console applies to the API immediately but to the notification worker only after
it restarts. The re-query worker reloads every tick and is not affected.

## Reconciliation is a manual file comparison

`POST /admin/reconciliation/runs` takes a settlement file in the request body and
compares it with the payment rows. There is no scheduled feed, no file watcher
and no biller API for settlement. `worker-reconciliation` does not run a
comparison; it only opens a watch row when a payment becomes `unknown`.

What it can and cannot do:

- It resolves an `unknown` payment from the file (to `completed` or `refunded`).
- It **flags** a `failed`/`refunded` payment the file calls paid, or a
  `completed` payment the file calls failed, and changes nothing. A human decides.
- It only understands `reference,status`. Amounts, fees and dates in a real
  settlement file are ignored.
- A payment in the file that PayLink does not know is flagged with a null
  `payment_id`.

## Refunds are narrow

- Only a `completed` payment can be refunded (`409` otherwise).
- The amount is always `amount + fee`; partial refunds are not supported.
- A payment can be refunded once: a second approval is `409` "Payment was already
  refunded".
- A refund credits the **customer's** wallet even when an agent paid for the
  payment (`payments.agent_id` is set). The agent's wallet is not debited, and the
  commission credited at completion is not reversed.
- `payments.state` stays `completed` after a refund. The refund is visible in the
  ledger and in the audit trail, not in the payment state.

## Fees and commission

- The fee engine reads `config/fees.yaml` only. It never reads the `fee_rules`
  table, so rows written there (there is no API that writes them either) have no
  effect.

  <a id="the-fee_rules-table-is-not-read"></a>

- There is one global promotion: one biller, one inclusive UTC window. Two
  promotions at once are not representable.
- A fee is a property of the biller key, not of the customer, the agent or the
  channel.
- Commission is credited on completion and never reversed, including after a
  refund.

## Authentication and access

- Customer identity is an id and a password. There is no name, phone, email,
  verification document, password reset, password change or account deletion.
- Tokens are HS256 JWTs valid for 30 minutes. There is no refresh token, no
  revocation list and no logout endpoint, so a stolen token works until it
  expires.
- The admin credential is one shared token with no roles, no rotation and no
  audit of who used it (the audit rows say `admin`).
- `POST /customers` (registration) and `POST /inquiries` need no credential, and
  there is no rate limit or captcha on either. `/docs`, `/openapi.json` and the
  console's static files are public too.
- The console keeps the admin token in page memory only. A reload asks for it
  again, and there is no session, no CSRF token and no per-user view.
- There is no RBAC: the documented `Customer`/`Agent`/`Support`/`Admin` roles from
  the Phase 1 requirements are not implemented. What exists is "a customer, or
  the admin".

## Money and wallets

- One currency: `wallets.currency` is checked to be `EGP`, and every amount is
  `NUMERIC(12, 2)`.
- No stored balance means every balance read is an aggregate over the ledger.
  That is fine at this size; a very large ledger would need a snapshot with the
  same derivation rules.
- The funding provider is an in-process mock. There is no acquirer, no
  verification of a card, no micro-deposit, and a source's opening balance is
  fixed by its kind in `config/funding.yaml`. A removed source keeps its history
  but can never fund again.
- A wallet cannot go below zero through a hold, but a `capture` larger than the
  hold would not be stopped by a database constraint; the code only ever captures
  `amount + fee`, the same figure it held.

## Billers

- The mock billers keep their state in memory. Restarting one forgets every
  payment it made, so a re-query then gets a 404 and the payment stays `unknown`.
- A new **protocol** still needs a code change (an adapter class and a registry
  line inside Biller Integration). Only a new **company on an existing protocol**
  is pure configuration.
- The three adapters cover the three mock contracts. A real biller with mutual
  TLS, OAuth, pagination or a batch API is not modelled.
- Re-query stops after the three configured offsets. A payment still `unknown`
  after 1 + 5 + 15 minutes stays `unknown` until a callback or a settlement file
  resolves it; nothing escalates it.
- There is no per-biller rate limit, no biller health endpoint and no metric of
  biller latency.

## Operations

- One PostgreSQL instance, one host, no replicas, no failover, no connection
  pooler. The measured ~120 payments/s came from four Uvicorn workers on a
  laptop, not from a capacity plan.
- Logs are plain text on stdout: no request id, no correlation id, no shipping,
  no metrics endpoint and no tracing.
- The deploy job in CI runs Compose on the runner. It proves the stack starts and
  answers; it is not a deployment to a server.
- `alembic upgrade head --sql` (offline mode) cannot emit `0005_seed_catalog`,
  because that migration reads the database first.
- The API serves the console from the same origin with no separate build, so a
  reverse proxy must forward both `/admin/...` and `/assets/...`.

## Tests

- The suite is SQLite for everything except `tests/integration`, which needs a
  PostgreSQL database and is skipped without `TEST_DATABASE_URL`.
- No browser test drives `frontend/`; the console is only exercised through the
  API routes it calls.
- No load test is part of the suite. The NFR-2 numbers were measured by hand
  against a Compose stack on 16 December 2026 and are recorded in
  [non-functional-requirements.md](non-functional-requirements.md).
- `paylink/demo.py` is at 98 % coverage: `tests/test_demo.py` runs all five modes
  through `cli.main` against the app, with a stub biller rather than a container.
