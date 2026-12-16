# Design patterns

Five patterns carry the design. The table maps each pattern to the folders in
the repository. Each section gives the problem, the code before the pattern,
the AI refactoring prompt and answer, our critique of the answer, the final
code, the test evidence and the folder.

## Pattern map

| Pattern | Real problem in PayLink | Folder(s) | Main code | Test evidence |
|---|---|---|---|---|
| 1. Strategy | Fee calculation has four rules and a promotion; a new rule must not edit the fee engine | `src/paylink/modules/fees_commissions/` | `rules.py`, `engine.py`, `config/fees.yaml` | `tests/test_fee_engine.py::test_new_fee_rule_is_a_config_change_only` |
| 2. Adapter + Factory | ElectroCo, AquaCo and TopUpNet use different protocols; payment code must not know them | `src/paylink/modules/biller_integration/` | `contracts.py`, `adapters.py`, `factory.py`, `registry.py`, `config/billers.yaml` | `tests/test_biller_integration.py`, `tests/test_hard_case_8.py` |
| 3. State | Payment lifecycle must allow only the transitions in the brief | `src/paylink/modules/payment_processing/` | `states.py`, `settlement.py`, `service.py` | `tests/test_payment_state.py::test_no_transition_outside_the_table_is_accepted` |
| 4. Chain of Responsibility | Four fraud checks run in order and each can reject with its own reason | `src/paylink/modules/payment_processing/` | `fraud.py`, `config/limits.yaml`, `config/fraud.yaml` | `tests/test_fraud_chain.py::test_the_chain_runs_checks_in_order` |
| 5. Observer + event bus | Notifications must not block or fail a payment | `src/paylink/events.py`, `src/paylink/outbox.py`, `src/paylink/worker.py`, `src/paylink/modules/notifications/`, `src/paylink/modules/payment_processing/` | `events.py`, `outbox.py`, `worker.py`, `notifications/service.py`, `settlement.py` | `tests/test_notifications.py::test_hard_case_5_sms_down_never_stops_the_payment`, `tests/test_event_bus.py` |

## 1. Strategy — fee rules

**Folder:** `src/paylink/modules/fees_commissions/`

**Problem.** Four fee rules exist (fixed, percentage with a minimum, tiered, and
a promotion that zeroes one biller). A new rule must not edit the fee engine or
the payment code.

**Before (branching in one function):**

```python
def service_fee(biller_key, amount):
    if biller_key == "electroco":
        return Decimal("2.50")
    if biller_key == "topupnet":
        return max(amount * Decimal("0.015"), Decimal("1.00"))
    # ... more branches every time a rule is added
```

**AI refactoring prompt.**

> Role: senior Python engineer. Context: PayLink calculates a fee per biller
> from `/config/fees.yaml`. The current code is an `if/elif` on `biller_key`
> inside `service_fee()`. Constraints: money uses `Decimal`, no business
> number is written in code, a new rule must not edit the fee engine. Output:
> refactor to the Strategy pattern with one class per rule type and a loader.
> Add a promotion rule with an inclusive UTC start and end window.

**AI answer (summary).** `FeeRule` abstract class with `calculate(amount)`,
classes `FixedFee`, `PercentageFee` (with a minimum), `TieredFee` and a
promotion wrapper, and `FeeEngine` that builds the rule for each biller from
YAML.

**Critique.** The first answer hard-coded the rates and used `float` in the
percentage rule. It also put the promotion inside the electricity branch. We
rejected those parts. Rates stay in `/config/fees.yaml`; `money()` keeps
`Decimal` and rounds half-up; the promotion wraps any biller inside an
inclusive UTC window. We kept the useful part: one class per rule type and a
registry keyed by type name. Changing a rate is now a config change; a new
rule type is one class in `rules.py` plus one config entry.

**Final code:**

```python
class FeeRule(ABC):
    @abstractmethod
    def calculate(self, amount: Decimal) -> Decimal: ...


class PercentageFee(FeeRule):
    def calculate(self, amount: Decimal) -> Decimal:
        return money(max(money(amount * self.rate), self.minimum))
```

`FeeEngine` builds one rule per biller from `/config/fees.yaml` and calls
`rule.calculate(amount)`. Test: `test_new_fee_rule_is_a_config_change_only`.

## 2. Adapter + Factory — biller protocols

**Folder:** `src/paylink/modules/biller_integration/`

**Problem.** ElectroCo speaks JSON, AquaCo speaks SOAP/XML, TopUpNet speaks
JSON and answers asynchronously. The payment code must not know any of that.

**Before:**

```python
if payment.biller_key == "electroco":
    response = httpx.post(f"{url}/payments", json={...})
    status = response.json()["status"]
elif payment.biller_key == "aquaco":
    xml = build_soap(...)
    # ...
```

**AI refactoring prompt.**

> Role: senior Python engineer. Context: PayLink payment code branches on
> `biller_key` and calls three HTTP protocols inline. Constraints: the payment
> module must see one common interface; a timeout must become `UNKNOWN`, not
> an exception; a new biller must be one adapter class plus one config entry.
> Output: Adapter and Factory pattern, with a common result type and a
> registry built from `/config/billers.yaml`.

**AI answer (summary).** A `BillerAdapter` protocol with `inquire`, `pay` and
`query`, one adapter class per biller, a common `PaymentResult`, and a
`BillerAdapterFactory` that returns the adapter for a biller key.

**Critique.** The first answer turned every failure into a generic exception,
so a slow biller stopped the payment instead of making it `Unknown`. It also
returned raw HTTPX fields to the payment service. We fixed both: adapters map
their protocol to `PaymentResult` (`completed`, `failed`, `unknown`,
`accepted`), and a timeout returns `UNKNOWN`. We split the registry builder
from the factory so the factory has no protocol knowledge. ElectroCo v2
(signing, piasters, new paths) stayed inside the ElectroCo adapter, its mock,
the registry and config; no other module changed. Known limit: a new biller
also needs one registry entry, which is still inside Biller Integration.

**Final code:**

```python
class BillerAdapter(Protocol):
    async def inquire(self, request: InquiryRequest) -> InquiryResult: ...
    async def pay(self, request: PaymentRequest) -> PaymentResult: ...
    async def query(self, biller_reference: str) -> PaymentResult: ...

# factory built from /config/billers.yaml
factory = BillerAdapterFactory({"electroco": ElectroCoAdapter(...), ...})
result = await factory.create(payment.biller_key).pay(request)
```

Every adapter returns the common `PaymentResult` (`completed`, `failed`,
`unknown`, `accepted`). A timeout becomes `UNKNOWN`. A new biller is one
adapter class, one registry entry and one config entry (hard case 8).

## 3. State — payment lifecycle

**Folder:** `src/paylink/modules/payment_processing/states.py`

**Problem.** A payment can be `Completed` and then receive a late timeout or a
duplicate callback. Strings set from many places produce impossible states.

**Before:**

```python
if result.status == "paid":
    payment.state = "completed"
elif result.status == "failed":
    payment.state = "failed"
    payment.state = "refunded"  # second write, easy to forget
```

**AI refactoring prompt.**

> Role: senior Python engineer. Context: PayLink sets `payment.state` from
> several places with strings, and a duplicate callback can overwrite a
> completed payment. Constraints: only the transitions in brief section 2.5
> are allowed; `Completed`, `Rejected` and `Refunded` are final; `Unknown` is
> never refunded automatically. Output: an explicit transition table and one
> function `next_state()` that raises a clear error for an illegal pair.

**AI answer (summary).** A dictionary `TRANSITIONS` keyed by
`(PaymentState, PaymentEvent)` and `next_state()` that returns the next state
or raises `IllegalTransition`.

**Critique.** The first answer allowed any state to move to `Failed` and
forgot `Failed --RELEASE_FUNDS--> Refunded`. It also let a terminal state
accept a second `Completed` event. We fixed the table to match section 2.5
exactly and left terminal states with no rows. A test checks every state and
event pair, so a missing or extra transition fails. The duplicate callback is
now stopped in `PaymentService.handle_callback()` before the state machine,
and the ignored callback writes an audit row.

**Final code:**

```python
TRANSITIONS = {
    (PaymentState.INITIATED, PaymentEvent.FUNDS_HELD): PaymentState.FUNDS_HELD,
    (PaymentState.SENT_TO_BILLER, PaymentEvent.BILLER_COMPLETED): PaymentState.COMPLETED,
    (PaymentState.SENT_TO_BILLER, PaymentEvent.BILLER_TIMEOUT): PaymentState.UNKNOWN,
    (PaymentState.FAILED, PaymentEvent.RELEASE_FUNDS): PaymentState.REFUNDED,
    # ...
}


def next_state(current, event):
    try:
        return TRANSITIONS[(current, event)]
    except KeyError as exc:
        raise IllegalTransition(f"Transition '{current.value}' --{event.value}--> ...")
```

Only `next_state` writes a state. `test_no_transition_outside_the_table_is_accepted`
checks every state and event pair.

## 4. Chain of Responsibility — fraud checks

**Folder:** `src/paylink/modules/payment_processing/fraud.py`

**Problem.** Four checks must run in order (blocked account, single limit,
daily limit, velocity) and each one can reject the payment with its own reason.

**Before:**

```python
def check(customer, amount):
    if customer.blocked:
        return "blocked"
    if amount < 5:
        return "too small"
    if amount > 10000:
        return "too large"
    if daily + amount > 5000:
        return "daily limit"
    # velocity added later by editing this function again
```

**AI refactoring prompt.**

> Role: senior Python engineer. Context: PayLink needs four fraud checks:
> blocked account, single payment range, daily limit by verification level,
> and velocity (more than 5 payments in 60 seconds blocks the account for
> 10 minutes). Constraints: every limit comes from `/config/limits.yaml` or
> `/config/fraud.yaml`; each check returns its own reason and optional block
> minutes; output the Chain of Responsibility pattern with an explicit order.

**AI answer (summary).** One class per check with `check(context)` returning
`FraudRejection | None`, a `FraudChain` that returns the first rejection, and
`FraudChain.from_config(config)`.

**Critique.** The answer hard-coded 5,000 and 10,000 and started from the
single function instead of separate links. We moved every number to config
and kept one class per check. The integration test then found a real bug in
our payment code: the new payment counted itself in the velocity window and
the daily total, so the warning came one payment early. We fixed it by
excluding the current payment id from both queries. The chain result now also
carries `block_minutes`, and the service sets `blocked_until` from it.

**Final code:**

```python
class FraudChain:
    def evaluate(self, context: PaymentContext) -> FraudRejection | None:
        for check in self._checks:
            rejection = check.check(context)
            if rejection is not None:
                return rejection
        return None


chain = FraudChain.from_config(config)  # order is explicit
```

Each check reads its limits from `/config`. A velocity rejection carries
`block_minutes`, and the service sets `blocked_until` from it.

## 5. Observer + event bus — notifications

**Folder:** `src/paylink/events.py`, `src/paylink/outbox.py`, `src/paylink/worker.py`, `src/paylink/modules/notifications/service.py`

**Problem.** The payment code must not wait for SMS or push, and a dead SMS
provider must never stop a payment (hard case 5).

**Before:**

```python
payment.state = "completed"
send_sms(customer.phone, "Payment done")  # raises -> payment fails
send_push(customer.id, "Payment done")
```

**AI refactoring prompt.**

> Role: senior Python engineer. Context: PayLink sends SMS and push inline
> after a payment completes. A down SMS provider must never stop the payment
> (hard case 5). A failed send is retried 3 times, then marked
> `undelivered`. Constraints: templates and retry count come from
> `/config/notifications.yaml`. Output: Observer pattern with an `EventBus`,
> a `NotificationService` that subscribes to payment events, and a handler
> error policy that protects the publisher.

**AI answer (summary).** `EventBus` with `subscribe()` and `publish()`, a
`NotificationService` that subscribes to `PaymentCompleted`, `PaymentFailed`
and `PaymentUnknown`, and notification rows with retry count and status.

**Critique.** The first answer let `publish()` re-raise a handler exception,
which broke the payment: the exact failure hard case 5 forbids. We changed
`publish()` to log and return failures. The answer also used a sleep between
retries inside the request path, so the payment waited on the SMS provider.
We kept the retry count from config and removed the sleep; local delivery is
synchronous, so the test can check the row at once. For Phase 2 the production
path moved to a PostgreSQL transactional outbox: `OutboxPublisher` writes the
event in the payment transaction, and `worker-notifications` and
`worker-reconciliation` consume it in separate Compose containers. The
in-process `EventBus` stays as the unit-test path and for `register()`. Known
limit: delivery is at-least-once and polling adds up to one poll interval;
ADR 0005 records the decision and the trade-offs.

**Final code:**

```python
class EventBus:
    def publish(self, event: DomainEvent):
        failures = []
        for handler in self._handlers.get(type(event), ()):
            try:
                handler(event)
            except Exception as exc:
                logger.exception(...)
                failures.append((handler, exc))
        return failures


class NotificationService:
    def register(self) -> None:
        for event_type in (PaymentCompleted, PaymentFailed, PaymentUnknown):
            self._bus.subscribe(event_type, self.on_event)
```

The payment publishes `PaymentCompleted` and moves on. `NotificationService`
renders a template from `/config/notifications.yaml`, sends on each channel,
retries `max_retries` times, then marks the notification `undelivered`.
Test: `test_hard_case_5_sms_down_never_stops_the_payment`.
