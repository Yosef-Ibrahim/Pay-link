# Billers: the catalog, the adapters, callbacks and resilience

PayLink talks to three billers with three different protocols. The catalog says
who a biller is and what it sells; the integration module turns each protocol
into one common contract; the call guard decides what is worth retrying.

## The catalog

| Table | What it holds |
|---|---|
| `billers` | `name` (unique), `adapter_key` (unique, `^[a-z][a-z0-9_-]*$`), `active` |
| `biller_services` | one row per service: `name`, `minimum_amount`, `maximum_amount`, `active`; unique per biller |
| `required_inputs` | the fields a payment must carry for that service: `field_name`, `data_type`; unique per service |
| `fee_rules` | a stored rule per service (`rule_type`, `configuration` JSON, `starts_at`/`ends_at`). Declared and indexed, but the fee engine reads `config/fees.yaml`, not this table. See [limitations.md](limitations.md#the-fee_rules-table-is-not-read). |

Migration `0005_seed_catalog` seeds three billers on a fresh database, with
deterministic ids (`uuid5(NAMESPACE_URL, "https://paylink.local/seed/...")`), so
the same database seeded twice has the same rows:

| `adapter_key` | Name | Service | Required input |
|---|---|---|---|
| `electroco` | ElectroCo | Electricity | `meter_number` |
| `aquaco` | AquaCo | Water | `account_number` |
| `topupnet` | TopUpNet | Mobile top-up | `phone` |

Its downgrade removes only those seeded rows.

### Reading the catalog

| Route | Auth | Answer |
|---|---|---|
| `GET /billers` | open | active billers, each with its active services and their required inputs, ordered by name |
| `GET /billers/{adapter_key}` | open | one active biller; 404 when it is missing or switched off |
| `GET /admin/billers` | admin | the whole catalog, including billers that are switched off |
| `GET /admin/billers/adapters` | admin | the protocol adapters this build can route to, and the billers currently in `config/billers.yaml` |

### Changing the catalog

| Route | What it writes |
|---|---|
| `POST /admin/billers` | a `billers` row. With `adapter_kind` it also writes the entry into `config/billers.yaml` (`configuration.register_biller`), because the runtime builds one adapter per entry in that file and a company that is not there cannot be paid. |
| `PATCH /admin/billers/{adapter_key}` | `name` and/or `active`. A rename is mirrored into `billers.yaml`. |
| `POST /admin/billers/{adapter_key}/services` | a `biller_services` row plus its `required_inputs`. |
| `PATCH /admin/services/{service_id}` | a service's name, amount range or `active` flag. The range is re-checked (`maximum >= minimum >= 0`) and 422 when it is not. |
| `DELETE /admin/billers/{adapter_key}` (console) | removes the biller, its services and their required inputs **only when no payment references a service**; otherwise 409 "Switch the biller off instead to keep the history intact". It also removes the `billers.yaml` entry, so the company stops being routable. |

Every write is audited (`Biller created`, `Biller updated`, `Service created`,
`Service updated`, `Biller deleted`). A duplicate name or key is a 409
(`CatalogConflict`); a `billers.yaml` that cannot be written is a 422
(`CatalogConfigurationError`) and the database change is rolled back.

Disabling is the safe way to retire a biller: `active = false` keeps every
payment row readable, and `GET /billers` stops offering it. A payment to an
inactive biller or service is refused with 404 "Service is not available".

### Bulk CSV import and export

`modules/biller_catalog/csv_import.py` backs the console's Bulk import screen.

| Rule | Value |
|---|---|
| Size limit | 512 KB (`MAX_CSV_BYTES`) |
| Row limit | 500 (`MAX_ROWS`) |
| Required columns | `name` and `adapter_key`; `adapter_kind` is required for a company whose key is not already in `billers.yaml` |
| Delimiter | sniffed from `,`, `;` or tab |
| Column names | normalised, with aliases: `company`/`company_name`/`biller` → `name`; `adapter`/`key`/`code` → `adapter_key`; `protocol`/`adapter_type` → `adapter_kind`; `enabled`/`status` → `active`; `service` → `service_name`; `min`/`min_amount` → `minimum_amount`; `max`/`max_amount` → `maximum_amount`; `fields`/`required_fields` → `required_inputs` (split on `;` or `,`) |
| A row is skipped | the adapter key or the name already exists |
| A row is invalid | empty or too long name/key, bad key pattern, unknown `adapter_kind`, unparseable amount, `maximum < minimum`, amounts without a `service_name`, a repeated input name, a key repeated inside the file |
| `POST /admin/billers/import/preview` | parses and reports what would happen; writes nothing |
| `POST /admin/billers/import` | creates the rows that passed, one commit per company, and reports `created`/`skipped`/`failed` per line |
| `GET /admin/billers/export.csv` | the catalog as CSV in the same shape (one row per service), UTF-8 with a BOM so Excel reads Arabic names, and a leading `'` on any cell that starts like a spreadsheet formula (`= + - @`) to stop it running |

An exported file can be uploaded again unchanged: existing keys are skipped.

## The adapters

`modules/biller_integration/` holds the protocols. The payment code only ever
sees this:

```python
class BillerAdapter(Protocol):
    async def inquire(self, request: InquiryRequest) -> InquiryResult: ...
    async def pay(self, request: PaymentRequest) -> PaymentResult: ...
    async def query(self, biller_reference: str) -> PaymentResult: ...
```

`PaymentResult` is `(outcome, biller_reference, reason)` where `outcome` is
`completed`, `failed`, `unknown` or `accepted`. `BillerAdapterFactory.create(key)`
returns the adapter for a biller key and raises `AdapterNotConfigured` when there
is none. `registry.ADAPTER_BUILDERS` maps an adapter kind to a builder that
receives the base URL, the biller's config entry and the shared `httpx`
client:

| Kind | Class | Protocol |
|---|---|---|
| `electroco` | `ElectroCoAdapter` | JSON, v1 or v2 |
| `aquaco` | `AquaCoAdapter` | SOAP/XML over one POST |
| `topupnet` | `TopUpNetAdapter` | JSON, asynchronous |

The base URL comes from the environment variable the biller names in
`config/billers.yaml` (`base_url_env`), falling back to
`http://mock-<adapter_key>:8000`.

### ElectroCo (v1 and v2)

| | v1 | v2 (the configured default) |
|---|---|---|
| Paths | `/inquiries`, `/payments`, `/payments/{ref}` | `/v2/inquiries`, `/v2/payments`, `/v2/payments/{biller_txn_id}` |
| Signing | none | `X-Signature` = hex HMAC-SHA256 of `METHOD\nPATH\n` + the raw JSON body, keyed with `ELECTROCO_V2_SIGNING_SECRET` |
| Amounts | decimal EGP strings | integer piasters (`due_piasters`, `amount_piasters`) |
| Fields | `service`, `customer`, `payment_reference`, `amount`, `status`, `reference` | `service_code`, `customer_data`, `client_reference`, `biller_txn_id`, `result` |
| Idempotent by reference | no | yes: the biller de-duplicates on `client_reference` |

v2 refuses to be built without a signing secret (`ValueError`), and a v2 amount
that is not exact to two decimal places raises before the request is sent. Set
`api_version: v1` in `config/billers.yaml` to switch back with no code change.
The changed-file list is in [electroco-v2.md](electroco-v2.md).

### AquaCo

One endpoint, `POST /soap`, carrying an XML document whose root element is the
operation: `Inquiry`, `Payment` or `Query`. The answer is XML with `Status`,
`Amount`, `Reference` and `Message`. Status words map
`accepted`/`paid`/`failed`/`unknown`; anything else is a protocol error. The
contract carries no idempotency key, which is why a payment to AquaCo is never
retried.

### TopUpNet

`POST /inquiries` for the amount, `POST /topups` for the payment, which answers
`accepted` with a reference, and `GET /topups/{reference}` for the state. The
adapter treats a synchronous `completed` or `failed` as a protocol error: this
biller is asynchronous by contract, and the real outcome arrives on the callback
or on a re-query.

### Protocol errors

| Error | Raised when | Retryable |
|---|---|---|
| `BillerUnavailableError` | the connection was never opened (refused, DNS, connect timeout) | yes, always |
| `BillerTransportError` | the request went out and the answer never arrived, or the connection dropped | yes for read-only calls, and for a payment only when the contract is idempotent |
| `BillerProtocolError(status_code=…)` | a 4xx/5xx answer, or a body that does not match the contract | only when the status is in `retryable_statuses` |
| `AdapterNotConfigured` | no adapter for that key | no |
| `CircuitOpenError` | the breaker is open, so the call was never made | no |

## Callback signing

A callback can complete a payment or release a hold, so it is authenticated
instead of authorised: no token, a signature.

```text
X-Signature: hex( HMAC-SHA256( secret, "biller_key\nreference\nstatus\nmessage" ) )
```

- `message` is the empty string when the callback carries none.
- The secret is named by `billers.<key>.callback_secret_env` in
  `config/billers.yaml`; the value lives only in the environment.
- The comparison is constant-time (`hmac.compare_digest`), and the supplied
  signature is lower-cased first.
- No secret configured for that biller: **503**, because no callback can be
  trusted.
- Wrong or missing signature: **401**.
- Unknown status word: **422**.
- No payment with that `(biller_reference, biller_key)`: **404**.
- A payment already in a terminal state: **200** with the payment unchanged,
  and an audit row `Duplicate callback ignored: <outcome>`.

`sign_callback()` and `canonical_callback()` in
`biller_integration/callbacks.py` are the reference implementation; the TopUpNet
mock uses the same string when it signs its own callbacks.

## The mock billers

Three small FastAPI apps in `biller_integration/mocks/`, each with its own
Dockerfile and a `/health` route. They keep their state in a module-level dict,
so a restart forgets every payment it made.

| Mock | Routes | Controls |
|---|---|---|
| `electroco` | `/inquiries`, `/payments`, `/payments/{ref}`, `/v2/inquiries`, `/v2/payments`, `/v2/payments/{ref}`, `/health` | `ELECTROCO_RESPONSE_DELAY_SECONDS`, `ELECTROCO_SIMULATE_FAILURE`, `ELECTROCO_V2_SIGNING_SECRET` |
| `aquaco` | `POST /soap`, `/health` | `AQUACO_RESPONSE_DELAY_SECONDS`, `AQUACO_FORCE_REFUSAL` |
| `topupnet` | `/inquiries`, `/topups`, `/topups/{ref}`, `/health` | `TOPUPNET_FORCE_FAILURE`, `TOPUPNET_CALLBACK_URL`, `TOPUPNET_CALLBACK_DELAY_SECONDS`, `TOPUPNET_CALLBACK_SIGNING_SECRET` |

They are what makes the failure paths demonstrable: a 12-second ElectroCo delay
produces an `unknown` payment with the money held, `AQUACO_FORCE_REFUSAL=1`
produces a released hold, and a TopUpNet callback produces a completion after the
payment was already answered.

## What is retried, and what never is

Every biller call goes through `BillerCallGuard`
(`biller_integration/resilience.py`). Nothing in the application calls an
adapter directly.

| Situation | Retried? | Why |
|---|---|---|
| The connection could not be opened | yes, for every operation including a payment | the request never reached the biller, so no money can have moved |
| The answer never came after the request was sent (read timeout, dropped connection) | read-only calls yes; a payment only when `payment_retry_safe` is true | the biller may have processed it |
| HTTP 429 / 500 / 502 / 503 / 504 | same rule as the line above | overloaded or failing; the payment may still have been recorded |
| HTTP 400 / 401 / 404 / 422 | never | deterministic: a retry repeats the same failure |
| A payment that came back `unknown` | never | the money may have moved; the payment stays `unknown` and the re-query worker asks again |
| The breaker is open | never | the biller is already known to be down |

`payment_retry_safe` is a per-biller statement about the contract, in
`config/billers.yaml`: `true` for `electroco` (v2 signs `client_reference`) and
`topupnet` (`payment_reference` is the biller's key), `false` for `aquaco`.

The numbers, from `config/resilience.yaml`:

```yaml
resilience:
  retry:
    max_attempts: 3
    base_delay_ms: 200      # 200 ms, 400 ms, then give up; capped at max_delay_ms
    max_delay_ms: 2000
    jitter_ratio: 0.5       # each wait is spread ±50% so retries do not synchronise
    retryable_statuses: [429, 500, 502, 503, 504]
  circuit_breaker:
    failure_threshold: 3    # consecutive failed calls before it opens
    open_seconds: 20        # cool-down
    half_open_max_calls: 1  # probes allowed while half open
    half_open_successes: 1  # successes needed to close it again
```

The breaker is one per biller key:

```text
closed --(failure_threshold consecutive failures)--> open
open   --(open_seconds elapsed)-------------------> half_open (one probe allowed)
half_open --probe succeeds--> closed
half_open --probe fails-----> open (another cool-down)
```

While it is open, a payment fails fast as `unknown` with the reason "Biller is
failing fast: the circuit breaker is open" and its funds held; an inquiry answers
**503**. Breaker state lives in the process memory, so each Uvicorn worker and
each worker container keeps its own counters. `demo breaker` and `demo recover`
exist to show this against a stopped mock, and both are recorded with the API in
one process (`docker-compose.demo.yml`), because with four workers a payment can
land on a worker whose breaker is still closed and the demo prints "retried"
instead of "fail fast".

## Adding a biller

1. Write one adapter class implementing `inquire`, `pay` and `query`, mapping the
   protocol to `PaymentResult`.
2. Add one line to `registry.ADAPTER_BUILDERS`.
3. Add one entry to `config/billers.yaml` (or create the company from the
   console with the *Protocol adapter* field, which writes that entry for you).

Nothing in Payment Processing, Accounts and Wallet or Fees changes. That is hard
case 8, exercised by `tests/test_hard_case_8.py`, which adds a GasCo adapter and
completes a payment through the existing modules. The honest limit: step 2 is
still a code change inside Biller Integration, so a *new protocol* needs a
deploy, while a new *company* on an existing protocol does not.
