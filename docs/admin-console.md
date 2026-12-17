# The operations console

`frontend/` is a plain HTML, CSS and JavaScript console: no build step, no
bundler, no CDN, no external fonts. FastAPI mounts it at `/`
(`StaticFiles(directory=frontend, html=True)`) **after** every API route, so an
API path always wins over a file of the same name.

Everything the console shows comes from the same API a script would use, with
the administrator token in the `X-Admin-Token` header.

## The shell

| Piece | Behaviour |
|---|---|
| Router | `assets/app.js`: a hash router (`#/overview`, `#/payments?state=completed`, …). An unknown route falls back to Overview. |
| Token gate | On first load the console asks for `PAYLINK_ADMIN_TOKEN`. The value is kept **in the page's memory only** (`assets/api.js`): never in `localStorage`, never in a cookie, never in the URL. A reload asks again. |
| 401 handling | Any 401 from any call raises `paylink:unauthorized`; the shell shows a banner and reopens the gate. |
| API state | The dot in the sidebar is `GET /health`; it turns amber when the API cannot be reached. |
| Refresh | The topbar refresh button re-renders the current view with its current filters. |
| Toasts, drawers, banners | `assets/ui.js`: transient confirmations, a right-hand drawer for a record's detail, and a dismissible banner for errors. |

The API base is the same origin that served the page, so the console works on
`http://localhost:8000/` and behind any proxy that forwards both the API and
`/assets`.

## Screens

### Overview

`assets/views/overview.js` calls `GET /admin/reports/daily`, `GET /admin/payments?day=…&limit=10`, `GET /billers`.

Read-only. The KPIs for one UTC day (default today, pick another with the date
field): payments, completed, rejected, failed, unknown, fees earned, commissions
paid. Two charts: the state mix, and failures per biller. A table of the day's
ten most recent payments, each opening the payment detail drawer. Changes
nothing.

### Payments

`assets/views/payments.js` and `assets/payment-detail.js` call `GET /admin/payments`, `GET /payments/{reference}`, `GET /payments/{reference}/history`, `GET /billers`.

Read-only. Filters: reference fragment, state, biller, day; the state chips are
also filters. Pagination is 50 per page (`limit`/`offset`, `limit` capped at 200
by the API). The detail drawer shows the payment, every `payment_attempts` row
(result and time) and the audit trail, which is what a support person needs to
answer "what happened to this reference".

### Wallets

`assets/views/wallets.js` calls `GET /admin/wallets`, `GET /wallets/{id}/ledger`.

Read-only. Every wallet with `total`, `held` and `available` computed from the
ledger, plus the holds that are still open (one row per payment whose holds
outweigh its releases and captures, with the amount and when it opened). The
drawer lists the wallet's ledger entries in order, each with its description
(`Wallet top-up`, `Funds held`, `Funds captured`, `Hold released`, `Payment
refund`, `Agent commission`).

### Funding

`assets/views/funding.js` calls `GET /admin/funding-sources`, `GET /admin/funding/reconciliation`, `GET /funding-sources/{id}`, `GET /funding-sources/{id}/ledger`, `POST /funding-sources`, `DELETE /funding-sources/{id}`, `POST /wallets/{id}/top-ups`.

The cards and bank accounts behind every top-up.

- **Reads**: each source with its opening balance, what it has funded, and what
  it still has; the totals; and the reconciliation summary (debits, credits,
  difference, unmatched, unfunded credits).
- **Add funding source**: `owner_type`, `owner_id`, `kind`, optional `last4` and
  label. Persisted as a `funding_sources` row; the opening balance and the masked
  reference come from `config/funding.yaml`.
- **Charge it** (the drawer's top-up form): posts `POST /wallets/{wallet_id}/top-ups`
  with the source id and a fresh `Idempotency-Key`. Persisted as a
  `funding_transactions` row plus the two `ledger_entries` rows on success, or one
  `funding_transactions` row with no ledger row on a decline or a failure.
- **Remove**: `DELETE /funding-sources/{id}` sets `status = 'removed'`; the row
  and its past debits stay.

### Customers

`assets/views/customers.js` calls `GET /admin/customers`, `GET /admin/customers/{id}`, `POST /admin/customers`, `POST /admin/customers/{id}/block`, `POST /admin/customers/{id}/verification`, `POST /admin/customers/{id}/wallets`.

- **List**: filters by status and verification level, plus a search box that takes
  an id fragment (with or without dashes). The customer table holds no name,
  phone or email, so there is nothing else to search on.
- **New customer**: verification level (`basic` or `verified`) and an optional
  password. Persisted as a `customers` row; with a password the customer can log
  in with its id, without one it exists but cannot sign in.
- **Detail**: the customer's wallets with balances and open holds, its 20 newest
  payments, the totals, the state mix, whether it can log in, and the 20 newest
  audit rows that concern it.
- **Actions**: block/unblock (`POST /admin/customers/{id}/block`, writes
  `customers.status` and clears `blocked_until` when unblocking), upgrade to
  verified (`customers.verification_level`), open a wallet
  (`POST /admin/customers/{id}/wallets`, a `wallets` row; returns the existing one
  if there is one). Each writes an audit row.

### Billers & services

`assets/views/catalog.js` calls `GET /admin/billers`, `GET /admin/billers/adapters`, `POST /admin/billers`, `PATCH /admin/billers/{key}`, `DELETE /admin/billers/{key}`, `POST /admin/billers/{key}/services`, `PATCH /admin/services/{id}`, `GET /admin/billers/export.csv`.

- **List**: every company, active or not, with its services and their required
  inputs.
- **Add company**: name, adapter key, protocol adapter. Persisted as a `billers`
  row **and** an entry in `config/billers.yaml` (through
  `biller_catalog/configuration.register_biller`), so the runtime can route its
  payments on the next request.
- **Edit**: name and active flag. A rename is mirrored into `billers.yaml`.
- **Services**: add a service with an amount range and required inputs, or edit
  its name, range and active flag.
- **Delete**: refused with 409 while any payment references one of its services;
  otherwise it removes the services, their required inputs, the biller and the
  `billers.yaml` entry.
- **Export CSV** downloads `/admin/billers/export.csv`.

### Bulk import

`assets/views/import.js` calls `GET /admin/billers/adapters`, `POST /admin/billers/import/preview`, `POST /admin/billers/import`, `GET /admin/billers/export.csv`.

Choose a CSV, pick the default protocol adapter, **Parse and preview**, then
**Import N companies**. The preview says per line whether it will be created,
skipped (already there) or is invalid and why, and lists the columns it ignored.
The import writes `billers`, `biller_services`, `required_inputs` and the
matching `billers.yaml` entries, one commit per company. The column rules are in
[billers.md](billers.md#bulk-csv-import-and-export).

### Fees

`assets/views/fees.js` calls `GET /admin/config`, `PATCH /admin/config/fees`, `GET /billers`.

Left card: the rules that are live now, as loaded from `config/fees.yaml`. Right
card: an editor for each rule (fixed amount, percentage with a minimum, tiers), the
default rule, the promotion (biller, start, end, fee) and the commission rate in
percent. **Save changes** validates in the browser, then the API validates again
and writes `config/fees.yaml` atomically. Persisted in that file only; the config
cache notices the new mtime and the runtime rebuilds, so the next payment uses
the new numbers without a restart.

### Notifications

`assets/views/notifications.js` calls `GET /admin/notifications`, `DELETE /admin/notifications/{id}`, `POST /admin/notifications/templates`, `DELETE /admin/notifications/templates/{key}`.

The delivery log the workers write: payment reference, channel, status
(`delivered`, `undelivered`, `pending`), retry count and body, newest first. A row
can be deleted (an audit row is written first). The templates card edits
`config/notifications.yaml`: add or replace one template key, delete one. The
channels list and the retry count are shown but not editable here.

### Database

`assets/views/database.js` calls `GET /admin/database/tables`, `GET /admin/database/tables/{name}?limit=&offset=`.

A read-only browser: the tables the application declares (from
`Base.metadata`, so it can never show a table the code does not own), each with
its columns, types, nullability and primary key, and the rows with pagination.
There is no write route behind this screen.

### Settings

`assets/views/settings.js` calls `GET /admin/config`, `PATCH /admin/config/limits`, `PATCH /admin/config/runtime`.

Three forms, each with its own save button and its own validation:

| Form | Fields | Persisted in |
|---|---|---|
| Payment limits | minimum and maximum per payment, daily limit for basic and verified | `config/limits.yaml` |
| Biller timeouts | live timeout in seconds, re-query offsets in minutes | `config/timeouts.yaml` (the `biller` section) |
| Fraud thresholds | max payments per window, window in seconds, block minutes | `config/fraud.yaml` |

The API validates the candidate configuration before writing (a maximum below the
minimum, a zero or negative daily limit, unordered offsets, a bad velocity
number are all 422) and writes an audit row.

### Test payment

`assets/views/test-payment.js` calls `GET /billers`, `POST /inquiries`, `POST /admin/customers`, `POST /funding-sources`, `POST /wallets`, `POST /wallets/{id}/top-ups`, `POST /payments`, `GET /payments/{reference}`.

Runs one payment through the real API and shows each step with its result:
inquiry, customer (a new verified one or an id you paste), funding source, wallet,
top-up, payment, and the poll for a final state when the biller answers
asynchronously. It writes real rows: a customer, a funding source, a wallet, a
top-up and a payment. Use it on a demo database.

## Where each change is persisted

| What you changed | Where it lives |
|---|---|
| Fee rules, default rule, promotion, commission | `config/fees.yaml` |
| Payment limits | `config/limits.yaml` |
| Live timeout, re-query offsets | `config/timeouts.yaml` |
| Velocity thresholds | `config/fraud.yaml` |
| Notification templates | `config/notifications.yaml` |
| A company's adapter entry (add, rename, delete) | `config/billers.yaml` **and** the `billers` table |
| Services, required inputs | `biller_services`, `required_inputs` |
| Customers, wallets, funding sources, top-ups, payments | their tables |
| Notification log | `notifications` |
| Nothing | the Database screen, Overview, Payments, Wallets |

In Compose the API mounts `./config` read-write, so a change written from the
console survives a container restart and is visible in the repository working
tree. The workers mount it read-only; they still read the new values because each
poll reloads the configuration.

## What the console cannot do

- It cannot create an agent, run a settlement reconciliation or review a refund
  request: those routes exist (`POST /admin/agents`,
  `POST /admin/reconciliation/runs`, `POST /admin/refund-requests/{id}/review`)
  but no screen calls them. Use `curl` or `/docs`.
- It cannot change the JWT settings, the retry and breaker numbers, the funding
  provider's balances or the channels list. Those are `config/*.yaml` edits (or
  `PATCH /admin/config/runtime` for the timeouts and fraud numbers only).
- It has no user accounts of its own: everyone with the admin token sees the same
  thing. See [limitations.md](limitations.md).
