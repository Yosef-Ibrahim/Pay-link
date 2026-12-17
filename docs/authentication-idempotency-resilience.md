# Customer authentication, idempotency and biller resilience

Three additions on top of the Phase 2 build. Each one answers a question a
reviewer is likely to ask in the discussion: customer authentication and who can
reach what, idempotency keys, and the biller retry and breaker rules.

## Who can reach what

There are exactly two credentials in the system: a **customer access token**
(a JWT in `Authorization: Bearer …`) and the **administrator token**
(`X-Admin-Token: …`, the value of `PAYLINK_ADMIN_TOKEN`). A route either needs no
credential, accepts either one, accepts only a customer, or accepts only the
admin token.

| Route | Credential | Who may act on what |
|---|---|---|
| `GET /health`, `GET /ready` | none | — |
| `GET /billers`, `GET /billers/{adapter_key}` | none | the public catalog |
| `POST /customers` (register) | none | creates a `basic` customer with a password |
| `POST /auth/login` | none (id + password in the body) | issues a token for that customer |
| `POST /inquiries` | none | asks a biller for a bill amount; spends nothing |
| `POST /billers/{biller_key}/callbacks` | an HMAC signature, not a token | applies an outcome to the payment with that `biller_reference` |
| `GET /auth/me` | customer token only | the customer behind the token; the admin token gets **403** |
| `GET /customers/{id}`, `POST /customers/{id}/verification` | either | a customer only for its own id; the admin for any |
| `POST /wallets`, `GET /wallets/{id}`, `GET /wallets/{id}/ledger`, `GET /wallets/{id}/funding-sources`, `POST /wallets/{id}/top-ups` | either | a customer only for a wallet it owns; the admin for any wallet (an agent wallet is admin-only to open) |
| `POST /funding-sources`, `GET /funding-sources/{id}`, `DELETE /funding-sources/{id}`, `GET /funding-sources/{id}/ledger` | either | a customer only for its own sources; the admin for any |
| `POST /payments` | either | a customer only from its own account; `agent_id` is admin-only |
| `GET /payments/{reference}`, `GET /payments/{reference}/history`, `POST /payments/{reference}/refund-requests` | either | a customer only for its own payments |
| `/admin/...` (agents, config, reports, refund review, reconciliation runs, the whole console) | admin token | everything, including every customer's records |

The rule that a customer can only touch its own records is enforced in four
places in `src/paylink/auth.py` and the module routers:

| Guard | Used by | Answer when it fails |
|---|---|---|
| `authorize_customer(principal, customer_id)` | customer records, payments, refunds, opening a wallet | **403** "A customer may only reach their own records" |
| `_authorize_wallet(principal, wallet)` | wallet reads, ledger, top-ups, wallet funding sources | **403** "A customer may only reach their own wallets" |
| `_authorize_source(principal, source)` | funding source reads, removal, its ledger | **403** "A customer may only reach their own funding sources" |
| `get_current_customer` | `GET /auth/me` | **403** for the admin token, **401** for a bad one |

Failure codes worth knowing:

| Situation | Answer |
|---|---|
| No credential on a route that needs one | **401** with `WWW-Authenticate: Bearer` |
| A customer token on someone else's record | **403** |
| A token signed with another key, expired, or with `typ != "customer"` | **401** "The access token is invalid or has expired" / "is not a customer token" |
| A token for a customer that no longer exists | **401** "The customer in this token no longer exists" |
| `PAYLINK_JWT_SECRET` unset | **503** "Customer authentication is not configured" |
| `PAYLINK_ADMIN_TOKEN` unset | **503** "Catalog administration is not configured" — the admin routes close, they do not open |
| Wrong admin token | **401** "Invalid administrator credentials" |

The admin token is compared with `secrets.compare_digest`, the password digest
with `hmac.compare_digest`, and a callback signature with `hmac.compare_digest`:
no comparison of a secret in this code is a plain `==`.

## 1. Customer authentication (JWT)

**Before:** the only credential in the system was the administrator token. A
customer had no identity of its own: anyone who knew a wallet id could read the
wallet, and the only thing standing between a stranger and a top-up was the
admin token.

**Now:** a customer registers with a password, logs in, and receives a
short-lived JWT (30 minutes, `config/auth.yaml`). Every customer-facing route
resolves the caller from that token and refuses another customer's records.

| Piece | Where |
|---|---|
| Password digest (PBKDF2-HMAC-SHA256, per-customer salt, 600 000 rounds) | `src/paylink/auth.py` (`hash_password`, `verify_password`) |
| Token issue and check (JWT HS256, signed with `PAYLINK_JWT_SECRET`) | `src/paylink/auth.py` (`create_access_token`, `decode_access_token`) |
| The dependency that resolves the caller | `src/paylink/auth.py` (`current_principal`) |
| Ownership check | `src/paylink/auth.py` (`authorize_customer`) |
| Routes | `src/paylink/modules/accounts_wallet/api.py`, `payment_processing/api.py` |
| Column | `customers.password_hash` (migration `0006_customer_auth`) |

Rules the routes now enforce:

| Caller | What it may do |
|---|---|
| No credential | 401 on every customer-facing route |
| Customer token | its own record, its own wallets, its own payments, its own history, a payment from its own account, a verification *request* |
| Admin token | everything it could do before, plus any customer's records (the console keeps working) |

* A customer cannot read, top up or open another customer's wallet (403).
* A customer cannot pay from another customer's account, read another
  customer's payment, or read another customer's history (403).
* A customer cannot grant itself the verified level: it can only *request* it,
  which writes an audit row and leaves the level at `basic`. Only the admin
  token upgrades a customer (KYC).
* The administrator token is unchanged, so `frontend/` and the CSV import work
  exactly as before.

Passwords: at least `auth.password_min_length` characters (8) and at most 256,
checked before hashing (422 otherwise). The digest is
`pbkdf2_sha256$<iterations>$<salt hex>$<digest hex>` with a 16-byte random salt
and 600 000 rounds from `config/auth.yaml`; `verify_password` re-derives it with
the stored rounds, so an old hash keeps working after the round count is raised.

Tokens: `{"sub": "<customer id>", "iss": "paylink", "iat": …, "exp": …,
"typ": "customer"}`, HS256, signed with `PAYLINK_JWT_SECRET`, valid for
`auth.access_token_ttl_minutes` (30). Decoding requires `exp`, `sub` and `iss`
and rejects any token whose `typ` is not `customer`. There is no refresh token
and no revocation list, so a token is valid until it expires.

The console's **New customer** form takes a password; the customer record shows
whether a password is set. The password itself is never stored or shown.

## 2. Idempotency keys on payment creation

`POST /payments` accepts `Idempotency-Key`. The key is scoped to the customer
(`<customer id>:<key>`), the request body is stored as a SHA-256 hash, and the
response the first request produced is stored next to it.

| Situation | Answer |
|---|---|
| same key, same body | 201 with the **same** body again: same payment id, same reference, same state, same reason |
| same key, different body | 409 `Idempotency key was already used with different data`, nothing charged |
| different customers, same key text | two independent payments (the key is scoped) |
| no key | the payment is processed normally; the client has given up its protection |

The proof is `tests/test_idempotency.py`: the same request posted twice leaves
one `payments` row, one `hold` and one `capture` in the ledger, and the adapter
is called once.

The response the first request produced is stored on the idempotency row
(`response_body`, migration `0006_customer_auth`), so a replay returns the same
payment id, reference, state, amount, fee and reason even after the payment has
moved on. A replay of a rejection keeps its reason.

**Top-ups use the same rule with a different scope.** `POST
/wallets/{id}/top-ups` accepts `Idempotency-Key` too, and the key is scoped to
the **wallet** (`<wallet id>:<key>`) because a wallet can be topped up by its
owner and by an administrator. The request hash covers the wallet, the funding
source and the amount. Same key and same body: the first `funding_transactions`
row is returned with `"replayed": true` and nothing is charged. Same key with a
different amount: **409**. The unique constraint on
`funding_transactions.idempotency_key` catches two requests that race, and the
loser replays the winner.

What idempotency does **not** cover: `POST /inquiries` (read-only, nothing to
protect), the refund routes (a second approval is refused by the ledger check,
not by a key), and the callback route (a repeat is ignored by the terminal-state
check).

## 3. Biller resilience: retry, backoff, circuit breaker

Every biller call goes through `BillerCallGuard`
(`src/paylink/modules/biller_integration/resilience.py`): bounded retries with
exponential backoff and jitter, then a circuit breaker per biller key.

### Which failures are retried, and why

| Failure | Retried? | Why |
|---|---|---|
| The connection could not be opened (refused, DNS, connect timeout) → `BillerUnavailableError` | yes, every operation, a payment included | the request never reached the biller, so no money can have moved |
| The answer never came after the request was sent (read timeout, connection dropped mid-answer) → `BillerTransportError` | read-only calls yes; a payment only when the biller contract is idempotent by reference | the biller may already have processed the payment |
| HTTP 429 / 500 / 502 / 503 / 504 → `BillerProtocolError(status_code=…)` | same rule as the line above | the biller is overloaded or failing; a payment may still have been recorded |
| HTTP 400 / 401 / 404 / 422 | never | deterministic contract error: a retry repeats exactly the same failure |
| A payment whose outcome is `Unknown` | never | the money may have moved: the payment stays `Unknown`, the funds stay held, and `worker-requery` asks the biller again at 1, 5 and 15 minutes |
| The breaker is open | never | we already know the biller is down: fail fast instead of waiting |

The biller contract decides the payment case. `config/billers.yaml` carries one
line per biller:

```yaml
billers:
  electroco:
    payment_retry_safe: true    # v2 signs client_reference: the biller de-duplicates
  aquaco:
    payment_retry_safe: false   # SOAP contract has no idempotency key: never retried
  topupnet:
    payment_retry_safe: true    # payment_reference is the biller's idempotency key
```

### The circuit breaker

```
closed ──(failure_threshold consecutive failed calls)──> open
open ──(open_seconds elapsed)──> half_open (one probe)
half_open ──probe succeeds──> closed
half_open ──probe fails──> open (another cool-down)
```

While it is open a payment fails fast: it becomes `Unknown` with its funds held
(the same state as a biller that never answered), and an inquiry answers 503.
The breaker state lives in the API process memory, so each worker keeps its own
counters.

### Every number is in `config/resilience.yaml`

```yaml
resilience:
  retry:
    max_attempts: 3
    base_delay_ms: 200        # 200 ms, 400 ms, 800 ms … capped at max_delay_ms
    max_delay_ms: 2000
    jitter_ratio: 0.5         # each wait is spread ±50 % so retries do not synchronise
    retryable_statuses: [429, 500, 502, 503, 504]
  circuit_breaker:
    failure_threshold: 3
    open_seconds: 20
    half_open_max_calls: 1
    half_open_successes: 1
```

`GET /admin/config` returns both the `auth` and the `resilience` sections, so
the console can be given an editor for them later without touching code.

## Tests

| File | What it covers |
|---|---|
| `tests/test_customer_auth.py` | register, login, wrong password, expired token, forged signature, a token for a deleted customer, 401 anonymous, 403 for another customer's wallet / record / payment / top-up, admin still reaches everything, a verification request stays pending, the console password lets that customer log in |
| `tests/test_idempotency.py` | replay with one payment and one debit, 409 on a changed body, per-customer scoping, a replayed rejection keeps its reason, an empty key is 422, no key means two payments |
| `tests/test_funding.py` | a top-up without a source is 400, a decline and a provider failure credit nothing, a success writes both ledger sides, a retried key pulls the money once, a changed amount is 409 |
| `tests/test_resilience.py` | backoff shape and jitter band, the retryable classification, breaker open/half-open/close, a failed probe re-opens, retry for an idempotent payment contract, no retry for a non-idempotent one, a refused connection retried even for a payment, an unknown outcome never retried, breaker open through the API, 503 for an inquiry, the numbers come from config |
