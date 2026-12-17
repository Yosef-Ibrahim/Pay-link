# The data model

One PostgreSQL database, 21 application tables, built by seven Alembic
migrations. The source of truth for the shape is
`src/paylink/models.py`, which imports every model so `Base.metadata` is
complete; `migrations/versions/` is the history that produced it. The
conceptual diagram is [design/database-er.mmd](design/database-er.mmd).

Conventions: primary keys are `uuid` generated in Python by `uuid4`, except the
seeded catalog rows (deterministic `uuid5`) and the two outbox tables (`integer`
identity columns, because their order is the delivery order); money is
`NUMERIC(12, 2)`; timestamps are `TIMESTAMP WITH TIME ZONE` defaulting to
`CURRENT_TIMESTAMP`; every foreign key is `ON DELETE RESTRICT`, so nothing a
payment or a ledger row points at can be deleted out from under it. The one
exception is `event_deliveries.event_id`, which cascades with its outbox row.

## Accounts and wallet

### `customers`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `verification_level` | varchar(32) | `basic` or `verified` (`ck_customers_verification_level`) |
| `status` | varchar(32) | `active` or `blocked` (set by the console/admin route) |
| `password_hash` | varchar(255), null | PBKDF2 digest `pbkdf2_sha256$<rounds>$<salt>$<digest>`. Null means the customer cannot log in yet. |
| `blocked_until` | timestamptz, null | Set by a velocity rejection for `fraud.velocity.block_minutes`; also checked by the fraud chain. |
| `created_at` | timestamptz | |

No name, phone or email is stored. A customer's identity in the API is its id.

### `agents`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `status` | varchar(32) | `active` |
| `created_at` | timestamptz | |

An agent has a wallet and can be the payer of a payment (`payments.agent_id`),
which is how the commission path is reached.

### `wallets`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `owner_id` | uuid | a customer or an agent id |
| `owner_type` | varchar(16) | `customer` or `agent` (`ck_wallets_owner_type`) |
| `currency` | varchar(3) | `EGP` (`ck_wallets_currency`) |

`uq_wallets_owner` on (`owner_type`, `owner_id`) gives one wallet per owner. There
is no balance column: see [money-and-ledger.md](money-and-ledger.md).

### `funding_sources`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `owner_id`, `owner_type` | uuid, varchar(16) | `customer`/`agent`; index `ix_funding_sources_owner` |
| `kind` | varchar(16) | `card` or `bank_account` |
| `reference` | varchar(64) | masked value, e.g. `**** **** **** 4242` |
| `label` | varchar(120), null | free text from the console |
| `status` | varchar(16) | `active` or `removed` |
| `opening_balance` | numeric(12,2) | what the provider said it could fund; `>= 0` |
| `created_at` | timestamptz | |

### `ledger_entries`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `wallet_id` | uuid, null | FK `wallets`, index |
| `funding_source_id` | uuid, null | FK `funding_sources`, index |
| `payment_id` | uuid, null | FK `payments`, index |
| `amount` | numeric(12,2) | always positive; the direction is the `entry_type` |
| `entry_type` | varchar(32) | `top_up`, `funding_debit`, `hold`, `release`, `capture`, `refund`, `commission` |
| `created_at` | timestamptz | |

`ck_ledger_entries_one_account`: `(wallet_id IS NULL) <> (funding_source_id IS
NULL)`, so every row belongs to exactly one account.

### `funding_transactions`

One attempt to move money from a source into a wallet.

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `funding_source_id` | uuid | FK `funding_sources` |
| `wallet_id` | uuid | FK `wallets` |
| `amount` | numeric(12,2) | `> 0` |
| `status` | varchar(16) | `succeeded`, `declined` or `failed` |
| `provider_reference` | varchar(120), null | the provider's own reference on an approval |
| `failure_reason` | varchar(255), null | why it declined or failed |
| `source_entry_id` | uuid, null | FK `ledger_entries` (the debit) |
| `wallet_entry_id` | uuid, null | FK `ledger_entries` (the credit) |
| `idempotency_key` | varchar(255), null | `<wallet id>:<key>`, unique |
| `request_hash` | varchar(64), null | SHA-256 of the request body |
| `created_at` | timestamptz | |

The two entry ids are what make the two sides of a top-up provable.

### `refund_requests`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `payment_id` | uuid | FK `payments` |
| `reason` | varchar(500) | from the customer |
| `status` | varchar(32) | `pending` → `approved` or `rejected` |
| `requested_at` | timestamptz | |
| `reviewed_at` | timestamptz, null | |
| `reviewed_by` | varchar(120), null | the reviewer string the admin route was given |

## Biller catalog

### `billers`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `name` | varchar(120) | unique |
| `adapter_key` | varchar(80) | unique; the routing key |
| `active` | boolean | a disabled biller is not offered and cannot be paid |

### `biller_services`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `biller_id` | uuid | FK `billers`, index |
| `name` | varchar(120) | unique per biller |
| `minimum_amount`, `maximum_amount` | numeric(12,2) | `minimum >= 0` and `maximum >= minimum` |
| `active` | boolean | |

### `required_inputs`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `service_id` | uuid | FK `biller_services`, index |
| `field_name` | varchar(120) | e.g. `meter_number`; unique per service |
| `data_type` | varchar(32) | descriptive (`string`) |

### `fee_rules`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `service_id` | uuid | FK `biller_services`, index |
| `rule_type` | varchar(32) | `fixed`, `percentage`, `tiered` |
| `configuration` | json | the rule's own fields |
| `starts_at`, `ends_at` | timestamptz, null | `starts_at <= ends_at` when both are set |

The table is declared and migrated, but the fee engine reads
`config/fees.yaml`. See [limitations.md](limitations.md#the-fee_rules-table-is-not-read).

## Payments

### `payments`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `customer_id` | uuid | FK `customers`, index |
| `agent_id` | uuid, null | FK `agents`; set when an agent pays on a customer's behalf |
| `service_id` | uuid | FK `biller_services`, index |
| `reference` | varchar(80) | unique; `PL-<12 hex>` |
| `amount` | numeric(12,2) | `> 0` |
| `fee` | numeric(12,2) | `>= 0` |
| `state` | varchar(32) | `initiated`, `funds_held`, `sent_to_biller`, `completed`, `failed`, `unknown`, `rejected`, `refunded`; index |
| `biller_key` | varchar(80) | the adapter key the payment was routed to |
| `biller_reference` | varchar(120), null | the biller's own id, indexed for callbacks |
| `created_at` | timestamptz | |

### `payment_attempts`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `payment_id` | uuid | FK `payments`, index |
| `biller_reference` | varchar(120), null | |
| `result` | varchar(32) | `completed`, `failed`, `unknown`, `accepted`, `callback_<outcome>`, `query_<outcome>` |
| `attempted_at` | timestamptz | |

This is the audit trail of calls, and the re-query scheduler reads it to decide
which offset is next.

### `idempotency_records`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `payment_id` | uuid | FK `payments` |
| `key` | varchar(255) | unique, `<customer id>:<key>` |
| `request_hash` | varchar(64) | SHA-256 of the canonical request |
| `response_body` | json, null | the response the first request produced, replayed verbatim |

## Notifications and audit

### `notifications`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `payment_id` | uuid | FK `payments`, index |
| `channel` | varchar(32) | `sms`, `push`, or any channel configured |
| `status` | varchar(32) | `pending`, `delivered`, `undelivered` |
| `retry_count` | integer | `>= 0` |
| `body` | varchar(500), null | the rendered text |

### `audit_records`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `payment_id` | uuid, null | FK `payments`, index |
| `wallet_id` | uuid, null | FK `wallets`, index |
| `actor` | varchar(120) | `admin`, `system`, `customer`, `customer:<id>`, `support`, `reconciliation`, a reviewer name |
| `reason` | varchar(500) | what happened, in words |
| `occurred_at` | timestamptz | |

Every money movement and every administrative change writes one.

## Reconciliation

### `settlement_runs`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `biller_key` | varchar(80) | FK `billers.adapter_key`, index |
| `run_date` | timestamptz | |
| `status` | varchar(32) | `matched` or `differences_found` |

### `reconciliation_items`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `run_id` | uuid | FK `settlement_runs`, index |
| `payment_id` | uuid, null | FK `payments`; null when the file names a payment PayLink does not know |
| `difference` | varchar(500) | the human-readable finding |

### `reconciliation_watches`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `payment_id` | uuid | FK `payments`, **unique**: one watch per payment |
| `reference` | varchar(40) | the payment reference |
| `status` | varchar(32) | `waiting` → `resolved` |
| `created_at` | timestamptz | |
| `resolved_at` | timestamptz, null | |
| `settlement_run_id` | uuid, null | FK `settlement_runs` (the run that resolved it) |

## Event bus

### `event_outbox`

| Column | Type | Notes |
|---|---|---|
| `id` | integer | PK, autoincrement; also the delivery order |
| `event_type` | varchar(64) | `PaymentCompleted`, `PaymentFailed`, `PaymentUnknown` |
| `payload` | text | JSON: `occurred_at`, `reference`, `customer_id`, `amount`, `fee`/`reason` |
| `occurred_at` | timestamptz | |

### `event_deliveries`

| Column | Type | Notes |
|---|---|---|
| `id` | integer | PK, autoincrement |
| `event_id` | integer | FK `event_outbox`, `ON DELETE CASCADE` |
| `consumer` | varchar(64) | `notifications` or `reconciliation` |
| `delivered_at` | timestamptz | |

`uq_event_deliveries` on (`event_id`, `consumer`) is what makes a consumer
process each event once, and what makes a second attempt a no-op.

## Relationships in one look

```text
customers 1─1 wallets 1─* ledger_entries *─1 funding_sources
agents    1─1 wallets            ledger_entries *─1 payments
customers 1─* payments *─1 biller_services *─1 billers
agents    0─* payments           biller_services 1─* required_inputs
                                 biller_services 1─* fee_rules
payments  1─* payment_attempts   payments 1─* notifications
payments  1─* audit_records      wallets  1─* audit_records
payments  1─1 idempotency_records (per key)   payments 1─0..1 reconciliation_watches
funding_sources 1─* funding_transactions *─1 wallets
funding_transactions *─1 ledger_entries (source_entry_id, wallet_entry_id)
settlement_runs 1─* reconciliation_items;  settlement_runs 0─* reconciliation_watches
event_outbox 1─* event_deliveries
payments 1─* refund_requests
```

## Migrations

| Revision | What it does |
|---|---|
| `0001_phase1` | Empty baseline, so Phase 1 and Phase 2 share one history. |
| `0002_phase2_schema` | Creates 16 tables: `customers`, `agents`, `billers`, `wallets`, `biller_services`, `fee_rules`, `required_inputs`, `payments`, `ledger_entries`, `payment_attempts`, `idempotency_records`, `notifications`, `audit_records`, `refund_requests`, `settlement_runs`, `reconciliation_items`, with their indexes. |
| `0003_payment_flow` | Adds `customers.blocked_until`, `payments.biller_key`, `payments.biller_reference` (+ index), `notifications.body`, and the unique constraint on `idempotency_records.key`. |
| `0004_event_bus` | Adds the outbox (`event_outbox`, `event_deliveries`) and `reconciliation_watches`. |
| `0005_seed_catalog` | Inserts the three billers, their services and required inputs. No schema change; its downgrade deletes only those rows. |
| `0006_customer_auth` | Adds `customers.password_hash` and `idempotency_records.response_body`. |
| `0007_funding_sources` | Adds `funding_sources` (+ owner index) and `funding_transactions` (+ source index, unique idempotency key); makes `ledger_entries.wallet_id` nullable, adds `funding_source_id` with its FK, index and the `ck_ledger_entries_one_account` check. |

Current head: `0007_funding_sources`. Commands:

```bash
alembic upgrade head                      # apply everything (what the api container runs)
alembic current                           # where the database is
alembic history                           # the chain
alembic downgrade -1                      # back out one revision
alembic revision --autogenerate -m "…"    # new revision from the models
```

Notes that save time:

- `migrations/env.py` reads `DATABASE_URL` and refuses to run without it; the
  `sqlalchemy.url` in `alembic.ini` is deliberately empty.
- `alembic upgrade head --sql` (offline mode) prints the DDL for every revision
  except `0005_seed_catalog`, which reads the database to decide whether the
  rows are already there and therefore needs a live connection.
- The migrations are additive after `0002`. `0007` is the only one that changes
  an existing column's nullability (`ledger_entries.wallet_id`), and it does so
  through `batch_alter_table`, which works on PostgreSQL and on SQLite.
- Do not edit a migration that has already been applied to a database anyone
  else uses; add a new one.
