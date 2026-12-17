"""Payment orchestration (P3).

Steps: idempotency -> validation -> fraud chain -> hold -> biller call ->
state change -> ledger and events.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from paylink.audit import record_audit
from paylink.config import Config
from paylink.events import EventBus
from paylink.modules.accounts_wallet.models import CustomerRecord, WalletRecord
from paylink.modules.accounts_wallet.service import (
    InsufficientFunds,
    WalletNotFound,
    WalletService,
)
from paylink.modules.biller_catalog.models import BillerRecord, BillerServiceRecord
from paylink.modules.biller_integration.contracts import (
    PaymentOutcome,
    PaymentRequest,
    PaymentResult,
)
from paylink.modules.biller_integration.errors import BillerIntegrationError
from paylink.modules.biller_integration.factory import BillerAdapterFactory
from paylink.modules.biller_integration.resilience import BillerCallGuard, CircuitOpenError
from paylink.modules.fees_commissions.engine import FeeEngine
from paylink.modules.payment_processing.fraud import FraudChain, PaymentContext
from paylink.modules.payment_processing.idempotency import (
    IdempotencyConflict,
    IdempotencyRecord,
    IdempotencyStore,
    request_hash,
)
from paylink.modules.payment_processing.models import PaymentAttemptRecord, PaymentRecord
from paylink.modules.payment_processing.settlement import OutcomeApplier
from paylink.modules.payment_processing.states import (
    PaymentEvent,
    PaymentState,
    next_state,
)

logger = logging.getLogger(__name__)

Clock = Callable[[], datetime]

TERMINAL_STATES = (
    PaymentState.COMPLETED,
    PaymentState.FAILED,
    PaymentState.REJECTED,
    PaymentState.REFUNDED,
)


def utc_now() -> datetime:
    return datetime.now(UTC)


class PaymentError(Exception):
    """Base error for a payment that cannot be started."""


class CustomerNotFound(PaymentError):
    pass


class ServiceNotAvailable(PaymentError):
    pass


class InvalidPaymentRequest(PaymentError):
    pass


class PaymentNotFound(PaymentError):
    pass


class NoWalletForPayer(PaymentError):
    """The payer has no wallet, so there is nowhere to hold the money."""


@dataclass(frozen=True)
class NewPayment:
    customer_id: UUID
    service_id: UUID
    amount: Decimal
    customer_inputs: Mapping[str, str]
    agent_id: UUID | None = None
    idempotency_key: str | None = None


@dataclass(frozen=True)
class PaymentView:
    id: UUID
    reference: str
    state: PaymentState
    amount: Decimal
    fee: Decimal
    biller_reference: str | None = None
    reason: str | None = None


class PaymentService:
    def __init__(
        self,
        session: Session,
        *,
        config: Config,
        adapters: BillerAdapterFactory,
        bus: EventBus,
        clock: Clock = utc_now,
        biller_calls: BillerCallGuard | None = None,
    ) -> None:
        self._session = session
        self._config = config
        self._adapters = adapters
        self._bus = bus
        self._clock = clock
        # Retry, backoff and the circuit breaker in front of every biller call.
        self._biller_calls = biller_calls or BillerCallGuard.from_config(config)
        self._fees = FeeEngine(config)
        self._fraud = FraudChain.from_config(config)
        self._wallets = WalletService(session)
        self._idempotency = IdempotencyStore(session)
        self._outcomes = OutcomeApplier(session, fees=self._fees, wallets=self._wallets, bus=bus)

    def view(self, payment: PaymentRecord, reason: str | None = None) -> PaymentView:
        return PaymentView(
            id=payment.id,
            reference=payment.reference,
            state=PaymentState(payment.state),
            amount=payment.amount,
            fee=payment.fee,
            biller_reference=payment.biller_reference,
            reason=reason,
        )

    def get(self, reference: str) -> PaymentRecord:
        payment = self._session.scalar(
            select(PaymentRecord).where(PaymentRecord.reference == reference)
        )
        if payment is None:
            raise PaymentNotFound("Payment not found")
        return payment

    def _replay(self, record: IdempotencyRecord) -> PaymentView:
        """Return the response the first request with this key produced."""
        if record.response_body:
            return PaymentView(
                id=UUID(str(record.response_body["id"])),
                reference=str(record.response_body["reference"]),
                state=PaymentState(str(record.response_body["state"])),
                amount=Decimal(str(record.response_body["amount"])),
                fee=Decimal(str(record.response_body["fee"])),
                biller_reference=record.response_body.get("biller_reference"),
                reason=record.response_body.get("reason"),
            )
        stored = self._session.get(PaymentRecord, record.payment_id)
        return self.view(stored)

    def _remember_response(self, record: IdempotencyRecord | None, view: PaymentView) -> None:
        """Store the response on the idempotency row so a repeat can replay it."""
        if record is None:
            return
        record.response_body = {
            "id": str(view.id),
            "reference": view.reference,
            "state": view.state.value,
            "amount": format(view.amount, "f"),
            "fee": format(view.fee, "f"),
            "biller_reference": view.biller_reference,
            "reason": view.reason,
        }
        self._session.commit()

    async def create(self, new: NewPayment) -> PaymentView:
        digest = request_hash(
            {
                "customer_id": str(new.customer_id),
                "service_id": str(new.service_id),
                "amount": str(new.amount),
                "customer_inputs": dict(new.customer_inputs),
                "agent_id": None if new.agent_id is None else str(new.agent_id),
            }
        )
        record: IdempotencyRecord | None = None
        if new.idempotency_key:
            record = self._idempotency.find(new.customer_id, new.idempotency_key)
            if record is not None:
                if record.request_hash != digest:
                    raise IdempotencyConflict(
                        "Idempotency key was already used with different data"
                    )
                return self._replay(record)

        now = self._clock()
        customer = self._session.get(CustomerRecord, new.customer_id)
        if customer is None:
            raise CustomerNotFound("Customer not found")
        service = self._session.get(BillerServiceRecord, new.service_id)
        if service is None or not service.active:
            raise ServiceNotAvailable("Service is not available")
        biller = self._session.get(BillerRecord, service.biller_id)
        if biller is None or not biller.active:
            raise ServiceNotAvailable("Biller is not available")
        self._check_inputs(service, new.customer_inputs)
        owner_type, owner_id = self._owner(new)
        wallet = self._wallet_for_payer(owner_type, owner_id)

        quote = self._fees.quote(biller.adapter_key, new.amount, at=now)
        payment = PaymentRecord(
            customer_id=new.customer_id,
            agent_id=new.agent_id,
            service_id=service.id,
            reference=f"PL-{uuid4().hex[:12].upper()}",
            amount=new.amount,
            fee=quote.service_fee,
            state=PaymentState.INITIATED,
            biller_key=biller.adapter_key,
            created_at=now,
        )
        self._session.add(payment)
        self._session.flush()
        if new.idempotency_key:
            try:
                record = self._idempotency.remember(
                    new.customer_id, new.idempotency_key, digest, payment.id
                )
            except IntegrityError as exc:
                self._session.rollback()
                record = self._idempotency.find(new.customer_id, new.idempotency_key)
                if record is None:
                    raise exc
                if record.request_hash != digest:
                    raise IdempotencyConflict(
                        "Idempotency key was already used with different data"
                    ) from exc
                return self._replay(record)

        rejection = self._fraud.evaluate(self._context(customer, new, payment.id, wallet.id, now))
        if rejection is not None:
            view = self._reject(payment, customer, rejection.reason, rejection.block_minutes, now)
            self._remember_response(record, view)
            return view

        try:
            self._wallets.hold(wallet.id, payment.amount + payment.fee, payment_id=payment.id)
        except InsufficientFunds:
            view = self._reject(payment, customer, "Insufficient funds", 0, now)
            self._remember_response(record, view)
            return view

        payment.state = next_state(PaymentState.INITIATED, PaymentEvent.FUNDS_HELD)
        self._session.commit()

        payment.state = next_state(PaymentState(payment.state), PaymentEvent.SENT_TO_BILLER)
        self._session.commit()

        result = await self._call_biller(payment, new.customer_inputs)
        self._record_attempt(payment, result.outcome.value, self._clock())
        self._outcomes.apply(payment, result)
        self._session.commit()
        view = self.view(payment, result.reason)
        self._remember_response(record, view)
        return view

    async def _call_biller(
        self, payment: PaymentRecord, customer_inputs: Mapping[str, str]
    ) -> PaymentResult:
        adapter = self._adapters.create(payment.biller_key)
        request = PaymentRequest(
            payment_reference=payment.reference,
            service_key=payment.biller_key,
            amount=payment.amount,
            customer_inputs=dict(customer_inputs),
        )
        try:
            # Retried only when the biller contract is idempotent by reference;
            # the guard also fails fast while the breaker is open.
            return await self._biller_calls.pay(payment.biller_key, lambda: adapter.pay(request))
        except CircuitOpenError:
            logger.warning(
                "Circuit open for %s: payment %s fails fast",
                payment.biller_key,
                payment.reference,
            )
            return PaymentResult(
                PaymentOutcome.UNKNOWN,
                None,
                "Biller is failing fast: the circuit breaker is open",
            )
        except BillerIntegrationError:
            logger.exception("Biller call failed for %s", payment.reference)
            return PaymentResult(PaymentOutcome.UNKNOWN, None, "Biller response could not be read")

    def handle_callback(
        self,
        *,
        biller_key: str,
        biller_reference: str,
        outcome: PaymentOutcome,
        reason: str | None = None,
    ) -> PaymentView:
        """Apply an asynchronous biller callback. A repeat callback is ignored and logged."""
        payment = self._session.scalar(
            select(PaymentRecord).where(
                PaymentRecord.biller_reference == biller_reference,
                PaymentRecord.biller_key == biller_key,
            )
        )
        if payment is None:
            raise PaymentNotFound("Payment not found for this biller reference")
        state = PaymentState(payment.state)
        if state in TERMINAL_STATES:
            logger.warning(
                "Duplicate callback ignored for %s in state %s", payment.reference, state.value
            )
            record_audit(
                self._session,
                actor="system",
                reason=f"Duplicate callback ignored: {outcome.value}"[:500],
                payment_id=payment.id,
            )
            self._session.commit()
            return self.view(payment, "Duplicate callback ignored")
        self._record_attempt(payment, f"callback_{outcome.value}", self._clock())
        self._outcomes.apply(payment, PaymentResult(outcome, biller_reference, reason))
        self._session.commit()
        return self.view(payment, reason)

    def _reject(
        self,
        payment: PaymentRecord,
        customer: CustomerRecord,
        reason: str,
        block_minutes: int,
        now: datetime,
    ) -> PaymentView:
        payment.state = next_state(PaymentState.INITIATED, PaymentEvent.REJECT)
        record_audit(
            self._session,
            actor="system",
            reason=f"Payment rejected: {reason}"[:500],
            payment_id=payment.id,
        )
        if block_minutes:
            customer.blocked_until = now + timedelta(minutes=block_minutes)
            record_audit(
                self._session,
                actor="system",
                reason=f"Account blocked for {block_minutes} minutes: {reason}"[:500],
                payment_id=payment.id,
            )
        self._session.commit()
        return self.view(payment, reason)

    def _wallet_for_payer(self, owner_type: str, owner_id: UUID) -> WalletRecord:
        """The wallet the money comes from, or a 4xx the caller can act on.

        A customer registered with ``POST /customers`` has no wallet until
        someone opens one, so paying first is a request that cannot run yet.
        """
        try:
            return self._wallets.wallet_for_owner(owner_type, owner_id)
        except WalletNotFound as error:
            raise NoWalletForPayer(
                "The payer has no wallet yet. Open one with POST /wallets and try again."
                " Nothing was charged."
            ) from error

    @staticmethod
    def _owner(new: NewPayment) -> tuple[str, UUID]:
        if new.agent_id is not None:
            return "agent", new.agent_id
        return "customer", new.customer_id

    def _context(
        self,
        customer: CustomerRecord,
        new: NewPayment,
        payment_id: UUID,
        wallet_id: UUID,
        now: datetime,
    ) -> PaymentContext:
        window_seconds = self._config.integer("fraud.velocity.window_seconds")
        window_start = now - timedelta(seconds=window_seconds)
        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        counted = (
            PaymentRecord.customer_id == customer.id,
            PaymentRecord.id != payment_id,
            PaymentRecord.state != PaymentState.REJECTED,
        )
        recent = (
            self._session.scalar(
                select(func.count())
                .select_from(PaymentRecord)
                .where(*counted, PaymentRecord.created_at >= window_start)
            )
            or 0
        )
        daily_total = self._session.scalar(
            select(func.coalesce(func.sum(PaymentRecord.amount), 0)).where(
                *counted, PaymentRecord.created_at >= day_start
            )
        )
        return PaymentContext(
            customer_id=customer.id,
            wallet_id=wallet_id,
            amount=new.amount,
            fee=Decimal("0.00"),
            verification_level=customer.verification_level,
            now=now,
            payments_in_window=int(recent) + 1,
            daily_total=Decimal(str(daily_total or 0)),
            account_blocked_until=customer.blocked_until,
            account_status=customer.status,
        )

    @staticmethod
    def _check_inputs(service: BillerServiceRecord, inputs: Mapping[str, str]) -> None:
        missing = sorted(
            field.field_name
            for field in service.required_inputs
            if not str(inputs.get(field.field_name, "")).strip()
        )
        if missing:
            raise InvalidPaymentRequest(f"Missing required inputs: {', '.join(missing)}")

    def _record_attempt(self, payment: PaymentRecord, result: str, at: datetime) -> None:
        self._session.add(
            PaymentAttemptRecord(
                payment_id=payment.id,
                biller_reference=payment.biller_reference,
                result=result,
                attempted_at=at,
            )
        )
