# Money: wallets, funding sources, the ledger, fees

Every amount in PayLink is a `Decimal` in Python and `NUMERIC(12, 2)` in
PostgreSQL, in EGP. `paylink/money.py` is the only place that rounds: `money()`
quantises half-up to two places, `require_money()` rejects non-finite values and
more than two decimal places, and `require_positive_money()` also rejects zero.
No float is used anywhere for an amount, and no balance is ever stored as a
column that someone could overwrite.

## Wallets

A wallet belongs to exactly one owner, a customer or an agent
(`wallets.owner_type`, `wallets.owner_id`, unique together, `currency = 'EGP'`
enforced by a check constraint). The row holds nothing else: no balance, no
counter. It is opened with `POST /wallets` (a customer for itself, an agent only
with the admin token) or by the console, or implicitly by the payment flow in
tests.

Balances are computed by `WalletService.balance()` from the ledger:

```text
total     = (top_up + refund + commission) − capture
held      = hold − release − capture
available = total − held
```

`capture` appears in both formulas because a captured hold stops being held and
stops being available at the same time: it becomes a real debit.

### Ledger entry types

| `entry_type` | Written by | Effect on the wallet | Effect on a funding source |
|---|---|---|---|
| `top_up` | `FundingService._record_success` (through `WalletService.top_up`) | credit | none |
| `funding_debit` | `FundingService._record_success` | none (the row has `funding_source_id`, not `wallet_id`) | debit |
| `hold` | `PaymentService.create` before the biller call | reserves money | none |
| `release` | `OutcomeApplier._fail` | frees a reservation | none |
| `capture` | `OutcomeApplier._complete` | consumes the reservation as a debit | none |
| `refund` | `WalletService.refund`, from the refund review route | credit | none |
| `commission` | `OutcomeApplier._complete` for an agent payment | credit to the agent's wallet | none |

One row belongs to exactly one account: the check constraint
`(wallet_id IS NULL) <> (funding_source_id IS NULL)` makes a row that points at
both, or neither, impossible.

### Worked example

A customer tops up 500.00 from a mock card, then pays a 350.00 bill with a 2.50
fee.

| Step | Ledger rows added | total | held | available |
|---|---|---|---|---|
| start | no entries | 0.00 | 0.00 | 0.00 |
| top-up 500.00 | `funding_debit` 500.00 on the card, `top_up` 500.00 on the wallet | 500.00 | 0.00 | 500.00 |
| payment starts | `hold` 352.50 | 500.00 | 352.50 | 147.50 |
| biller completes | `capture` 352.50 | 147.50 | 0.00 | 147.50 |
| biller refuses instead | `release` 352.50 | 500.00 | 0.00 | 500.00 |
| biller never answers | nothing | 500.00 | 352.50 | 147.50 (until a re-query or the settlement file decides) |

## Why both sides of a top-up always match

A top-up is one movement with two ends, and the database records all three
facts in one transaction:

```text
ledger_entries  (funding_source_id = the card, entry_type = 'funding_debit', amount = X)
ledger_entries  (wallet_id         = the wallet, entry_type = 'top_up',       amount = X)
funding_transactions (amount = X, status = 'succeeded',
                      source_entry_id = the debit, wallet_entry_id = the credit)
```

`FundingService.reconcile()` adds both sides up and compares them:

- `debits`: every `funding_debit` row;
- `credits`: the wallet side of every **succeeded** transaction;
- `difference`: `debits − credits`, which is `0.00` when the two sides agree;
- `unmatched`: succeeded transactions whose two ledger rows are missing, of the
  wrong type, or of a different amount;
- `unfunded_credits`: `top_up` entries with no `funding_transactions` row
  pointing at them, i.e. money credited without a funding side (only possible
  from a direct `WalletService.top_up` call, which the API no longer exposes).

`ok` is `difference == 0.00 and unmatched == 0`. The console's Funding screen
shows this summary, and `GET /admin/funding/reconciliation` returns it.

A decline or a provider failure writes **no ledger row at all**: only a
`funding_transactions` row with `status` `declined` or `failed` and the reason.
The wallet is untouched, which is why a declined top-up cannot leave a partial
credit behind.

## Funding sources

A funding source is a mock card or a mock bank account owned by the same
customer or agent as the wallet it funds (`funding_sources.owner_type`,
`owner_id`, `kind` in `card`/`bank_account`, `status` in `active`/`removed`).

| Field | Meaning |
|---|---|
| `reference` | Masked display value, `**** **** **** 4242` for a card or `MOCK-EG-**** 1234` for an account. The mock provider reads the last four digits to recognise its sandbox values. |
| `opening_balance` | What the provider said the source could fund when it was added (`config/funding.yaml`: 5,000.00 for a card, 50,000.00 for a bank account). |
| `available` | `opening_balance − funded_total`, computed, never stored. |
| `funded_total` | The sum of this source's `funding_debit` rows. |
| `status` | `removed` after `DELETE /funding-sources/{id}`; a removed source cannot fund anything, and its past debits stay in the ledger. |

The provider (`accounts_wallet/provider.py`) answers `approved`, `declined` or
`failed`. Two sandbox values make the last two reachable on demand: a source
whose reference ends in `0002` always declines, one that ends in `0003` always
fails. Anything else charges normally until the opening balance is used up, and
then declines with "Insufficient funds on the funding source". A top-up must be
between 10.00 and 20,000.00 EGP (`funding.limits`).

`POST /wallets/{id}/top-ups` answers:

| Answer | When | What is stored |
|---|---|---|
| 201 | approved | both ledger rows, one `succeeded` transaction, `"replayed": false` |
| 201 with `"replayed": true` | the same `Idempotency-Key` again with the same body | nothing new; the first transaction is returned |
| 400 | no `funding_source_id` | nothing |
| 402 | declined by the sandbox digit, or more than the source holds | one `declined` transaction, no ledger row |
| 502 | the provider could not be reached (sandbox `0003`) | one `failed` transaction, no ledger row |
| 403 | the source belongs to another account | nothing |
| 404 | the wallet or the source does not exist | nothing |
| 409 | the source was removed, or the key was reused with different data | nothing |
| 422 | the amount is not positive, or outside the top-up limits | nothing |

The top-up idempotency key is scoped to the wallet (`<wallet id>:<key>`), not to
the customer, because a wallet can be topped up by its owner and by an admin.

## Fees and commissions

`FeeEngine` (`fees_commissions/engine.py`) is the Strategy context: one rule per
biller key, built from `config/fees.yaml`, plus a default rule and one optional
promotion.

| Rule type | Configuration | Calculation |
|---|---|---|
| `fixed` | `amount` | that amount |
| `percentage` | `rate`, `minimum` | `max(amount × rate, minimum)`, rounded half-up |
| `tiered` | `tiers: [{up_to, amount}]` | the amount of the first tier whose `up_to` is `null` or ≥ the bill; a missing tier is a configuration error |

What is configured today:

| Key | Rule | Fee on a 350.00 bill |
|---|---|---|
| `electroco` | fixed 2.50 | 2.50 |
| `aquaco` | fixed 2.50, but the December promotion sets it to 0.00 | 0.00 inside 2026-12-01T00:00:00Z – 2026-12-31T23:59:59Z |
| `topupnet` | 1.5% with a 1.00 minimum | 5.25 |
| `internet` | tiered: 2.00 up to 200.00, 4.00 above | 4.00 |
| anything else | default, fixed 0.00 | 0.00 |

The promotion is a single global window for one biller, evaluated inclusively in
UTC: `starts_at <= now <= ends_at`. `quote()` returns `service_fee`, `total`
(`amount + fee`), `rule_name` and `promotion_applied`, which is what
`POST /inquiries` returns.

**Commission.** `FeeEngine.commission(fee)` is `fee × fees.commission.rate`
(0.40 today). When a payment with an `agent_id` completes,
`OutcomeApplier._complete()` credits that amount to the **agent's** wallet as a
`commission` entry, in the same transaction as the customer's capture. The
customer's wallet pays `amount + fee`; the agent earns 40% of the fee.

## What protects the money

| Risk | What stops it |
|---|---|
| Two writers spending the same balance | `WalletService._lock()` selects the wallet `FOR UPDATE` before any entry is written; the hold recomputes `available` under that lock. |
| A hold overdrawing the wallet | `hold()` raises `InsufficientFunds` when `available < amount`, and the payment is rejected before any biller call. |
| A payment refunded twice | `WalletService.refund()` looks for an existing `refund` entry with that `payment_id` and raises `AlreadyRefunded`; the review route answers 409. |
| Money appearing from nowhere | A top-up must name a funding source; `WalletService.top_up` is only called by the funding path after the provider approves. |
| A ledger row that belongs to nothing | The `(wallet_id IS NULL) <> (funding_source_id IS NULL)` check constraint. |
| A rounding drift | `Decimal` everywhere, `money()` half-up, `NUMERIC(12, 2)` in the database. |
| An unexplained movement | Every entry writes an audit row through `record_audit()` with the actor and a reason; `GET /wallets/{id}/ledger` shows the entries with a human description. |

## Balances are derived, not stored

There is no `wallets.balance` column to go stale. `total`, `held` and `available`
are recomputed from `ledger_entries` on every read, which is why:

- the console's Wallets screen and a customer's `GET /wallets/{id}` always agree;
- a hand-written SQL insert into the ledger is immediately visible, and a wrong
  one is immediately visible too;
- the reconciliation endpoint can compare two independent sums instead of
  trusting a counter.

The cost is that a balance read is an aggregate query. It is indexed on
`ledger_entries(wallet_id)` and it is fast at this size; a much larger ledger
would need a materialised snapshot with the same derivation rules.
