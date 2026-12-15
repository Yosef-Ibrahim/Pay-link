# Design patterns

Five patterns carry the design. Each note says the problem, the code before the
pattern, the final code, and where it lives.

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
`rule.calculate(amount)`. A new rule is one class in `rules.py` plus one config
entry. Test: `test_new_fee_rule_is_a_config_change_only`.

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

**Folder:** `src/paylink/events.py`, `src/paylink/modules/notifications/service.py`

**Problem.** The payment code must not wait for SMS or push, and a dead SMS
provider must never stop a payment (hard case 5).

**Before:**

```python
payment.state = "completed"
send_sms(customer.phone, "Payment done")  # raises -> payment fails
send_push(customer.id, "Payment done")
```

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
