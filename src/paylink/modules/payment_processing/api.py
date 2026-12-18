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

from paylink.api_docs import error_responses
from paylink.audit import AuditRecord, record_audit
from paylink.auth import Principal, get_current_user, require_admin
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

payments_router = APIRouter(prefix="/payments", tags=["Payments & Fraud"])
inquiry_router = APIRouter(prefix="/inquiries", tags=["Payments & Fraud"])
callbacks_router = APIRouter(prefix="/billers", tags=["Billers"])
refund_admin_router = APIRouter(prefix="/admin/refund-requests", tags=["Admin"])
reports_router = APIRouter(prefix="/admin/reports", tags=["Admin"])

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
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "service_id": "3c4d5e6f-7a8b-4c9d-8e0f-1a2b3c4d5e6f",
                    "amount": "100.00",
                    "customer_inputs": {"meter_number": "12345"},
                }
            ]
        }
    )
    customer_id: UUID | None = Field(
        default=None,
        description=(
            "Customer to pay for. Normal users are bound to the token user id; "
            "sending another id returns 403. Admin may choose a customer."
        ),
    )
    service_id: UUID = Field(description="Biller service identifier to pay.")
    amount: Decimal = Field(
        description="Payment amount in EGP, a positive value with at most 2 decimals.",
        examples=["100.00"],
    )
    customer_inputs: dict[str, str] = Field(
        default_factory=dict,
        max_length=50,
        description="Biller-required inputs such as meter_number.",
        examples=[{"meter_number": "12345"}],
    )
    agent_id: UUID | None = Field(
        default=None,
        description=(
            "Agent collecting the payment. Only the matching agent token or admin may set it."
        ),
    )

    @field_validator("amount")
    @classmethod
    def check_amount(cls, value: Decimal) -> Decimal:
        return require_positive_money(value, "amount")

    @field_validator("customer_inputs")
    @classmethod
    def check_inputs(cls, value: dict[str, str]) -> dict[str, str]:
        for key, item in value.items():
            if len(key) > 120 or len(item) > 500:
                raise ValueError("customer input keys and values are too long")
        return value


class PaymentResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "examples": [
                {
                    "id": "6f7a8b9c-0d1e-4f2a-9b3c-4d5e6f7a8b9c",
                    "reference": "PL-ABC123DEF456",
                    "state": "completed",
                    "amount": "100.00",
                    "fee": "2.50",
                    "biller_reference": "E-1",
                    "reason": None,
                }
            ]
        },
    )
    id: UUID = Field(description="Payment identifier.")
    reference: str = Field(description="Public payment reference.", examples=["PL-ABC123DEF456"])
    state: str = Field(description="Payment state.", examples=["completed"])
    amount: Decimal = Field(description="Payment amount in EGP.", examples=["100.00"])
    fee: Decimal = Field(description="Service fee in EGP.", examples=["2.50"])
    biller_reference: str | None = Field(
        default=None, description="Reference returned by the biller.", examples=["E-1"]
    )
    reason: str | None = Field(
        default=None, description="Rejection, failure or retry reason when present."
    )


class AttemptResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "examples": [
                {
                    "result": "completed",
                    "biller_reference": "E-1",
                    "attempted_at": "2026-12-18T10:00:00Z",
                }
            ]
        },
    )
    result: str = Field(description="Biller attempt outcome.", examples=["completed"])
    biller_reference: str | None = Field(default=None, description="Biller reference.")
    attempted_at: datetime = Field(description="UTC attempt time.")


class AuditResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "examples": [
                {
                    "actor": "system",
                    "reason": "Payment completed",
                    "occurred_at": "2026-12-18T10:00:00Z",
                }
            ]
        },
    )
    actor: str = Field(description="Actor that caused the event.", examples=["system"])
    reason: str = Field(description="Audit reason.", examples=["Payment completed"])
    occurred_at: datetime = Field(description="UTC event time.")


class PaymentHistoryResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "payment": {
                        "id": "6f7a8b9c-0d1e-4f2a-9b3c-4d5e6f7a8b9c",
                        "reference": "PL-ABC123DEF456",
                        "state": "completed",
                        "amount": "100.00",
                        "fee": "2.50",
                        "biller_reference": "E-1",
                        "reason": None,
                    },
                    "attempts": [
                        {
                            "result": "completed",
                            "biller_reference": "E-1",
                            "attempted_at": "2026-12-18T10:00:00Z",
                        }
                    ],
                    "audit": [
                        {
                            "actor": "system",
                            "reason": "Payment completed",
                            "occurred_at": "2026-12-18T10:00:00Z",
                        }
                    ],
                }
            ]
        }
    )
    payment: PaymentResponse = Field(description="Current payment state.")
    attempts: list[AttemptResponse] = Field(description="Biller attempts in time order.")
    audit: list[AuditResponse] = Field(description="Audit trail for this payment.")


class InquiryBody(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "biller_key": "electroco",
                    "customer_inputs": {"meter_number": "12345"},
                }
            ]
        }
    )
    biller_key: str = Field(
        min_length=1,
        max_length=80,
        description="Active biller adapter key.",
        examples=["electroco"],
    )
    customer_inputs: dict[str, str] = Field(
        default_factory=dict,
        max_length=50,
        description="Biller input fields for the inquiry.",
        examples=[{"meter_number": "12345"}],
    )


class InquiryResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "amount": "350.00",
                    "service_fee": "2.50",
                    "total": "352.50",
                    "biller_reference": "E-INQ",
                }
            ]
        }
    )
    amount: Decimal = Field(description="Bill amount returned by the biller.", examples=["350.00"])
    service_fee: Decimal = Field(description="Fee for paying this bill.", examples=["2.50"])
    total: Decimal = Field(description="Amount plus fee.", examples=["352.50"])
    biller_reference: str = Field(description="Biller inquiry reference.", examples=["E-INQ"])


class CallbackBody(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{"reference": "T-1", "status": "paid", "message": "Asynchronous result"}]
        }
    )
    reference: str = Field(
        min_length=1,
        max_length=120,
        description="Biller reference for the asynchronous payment.",
        examples=["T-1"],
    )
    status: str = Field(
        min_length=1,
        max_length=32,
        description=(
            "Biller status word: paid, completed, success, failed, refused, unknown or processing."
        ),
        examples=["paid"],
    )
    message: str | None = Field(
        default=None, max_length=500, description="Optional biller reason or message."
    )


class RefundRequestBody(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={"examples": [{"reason": "Paid twice", "amount": "100.00"}]}
    )
    reason: str = Field(
        min_length=1,
        max_length=500,
        description="Why the refund is requested.",
        examples=["Paid twice"],
    )
    agent_id: UUID | None = Field(
        default=None, description="Agent token id for agent-assisted refunds."
    )
    amount: Decimal | None = Field(
        default=None,
        description="Optional partial refund amount in EGP. Must not exceed amount plus fee.",
        examples=["100.00"],
    )

    @field_validator("amount")
    @classmethod
    def validate_refund_amount(cls, value: Decimal | None) -> Decimal | None:
        if value is not None:
            return require_positive_money(value, "refund amount")
        return value


class RefundReviewBody(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={"examples": [{"approve": True, "reviewer": "support-1"}]}
    )
    approve: bool = Field(description="True approves and credits the wallet; false rejects.")
    reviewer: str = Field(
        default="support",
        min_length=1,
        max_length=120,
        description="Name of the reviewing support agent.",
        examples=["support-1"],
    )


class RefundRequestResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "examples": [
                {
                    "id": "8b9c0d1e-2f3a-4b4c-9d5e-6f7a8b9c0d1e",
                    "payment_id": "6f7a8b9c-0d1e-4f2a-9b3c-4d5e6f7a8b9c",
                    "reason": "Paid twice",
                    "status": "pending",
                    "requested_by_customer_id": "0b6f1a52-6f2a-4d3b-8f7e-1a2b3c4d5e6f",
                    "requested_by_agent_id": None,
                    "amount": "100.00",
                }
            ]
        },
    )
    id: UUID = Field(description="Refund request identifier.")
    payment_id: UUID = Field(description="Related payment id.")
    reason: str = Field(description="Request reason.", examples=["Paid twice"])
    status: str = Field(description="pending, approved or rejected.", examples=["pending"])
    requested_by_customer_id: UUID | None = Field(default=None, description="Requesting customer.")
    requested_by_agent_id: UUID | None = Field(default=None, description="Requesting agent.")
    amount: Decimal | None = Field(default=None, description="Refund amount in EGP.")


class DailyTotalsResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "date": "2026-12-18",
                    "total_payments": 2,
                    "completed_payments": 1,
                    "failed_payments": 1,
                    "unknown_payments": 0,
                    "rejected_payments": 0,
                    "fees_earned": "2.50",
                    "commissions_paid": "1.00",
                    "failures_by_biller": {"electroco": 1},
                }
            ]
        }
    )
    date: Date = Field(description="UTC report date.", examples=["2026-12-18"])
    total_payments: int = Field(description="Payments created on the day.", examples=[2])
    completed_payments: int = Field(description="Completed payments.", examples=[1])
    failed_payments: int = Field(description="Failed or refunded payments.", examples=[1])
    unknown_payments: int = Field(description="Unknown payments.", examples=[0])
    rejected_payments: int = Field(description="Rejected payments.", examples=[0])
    fees_earned: Decimal = Field(description="Fees from completed payments.", examples=["2.50"])
    commissions_paid: Decimal = Field(description="Agent commissions paid.", examples=["1.00"])
    failures_by_biller: dict[str, int] = Field(
        description="Failed payment counts keyed by biller.", examples=[{"electroco": 1}]
    )


def _payment_service(session: Session, runtime: Runtime) -> PaymentService:
    return PaymentService(
        session,
        config=runtime.config,
        adapters=runtime.adapters,
        bus=OutboxPublisher(session),
    )


def _ensure_payment_access(payment: PaymentRecord, principal: Principal) -> None:
    if principal.is_admin:
        return
    if payment.customer_id == principal.id:
        return
    if principal.role == "agent" and payment.agent_id == principal.id:
        return
    raise HTTPException(status_code=403, detail="Cannot access another customer's transaction")


@payments_router.post(
    "",
    response_model=PaymentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a payment",
    description=(
        "Protected endpoint. Validates the request, applies fraud limits, holds funds, "
        "calls the biller adapter and moves the ledger. The payment is tied to the token "
        "user id, not to a customer_id in the body. Send a unique Idempotency-Key header: "
        "the same key and same data returns the original result; the same key with "
        "different data returns 409. Biller errors become an Unknown payment with the "
        "hold still in place."
    ),
    operation_id="create_payment",
    responses=error_responses(401, 403, 404, 409, 422),
)
async def create_payment(
    request: PaymentCreate,
    idempotency_key: str | None = Header(
        default=None,
        alias="Idempotency-Key",
        description=(
            "Client-generated unique key for safe retries. Same key and same body returns "
            "the first result; same key and different body returns 409. Max 255 characters."
        ),
        examples=["pay-7f3c2a9e-001"],
        max_length=255,
    ),
    principal: Principal = Depends(get_current_user),
    session: Session = Depends(get_db_session),
    runtime: Runtime = Depends(get_runtime),
) -> PaymentView:
    if principal.is_admin or principal.role == "agent":
        customer_id = request.customer_id or principal.id
    else:
        if request.customer_id is not None and request.customer_id != principal.id:
            raise HTTPException(
                status_code=403, detail="Cannot create payment for another customer"
            )
        customer_id = principal.id

    if request.agent_id is not None and not principal.is_admin:
        if principal.role != "agent" or principal.id != request.agent_id:
            raise HTTPException(status_code=403, detail="Cannot act for another agent")

    service = _payment_service(session, runtime)
    try:
        return await service.create(
            NewPayment(
                customer_id=customer_id,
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


@payments_router.get(
    "/{reference}",
    response_model=PaymentResponse,
    summary="Read a payment",
    description=(
        "Protected endpoint. Returns a payment by reference. Normal users can read only "
        "their own payments; admin can read any payment."
    ),
    operation_id="read_payment",
    responses=error_responses(401, 403, 404),
)
def read_payment(
    reference: str,
    principal: Principal = Depends(get_current_user),
    session: Session = Depends(get_db_session),
    runtime: Runtime = Depends(get_runtime),
) -> PaymentView:
    try:
        payment = _payment_service(session, runtime).get(reference)
    except PaymentNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    _ensure_payment_access(payment, principal)
    return PaymentView(
        id=payment.id,
        reference=payment.reference,
        state=PaymentState(payment.state),
        amount=payment.amount,
        fee=payment.fee,
        biller_reference=payment.biller_reference,
    )


@payments_router.get(
    "/{reference}/history",
    response_model=PaymentHistoryResponse,
    summary="Read payment history",
    description=(
        "Protected endpoint. Returns the payment, all biller attempts and the audit trail. "
        "Normal users can read only their own payments; admin can read any payment."
    ),
    operation_id="read_payment_history",
    responses=error_responses(401, 403, 404),
)
def read_payment_history(
    reference: str,
    principal: Principal = Depends(get_current_user),
    session: Session = Depends(get_db_session),
    runtime: Runtime = Depends(get_runtime),
) -> PaymentHistoryResponse:
    try:
        payment = _payment_service(session, runtime).get(reference)
    except PaymentNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    _ensure_payment_access(payment, principal)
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
    summary="Request a refund for a completed payment",
    description=(
        "Protected endpoint. Creates a pending refund request for a completed payment. "
        "Only the paying customer (or the related agent, or admin) can request it. "
        "A payment can have only one refund request (409). Partial amounts are allowed."
    ),
    operation_id="request_refund",
    responses=error_responses(401, 403, 404, 409, 422),
)
def request_refund(
    reference: str,
    request: RefundRequestBody,
    principal: Principal = Depends(get_current_user),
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
        if not principal.is_admin and (
            principal.role != "agent" or principal.id != request.agent_id
        ):
            raise HTTPException(status_code=403, detail="Cannot act for another agent")
        if payment.agent_id is None or payment.agent_id != request.agent_id:
            raise HTTPException(status_code=403, detail="Agent is not related to this transaction")
        record = RefundRequestRecord(
            payment_id=payment.id,
            reason=request.reason,
            status="pending",
            requested_by_agent_id=request.agent_id,
            amount=refund_amount,
        )
    else:
        if not principal.is_admin and principal.id != payment.customer_id:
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


@refund_admin_router.post(
    "/{request_id}/review",
    response_model=RefundRequestResponse,
    summary="[Admin only] Approve or reject a refund request",
    description=(
        "Admin-only endpoint. Approves a pending refund (credits the customer or agent "
        "wallet) or rejects it. Reviewed requests cannot be reviewed again (409)."
    ),
    operation_id="admin_review_refund",
    responses=error_responses(401, 403, 404, 409, 422),
)
def review_refund(
    request_id: UUID,
    request: RefundReviewBody,
    _principal: Principal = Depends(require_admin),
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


@callbacks_router.post(
    "/{biller_key}/callbacks",
    response_model=PaymentResponse,
    summary="[Internal] Receive a biller asynchronous callback",
    description=(
        "Internal-only endpoint. Called by biller or mock-biller servers that cannot "
        "hold a user token, so it stays public. It accepts paid/failed/unknown status "
        "words and ignores duplicate callbacks. Do not call it from a user client."
    ),
    operation_id="internal_biller_callback",
    responses=error_responses(404, 422),
)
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


@inquiry_router.post(
    "",
    response_model=InquiryResponse,
    summary="Inquire a bill amount and fee",
    description=(
        "Protected endpoint for any authenticated user. Calls the biller inquiry adapter "
        "and returns the bill amount, configured service fee and total before paying. "
        "Biller failures return 502."
    ),
    operation_id="inquiry_bill",
    responses=error_responses(401, 404, 422, 502),
)
async def inquire(
    request: InquiryBody,
    _principal: Principal = Depends(get_current_user),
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


@reports_router.get(
    "/daily",
    response_model=DailyTotalsResponse,
    summary="[Admin only] Daily payments report",
    description=(
        "Admin-only endpoint. Returns payment counts, fees, commissions and per-biller "
        "failures for one UTC date (default today). Optional date filter uses YYYY-MM-DD."
    ),
    operation_id="admin_daily_report",
    responses=error_responses(401, 403, 422),
)
def daily_totals(
    day: Date | None = Query(
        default=None,
        alias="date",
        description="UTC report date in YYYY-MM-DD format. Defaults to today.",
        examples=["2026-12-18"],
    ),
    _principal: Principal = Depends(require_admin),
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
