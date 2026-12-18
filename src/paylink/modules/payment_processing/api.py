"""Payment HTTP routes (P3), callbacks (P2) and refund requests (P1)."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime, time, timedelta
from datetime import date as Date
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paylink.audit import AuditRecord, record_audit
from paylink.auth import (
    require_admin_token,
    verify_principal_token,
)
from paylink.database import get_db_session
from paylink.deps import get_runtime
from paylink.modules.accounts_wallet.models import LedgerEntryRecord, RefundRequestRecord
from paylink.modules.accounts_wallet.service import WalletNotFound, WalletService
from paylink.modules.biller_catalog.service import BillerCatalog, CatalogNotFound
from paylink.modules.biller_integration.contracts import (
    InquiryRequest,
    PaymentOutcome,
)
from paylink.modules.biller_integration.errors import BillerIntegrationError
from paylink.modules.fees_commissions.engine import FeeEngine
from paylink.modules.payment_processing.idempotency import IdempotencyConflict
from paylink.modules.payment_processing.models import PaymentAttemptRecord, PaymentRecord
from paylink.modules.payment_processing.service import (
    CustomerNotFound,
    InvalidPaymentRequest,
    NewPayment,
    PaymentNotFound,
    PaymentService,
    PaymentView,
    ServiceNotAvailable,
)
from paylink.modules.payment_processing.states import PaymentState
from paylink.money import require_positive_money
from paylink.outbox import OutboxPublisher
from paylink.runtime import Runtime

payments_router = APIRouter(prefix="/payments", tags=["payments"])
inquiry_router = APIRouter(prefix="/inquiries", tags=["inquiries"])
callbacks_router = APIRouter(prefix="/billers", tags=["biller callbacks"])
refund_admin_router = APIRouter(prefix="/admin/refund-requests", tags=["refunds"])
reports_router = APIRouter(prefix="/admin/reports", tags=["reports"])

CALLBACK_OUTCOMES = {
    "paid": PaymentOutcome.COMPLETED,
    "completed": PaymentOutcome.COMPLETED,
    "success": PaymentOutcome.COMPLETED,
    "failed": PaymentOutcome.FAILED,
    "refused": PaymentOutcome.FAILED,
    "rejected": PaymentOutcome.FAILED,
    "unknown": PaymentOutcome.UNKNOWN,
    "processing": PaymentOutcome.UNKNOWN,
}


class PaymentCreate(BaseModel):
    customer_id: UUID
    service_id: UUID
    amount: Decimal
    customer_inputs: dict[str, str] = Field(default_factory=dict)
    agent_id: UUID | None = None

    @field_validator("amount")
    @classmethod
    def check_amount(cls, value: Decimal) -> Decimal:
        return require_positive_money(value, "amount")


class PaymentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    reference: str
    state: str
    amount: Decimal
    fee: Decimal
    biller_reference: str | None = None
    reason: str | None = None


class AttemptResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    result: str
    biller_reference: str | None
    attempted_at: datetime


class AuditResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    actor: str
    reason: str
    occurred_at: datetime


class PaymentHistoryResponse(BaseModel):
    payment: PaymentResponse
    attempts: list[AttemptResponse]
    audit: list[AuditResponse]


class InquiryBody(BaseModel):
    biller_key: str = Field(min_length=1)
    customer_inputs: dict[str, str] = Field(default_factory=dict)


class InquiryResponse(BaseModel):
    amount: Decimal
    service_fee: Decimal
    total: Decimal
    biller_reference: str


class CallbackBody(BaseModel):
    reference: str = Field(min_length=1)
    status: str = Field(min_length=1)
    message: str | None = None


class RefundRequestBody(BaseModel):
    reason: str = Field(min_length=1, max_length=500)
    agent_id: UUID | None = None
    amount: Decimal | None = None

    @field_validator("amount")
    @classmethod
    def validate_refund_amount(cls, value: Decimal | None) -> Decimal | None:
        if value is not None:
            return require_positive_money(value, "refund amount")
        return value


class RefundReviewBody(BaseModel):
    approve: bool
    reviewer: str = Field(default="support", min_length=1, max_length=120)


class RefundRequestResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    payment_id: UUID
    reason: str
    status: str
    requested_by_customer_id: UUID | None = None
    requested_by_agent_id: UUID | None = None
    amount: Decimal | None = None


class DailyTotalsResponse(BaseModel):
    date: Date
    total_payments: int
    completed_payments: int
    failed_payments: int
    unknown_payments: int
    rejected_payments: int
    fees_earned: Decimal
    commissions_paid: Decimal
    failures_by_biller: dict[str, int]


def _payment_service(session: Session, runtime: Runtime) -> PaymentService:
    return PaymentService(
        session,
        config=runtime.config,
        adapters=runtime.adapters,
        bus=OutboxPublisher(session),
    )


@payments_router.post("", response_model=PaymentResponse, status_code=status.HTTP_201_CREATED)
async def create_payment(
    request: PaymentCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    authorization: str | None = Header(default=None, alias="Authorization"),
    session: Session = Depends(get_db_session),
    runtime: Runtime = Depends(get_runtime),
) -> PaymentView:
    if request.agent_id is not None:
        agent_principal = verify_principal_token(authorization, role="agent")
        if agent_principal is not None and agent_principal != request.agent_id:
            raise HTTPException(status_code=403, detail="Cannot act for another agent")
    else:
        customer_principal = verify_principal_token(authorization, role="customer")
        if customer_principal is not None and customer_principal != request.customer_id:
            raise HTTPException(
                status_code=403, detail="Cannot create payment for another customer"
            )
    service = _payment_service(session, runtime)
    try:
        return await service.create(
            NewPayment(
                customer_id=request.customer_id,
                service_id=request.service_id,
                amount=request.amount,
                customer_inputs=request.customer_inputs,
                agent_id=request.agent_id,
                idempotency_key=idempotency_key,
            )
        )
    except IdempotencyConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except (CustomerNotFound, ServiceNotAvailable) as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except WalletNotFound as error:
        raise HTTPException(status_code=404, detail="Wallet not found") from error
    except (InvalidPaymentRequest, ValueError) as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@payments_router.get("/{reference}", response_model=PaymentResponse)
def read_payment(
    reference: str,
    authorization: str | None = Header(default=None, alias="Authorization"),
    session: Session = Depends(get_db_session),
    runtime: Runtime = Depends(get_runtime),
) -> PaymentView:
    try:
        payment = _payment_service(session, runtime).get(reference)
    except PaymentNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    principal = verify_principal_token(authorization, role="customer")
    if principal is not None and principal != payment.customer_id:
        raise HTTPException(status_code=403, detail="Cannot access another customer's transaction")
    return PaymentView(
        id=payment.id,
        reference=payment.reference,
        state=PaymentState(payment.state),
        amount=payment.amount,
        fee=payment.fee,
        biller_reference=payment.biller_reference,
    )


@payments_router.get("/{reference}/history", response_model=PaymentHistoryResponse)
def read_payment_history(
    reference: str,
    authorization: str | None = Header(default=None, alias="Authorization"),
    session: Session = Depends(get_db_session),
    runtime: Runtime = Depends(get_runtime),
) -> PaymentHistoryResponse:
    try:
        payment = _payment_service(session, runtime).get(reference)
    except PaymentNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    principal = verify_principal_token(authorization, role="customer")
    if principal is not None and principal != payment.customer_id:
        raise HTTPException(status_code=403, detail="Cannot access another customer's transaction")
    attempts = session.scalars(
        select(PaymentAttemptRecord)
        .where(PaymentAttemptRecord.payment_id == payment.id)
        .order_by(PaymentAttemptRecord.attempted_at)
    ).all()
    audit = session.scalars(
        select(AuditRecord)
        .where(AuditRecord.payment_id == payment.id)
        .order_by(AuditRecord.occurred_at)
    ).all()
    return PaymentHistoryResponse(
        payment=PaymentResponse(
            id=payment.id,
            reference=payment.reference,
            state=payment.state,
            amount=payment.amount,
            fee=payment.fee,
            biller_reference=payment.biller_reference,
        ),
        attempts=[AttemptResponse.model_validate(item) for item in attempts],
        audit=[AuditResponse.model_validate(item) for item in audit],
    )


@payments_router.post(
    "/{reference}/refund-requests",
    response_model=RefundRequestResponse,
    status_code=status.HTTP_201_CREATED,
)
def request_refund(
    reference: str,
    request: RefundRequestBody,
    authorization: str | None = Header(default=None, alias="Authorization"),
    session: Session = Depends(get_db_session),
    runtime: Runtime = Depends(get_runtime),
) -> RefundRequestRecord:
    try:
        payment = _payment_service(session, runtime).get(reference)
    except PaymentNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    if PaymentState(payment.state) is not PaymentState.COMPLETED:
        raise HTTPException(
            status_code=409,
            detail="Only a completed payment can be refunded",
        )
    if payment.agent_id is not None and request.agent_id is None:
        raise HTTPException(
            status_code=403,
            detail="Agent-assisted payments must be refunded through their agent",
        )
    existing = session.scalar(
        select(RefundRequestRecord).where(RefundRequestRecord.payment_id == payment.id)
    )
    if existing is not None:
        raise HTTPException(
            status_code=409,
            detail=f"Refund request already exists with status {existing.status}",
        )
    refundable = payment.amount + payment.fee
    refund_amount = request.amount or refundable
    if refund_amount > refundable:
        raise HTTPException(
            status_code=422,
            detail="Refund amount exceeds the eligible payment amount",
        )
    if request.agent_id is not None:
        if payment.agent_id is None or payment.agent_id != request.agent_id:
            raise HTTPException(status_code=403, detail="Agent is not related to this transaction")
        agent_principal = verify_principal_token(authorization, role="agent")
        if agent_principal is not None and agent_principal != request.agent_id:
            raise HTTPException(status_code=403, detail="Cannot act for another agent")
        record = RefundRequestRecord(
            payment_id=payment.id,
            reason=request.reason,
            status="pending",
            requested_by_agent_id=request.agent_id,
            amount=refund_amount,
        )
    else:
        customer_principal = verify_principal_token(authorization, role="customer")
        if customer_principal is not None and customer_principal != payment.customer_id:
            raise HTTPException(
                status_code=403, detail="Cannot refund another customer's transaction"
            )
        record = RefundRequestRecord(
            payment_id=payment.id,
            reason=request.reason,
            status="pending",
            requested_by_customer_id=payment.customer_id,
            amount=refund_amount,
        )
    session.add(record)
    session.commit()
    return record


@refund_admin_router.post("/{request_id}/review", response_model=RefundRequestResponse)
def review_refund(
    request_id: UUID,
    request: RefundReviewBody,
    _actor: str = Depends(require_admin_token),
    session: Session = Depends(get_db_session),
) -> RefundRequestRecord:
    record = session.get(RefundRequestRecord, request_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Refund request not found")
    if record.status != "pending":
        raise HTTPException(status_code=409, detail="Refund request was already reviewed")
    payment = session.get(PaymentRecord, record.payment_id)
    if payment is None:
        raise HTTPException(status_code=404, detail="Payment not found")
    record.status = "approved" if request.approve else "rejected"
    record.reviewed_at = datetime.now(UTC)
    record.reviewed_by = request.reviewer
    if request.approve:
        wallets = WalletService(session)
        refund_amount = record.amount or (payment.amount + payment.fee)
        if record.requested_by_agent_id is not None:
            if payment.agent_id is None or record.requested_by_agent_id != payment.agent_id:
                raise HTTPException(
                    status_code=403, detail="Refund requester is not related to this transaction"
                )
            wallet = wallets.wallet_for_owner("agent", payment.agent_id)
        else:
            wallet = wallets.wallet_for_owner("customer", payment.customer_id)
        wallets.refund(
            wallet.id,
            refund_amount,
            actor=request.reviewer,
            payment_id=payment.id,
        )
    record_audit(
        session,
        actor=request.reviewer,
        reason=f"Refund request {record.status}",
        payment_id=payment.id,
    )
    session.commit()
    return record


@callbacks_router.post("/{biller_key}/callbacks", response_model=PaymentResponse)
def payment_callback(
    biller_key: str,
    request: CallbackBody,
    session: Session = Depends(get_db_session),
    runtime: Runtime = Depends(get_runtime),
) -> PaymentView:
    outcome = CALLBACK_OUTCOMES.get(request.status.lower())
    if outcome is None:
        raise HTTPException(status_code=422, detail="Unknown callback status")
    try:
        return _payment_service(session, runtime).handle_callback(
            biller_key=biller_key,
            biller_reference=request.reference,
            outcome=outcome,
            reason=request.message,
        )
    except PaymentNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@inquiry_router.post("", response_model=InquiryResponse)
async def inquire(
    request: InquiryBody,
    session: Session = Depends(get_db_session),
    runtime: Runtime = Depends(get_runtime),
) -> InquiryResponse:
    try:
        biller = BillerCatalog(session).get_active(request.biller_key)
    except CatalogNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    adapter = runtime.adapters.create(biller.adapter_key)
    try:
        result = await adapter.inquire(
            InquiryRequest(
                service_key=biller.adapter_key,
                customer_inputs=request.customer_inputs,
            )
        )
    except BillerIntegrationError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error
    quote = FeeEngine(runtime.config).quote(biller.adapter_key, result.amount)
    return InquiryResponse(
        amount=result.amount,
        service_fee=quote.service_fee,
        total=quote.total,
        biller_reference=result.biller_reference,
    )


@reports_router.get("/daily", response_model=DailyTotalsResponse)
def daily_totals(
    day: Date | None = Query(default=None, alias="date"),
    _actor: str = Depends(require_admin_token),
    session: Session = Depends(get_db_session),
) -> DailyTotalsResponse:
    report_day = day or datetime.now(UTC).date()
    start = datetime.combine(report_day, time.min, tzinfo=UTC)
    end = start + timedelta(days=1)
    payments = list(
        session.scalars(
            select(PaymentRecord).where(
                PaymentRecord.created_at >= start,
                PaymentRecord.created_at < end,
            )
        )
    )
    states = [PaymentState(payment.state) for payment in payments]
    failed_states = {PaymentState.FAILED, PaymentState.REFUNDED}
    failures = Counter(
        payment.biller_key
        for payment, state in zip(payments, states, strict=True)
        if state in failed_states
    )
    fees_earned = sum(
        (
            payment.fee
            for payment, state in zip(payments, states, strict=True)
            if state is PaymentState.COMPLETED
        ),
        Decimal("0.00"),
    )
    commissions = session.scalar(
        select(func.coalesce(func.sum(LedgerEntryRecord.amount), 0)).where(
            LedgerEntryRecord.entry_type == "commission",
            LedgerEntryRecord.created_at >= start,
            LedgerEntryRecord.created_at < end,
        )
    )
    return DailyTotalsResponse(
        date=report_day,
        total_payments=len(payments),
        completed_payments=states.count(PaymentState.COMPLETED),
        failed_payments=sum(1 for state in states if state in failed_states),
        unknown_payments=states.count(PaymentState.UNKNOWN),
        rejected_payments=states.count(PaymentState.REJECTED),
        fees_earned=fees_earned,
        commissions_paid=Decimal(str(commissions or 0)),
        failures_by_biller=dict(sorted(failures.items())),
    )
