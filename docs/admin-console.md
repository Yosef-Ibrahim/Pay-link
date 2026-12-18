# Admin console

The operations console is a static web app served by the API at `/`. It reads
the whole system in one place: customers and their wallets, the biller catalog,
payments, refund requests, reconciliation runs, the transactional outbox and the
database itself.

Open <http://127.0.0.1:8000/> after `docker compose up --build -d` and sign in
with the admin account from `.env` (`ADMIN_NAME` / `ADMIN_PASSWORD`). A normal
customer account is refused: every console route needs the admin role.

The customer wallet app is unchanged and still lives at
<http://127.0.0.1:8000/customer/>.

## Screens

| Screen | What it shows |
|---|---|
| Overview | customers, wallet money, payments today, what needs attention, payments by state, worker progress, latest payments |
| Customers | search by name, mobile or id; status and verification filters; wallet balance and billed totals |
| Customer | profile, wallet, ledger, payments, refund requests, audit trail, block / unblock and verification upgrade |
| Wallets & funding | every wallet with available, held and total, entry counts; open a wallet for its full ledger and top-up form |
| Billers & services | every biller including disabled ones, its services, required inputs, enable / disable, add biller or service |
| Payments | filter by state, biller or reference; totals and a state breakdown; open one payment for attempts, ledger, refunds, audit and notifications |
| Refunds | pending, approved and rejected requests; approve or reject with a reviewer name |
| Reconciliation | settlement runs with their differences, and the Unknown payments waiting on a file; start a run from a CSV |
| Outbox & workers | domain events, which consumer delivered each one, and the pending backlog per worker |
| Database | every table in the schema grouped by module with row counts; open one for its columns and paged rows |
| Recent writes | the newest rows across users, customers, ledger, payments, attempts, refunds, outbox, deliveries, audit and settlement runs |
| Fees & limits | the two YAML config files, with validation through `PATCH /admin/config/*` |

## Read-only by design

Everything the console *reads* comes from `GET /admin/console/*`, a read-only
module that only composes data the other modules already store. Nothing in it
writes, updates or deletes.

The actions the console offers call the routes the owning modules already
publish, so no business rule is duplicated:

- `POST /admin/customers/{id}/block`, `POST /admin/customers/{id}/verification`
- `POST /wallets/{id}/top-ups`
- `POST /admin/refund-requests/{id}/review`, `POST /payments/{reference}/refund-requests`
- `POST /admin/reconciliation/runs`
- `POST /admin/billers`, `PATCH /admin/billers/{key}`, `POST /admin/billers/{key}/services`, `PATCH /admin/services/{id}`
- `PATCH /admin/config/limits`, `PATCH /admin/config/fees`

## Files

```
src/paylink/admin_console.py     read-only console API (/admin/console/*)
src/paylink/admin/index.html     console shell
src/paylink/admin/assets/        console.css, api.js, ui.js, app.js
src/paylink/admin/assets/views/  one module per screen
```

Mounting it needed three lines in `src/paylink/main.py`: import the router,
include it, and mount the static folder on `/`. No module, service or test of
another part of the system was rewritten.

The console routes are left out of the public OpenAPI document
(`include_in_schema=False`) so the API contract in `/docs` stays exactly the
documented set of module endpoints.

## The database explorer

`GET /admin/console/database/tables` lists every table registered on
`Base.metadata` with a live `COUNT(*)`, so the numbers move as soon as
something writes. `GET /admin/console/database/tables/{name}` returns the
inspected columns and a page of rows, newest first when the table records a
write time (`created_at`, `occurred_at`, `attempted_at`, …). A `filter`
parameter takes repeatable `column=value` pairs, which is how the console jumps
from a row to the rows behind it: a `payment_id` opens that payment, a
`wallet_id` opens that wallet's ledger entries.

`GET /admin/console/database/recent` merges the newest rows of every table that
records a write time, so an action can be traced: register a customer, top up a
wallet, pay a bill, review a refund, then refresh and watch the rows appear.
