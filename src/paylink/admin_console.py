"""Read-only operations console API (``/admin/console``).

The console UI in ``src/paylink/admin`` is an operator view over the whole
system: customers and their wallets, the biller catalog, payments, refund
requests, reconciliation runs, the transactional outbox and a read-only look at
the database.

Every route in this module **reads**. None of them writes, updates or deletes.
The actions the console offers (block a customer, top up a wallet, review a
refund, start a settlement run, edit fees and limits) are sent to the routes
the owning modules already publish, so the business rules stay in one place and
no module is bypassed.

The one number this module computes for itself is the wallet balance, and it is
the same ledger sum ``WalletService.balance`` uses: credits minus captures for
the total, holds minus releases and captures for the held amount.

Access: every route requires an authenticated JWT with the admin role.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import String, case, cast, func, inspect, or_, select
from sqlalchemy.orm import Session

import paylink.models  # noqa: F401  (every table is registered on Base.metadata)
from paylink.api_docs import error_responses
from paylink.audit import AuditRecord
from paylink.auth import require_admin
from paylink.database import Base, get_db_session
from paylink.modules.accounts_wallet.models import (
    AgentRecord,
    CustomerRecord,
    LedgerEntryRecord,
    RefundRequestRecord,
    WalletRecord,
)
from paylink.modules.auth.models import UserRecord
from paylink.modules.biller_catalog.models import (
    BillerRecord,
    BillerServiceRecord,
    RequiredInputRecord,
)
from paylink.modules.notifications.models import NotificationRecord
from paylink.modules.payment_processing.models import PaymentAttemptRecord, PaymentRecord
from paylink.modules.reconciliation.models import (
    ReconciliationItemRecord,
    ReconciliationWatchRecord,
    SettlementRunRecord,
)
from paylink.money import money
from paylink.outbox import EventDeliveryRecord, EventOutboxRecord

console_router = APIRouter(
    prefix="/admin/console",
    tags=["Admin console"],
    dependencies=[Depends(require_admin)],
    include_in_schema=False,
)

AUTH_RESPONSES = error_responses(401, 403)
CREDIT_TYPES = ("top_up", "refund", "commission")
# Only the notifications and reconciliation workers consume the outbox; the
# re-query worker polls due Unknown payments instead of reading events.
CONSUMERS = ("notifications", "reconciliation")
PAGE_LIMIT_MAX = 200


# --------------------------------------------------------------------------
# response models
# --------------------------------------------------------------------------


class CountedMoney(BaseModel):
    count: int = 0
    amount: Decimal = Decimal("0.00")


class CustomerStats(BaseModel):
    total: int
    active: int
    blocked: int
    verified: int
    basic: int
    new_last_7_days: int
    with_login: int


class WalletStats(BaseModel):
    count: int
    total: Decimal
    held: Decimal
    available: Decimal
    customer_wallets: int
    agent_wallets: int


class StateBucket(BaseModel):
    state: str
    count: int
    amount: Decimal
    fee: Decimal


class PaymentStats(BaseModel):
    total: int
    today: int
    volume_today: Decimal
    fees_today: Decimal
    volume_total: Decimal
    fees_total: Decimal
    by_state: list[StateBucket]


class RefundStats(BaseModel):
    total: int
    pending: int
    approved: int
    rejected: int
    pending_amount: Decimal


class OutboxStats(BaseModel):
    events: int
    last_event_at: datetime | None = None
    pending_by_consumer: dict[str, int] = Field(default_factory=dict)
    delivered_by_consumer: dict[str, int] = Field(default_factory=dict)


class ReconciliationStats(BaseModel):
    runs: int
    differences: int
    open_watches: int
    last_run_at: datetime | None = None
    last_run_biller: str | None = None
    last_run_status: str | None = None


class CatalogStats(BaseModel):
    billers: int
    active_billers: int
    services: int
    active_services: int


class PaymentRow(BaseModel):
    id: UUID
    reference: str
    state: str
    amount: Decimal
    fee: Decimal
    biller_key: str
    service_name: str | None = None
    customer_id: UUID
    customer_name: str | None = None
    created_at: datetime


class Overview(BaseModel):
    generated_at: datetime
    customers: CustomerStats
    wallets: WalletStats
    payments: PaymentStats
    refunds: RefundStats
    outbox: OutboxStats
    reconciliation: ReconciliationStats
    catalog: CatalogStats
    recent_payments: list[PaymentRow]


class CustomerRow(BaseModel):
    id: UUID
    name: str | None = None
    mobile: str | None = None
    role: str | None = None
    verification_level: str
    status: str
    blocked_until: datetime | None = None
    created_at: datetime
    wallet_id: UUID | None = None
    wallet_total: Decimal = Decimal("0.00")
    wallet_held: Decimal = Decimal("0.00")
    wallet_available: Decimal = Decimal("0.00")
    payments: int = 0
    billed: Decimal = Decimal("0.00")


class CustomerPage(BaseModel):
    items: list[CustomerRow]
    total: int
    limit: int
    offset: int


class LedgerRow(BaseModel):
    id: UUID
    wallet_id: UUID
    entry_type: str
    amount: Decimal
    payment_id: UUID | None = None
    payment_reference: str | None = None
    created_at: datetime


class AuditRow(BaseModel):
    id: UUID
    actor: str
    reason: str
    payment_id: UUID | None = None
    wallet_id: UUID | None = None
    occurred_at: datetime


class RefundRow(BaseModel):
    id: UUID
    status: str
    reason: str
    amount: Decimal | None = None
    payment_id: UUID
    payment_reference: str | None = None
    payment_state: str | None = None
    customer_id: UUID | None = None
    customer_name: str | None = None
    requested_by: str | None = None
    requested_at: datetime
    reviewed_at: datetime | None = None
    reviewed_by: str | None = None


class CustomerDetail(BaseModel):
    customer: CustomerRow
    ledger: list[LedgerRow]
    payments: list[PaymentRow]
    refunds: list[RefundRow]
    audit: list[AuditRow]
    by_state: list[StateBucket]


class WalletRow(BaseModel):
    id: UUID
    owner_type: str
    owner_id: UUID
    owner_name: str | None = None
    owner_status: str | None = None
    currency: str
    total: Decimal
    held: Decimal
    available: Decimal
    entries: int
    last_entry_at: datetime | None = None


class WalletPage(BaseModel):
    items: list[WalletRow]
    total: int
    limit: int
    offset: int


class WalletDetail(BaseModel):
    wallet: WalletRow
    ledger: list[LedgerRow]
    payments: list[PaymentRow]


class PaymentPage(BaseModel):
    items: list[PaymentRow]
    total: int
    limit: int
    offset: int
    volume: Decimal
    fees: Decimal
    by_state: list[StateBucket]


class AttemptRow(BaseModel):
    id: UUID
    biller_reference: str | None = None
    result: str
    attempted_at: datetime


class NotificationRow(BaseModel):
    id: UUID
    channel: str
    status: str
    retry_count: int
    body: str | None = None


class PaymentDetail(BaseModel):
    payment: PaymentRow
    biller_reference: str | None = None
    attempts: list[AttemptRow]
    ledger: list[LedgerRow]
    audit: list[AuditRow]
    refunds: list[RefundRow]
    notifications: list[NotificationRow]


class RefundPage(BaseModel):
    items: list[RefundRow]
    total: int
    limit: int
    offset: int
    by_status: dict[str, int]


class ReconciliationRunRow(BaseModel):
    id: UUID
    biller_key: str
    status: str
    run_date: datetime
    differences: int
    samples: list[str]


class WatchRow(BaseModel):
    id: UUID
    reference: str
    status: str
    created_at: datetime
    resolved_at: datetime | None = None
    payment_id: UUID


class ReconciliationPage(BaseModel):
    runs: list[ReconciliationRunRow]
    watches: list[WatchRow]


class OutboxEventRow(BaseModel):
    id: int
    event_type: str
    occurred_at: datetime
    delivered_to: list[str]
    pending_for: list[str]
    payload: str


class OutboxPage(BaseModel):
    stats: OutboxStats
    events: list[OutboxEventRow]


class RequiredInputRow(BaseModel):
    field_name: str
    data_type: str


class ServiceRow(BaseModel):
    id: UUID
    name: str
    minimum_amount: Decimal
    maximum_amount: Decimal
    active: bool
    required_inputs: list[RequiredInputRow]
    payments: int


class BillerRow(BaseModel):
    id: UUID
    name: str
    adapter_key: str
    active: bool
    services: list[ServiceRow]


class TableSummary(BaseModel):
    name: str
    rows: int
    columns: int
    module: str


class ColumnInfo(BaseModel):
    name: str
    type: str
    nullable: bool
    primary_key: bool
    default: str | None = None


class TablePage(BaseModel):
    name: str
    columns: list[ColumnInfo]
    rows: list[dict[str, Any]]
    total: int
    limit: int
    offset: int


class WriteRow(BaseModel):
    table: str
    at: datetime
    label: str
    detail: str | None = None
    row_id: str | None = None


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------


def _wallet_balances(
    session: Session, wallet_ids: list[UUID] | None = None
) -> dict[UUID, tuple[Decimal, Decimal, Decimal]]:
    """total, held, available per wallet id, from the ledger only."""
    amount = LedgerEntryRecord.amount
    credits = func.coalesce(
        func.sum(
            case((LedgerEntryRecord.entry_type.in_(CREDIT_TYPES), amount), else_=Decimal("0"))
        ),
        Decimal("0"),
    )
    captured = func.coalesce(
        func.sum(case((LedgerEntryRecord.entry_type == "capture", amount), else_=Decimal("0"))),
        Decimal("0"),
    )
    holds = func.coalesce(
        func.sum(case((LedgerEntryRecord.entry_type == "hold", amount), else_=Decimal("0"))),
        Decimal("0"),
    )
    released = func.coalesce(
        func.sum(case((LedgerEntryRecord.entry_type == "release", amount), else_=Decimal("0"))),
        Decimal("0"),
    )
    statement = select(
        LedgerEntryRecord.wallet_id,
        (credits - captured).label("total"),
        (holds - released - captured).label("held"),
    )
    if wallet_ids is not None:
        if not wallet_ids:
            return {}
        statement = statement.where(LedgerEntryRecord.wallet_id.in_(wallet_ids))
    statement = statement.group_by(LedgerEntryRecord.wallet_id)
    balances: dict[UUID, tuple[Decimal, Decimal, Decimal]] = {}
    for wallet_id, total, held in session.execute(statement).all():
        total = money(Decimal(total))
        held = money(Decimal(held))
        balances[wallet_id] = (total, held, money(total - held))
    return balances


def _state_buckets(session: Session, *conditions: Any) -> list[StateBucket]:
    statement = (
        select(
            PaymentRecord.state,
            func.count(PaymentRecord.id),
            func.coalesce(func.sum(PaymentRecord.amount), Decimal("0")),
            func.coalesce(func.sum(PaymentRecord.fee), Decimal("0")),
        )
        .group_by(PaymentRecord.state)
        .order_by(func.count(PaymentRecord.id).desc())
    )
    if conditions:
        statement = statement.where(*conditions)
    return [
        StateBucket(
            state=state, count=count, amount=money(Decimal(amount)), fee=money(Decimal(fee))
        )
        for state, count, amount, fee in session.execute(statement).all()
    ]


def _payment_rows(session: Session, statement: Any) -> list[PaymentRow]:
    rows: list[PaymentRow] = []
    for payment, service_name, customer_name in session.execute(statement).all():
        rows.append(
            PaymentRow(
                id=payment.id,
                reference=payment.reference,
                state=payment.state,
                amount=money(payment.amount),
                fee=money(payment.fee),
                biller_key=payment.biller_key,
                service_name=service_name,
                customer_id=payment.customer_id,
                customer_name=customer_name,
                created_at=payment.created_at,
            )
        )
    return rows


def _payment_select() -> Any:
    return (
        select(PaymentRecord, BillerServiceRecord.name, UserRecord.name)
        .join(BillerServiceRecord, BillerServiceRecord.id == PaymentRecord.service_id, isouter=True)
        .join(UserRecord, UserRecord.id == PaymentRecord.customer_id, isouter=True)
    )


def _ledger_rows(session: Session, statement: Any) -> list[LedgerRow]:
    rows: list[LedgerRow] = []
    for entry, reference in session.execute(statement).all():
        rows.append(
            LedgerRow(
                id=entry.id,
                wallet_id=entry.wallet_id,
                entry_type=entry.entry_type,
                amount=money(entry.amount),
                payment_id=entry.payment_id,
                payment_reference=reference,
                created_at=entry.created_at,
            )
        )
    return rows


def _ledger_select() -> Any:
    return select(LedgerEntryRecord, PaymentRecord.reference).join(
        PaymentRecord, PaymentRecord.id == LedgerEntryRecord.payment_id, isouter=True
    )


def _refund_rows(session: Session, statement: Any) -> list[RefundRow]:
    rows: list[RefundRow] = []
    for refund, reference, state, customer_name in session.execute(statement).all():
        rows.append(
            RefundRow(
                id=refund.id,
                status=refund.status,
                reason=refund.reason,
                amount=None if refund.amount is None else money(refund.amount),
                payment_id=refund.payment_id,
                payment_reference=reference,
                payment_state=state,
                customer_id=refund.requested_by_customer_id,
                customer_name=customer_name,
                requested_by=(
                    "agent"
                    if refund.requested_by_agent_id is not None
                    else ("customer" if refund.requested_by_customer_id is not None else "admin")
                ),
                requested_at=refund.requested_at,
                reviewed_at=refund.reviewed_at,
                reviewed_by=refund.reviewed_by,
            )
        )
    return rows


def _refund_select() -> Any:
    return (
        select(RefundRequestRecord, PaymentRecord.reference, PaymentRecord.state, UserRecord.name)
        .join(PaymentRecord, PaymentRecord.id == RefundRequestRecord.payment_id, isouter=True)
        .join(UserRecord, UserRecord.id == PaymentRecord.customer_id, isouter=True)
    )


def _audit_rows(session: Session, statement: Any) -> list[AuditRow]:
    return [
        AuditRow(
            id=record.id,
            actor=record.actor,
            reason=record.reason,
            payment_id=record.payment_id,
            wallet_id=record.wallet_id,
            occurred_at=record.occurred_at,
        )
        for record in session.scalars(statement).all()
    ]


def _outbox_stats(session: Session) -> OutboxStats:
    events = session.scalar(select(func.count(EventOutboxRecord.id))) or 0
    last_event_at = session.scalar(select(func.max(EventOutboxRecord.occurred_at)))
    pending: dict[str, int] = {}
    delivered: dict[str, int] = {}
    for consumer in CONSUMERS:
        delivered_ids = select(EventDeliveryRecord.event_id).where(
            EventDeliveryRecord.consumer == consumer
        )
        pending[consumer] = (
            session.scalar(
                select(func.count(EventOutboxRecord.id)).where(
                    EventOutboxRecord.id.not_in(delivered_ids)
                )
            )
            or 0
        )
        delivered[consumer] = (
            session.scalar(
                select(func.count(EventDeliveryRecord.id)).where(
                    EventDeliveryRecord.consumer == consumer
                )
            )
            or 0
        )
    return OutboxStats(
        events=events,
        last_event_at=last_event_at,
        pending_by_consumer=pending,
        delivered_by_consumer=delivered,
    )


def _customer_row(
    session: Session,
    customer: CustomerRecord,
    user: UserRecord | None,
    balance: tuple[Decimal, Decimal, Decimal] | None,
    wallet_id: UUID | None,
    payments: int,
    billed: Decimal,
) -> CustomerRow:
    total, held, available = balance or (Decimal("0.00"), Decimal("0.00"), Decimal("0.00"))
    return CustomerRow(
        id=customer.id,
        name=user.name if user is not None else None,
        mobile=user.mobile if user is not None else None,
        role=user.role if user is not None else None,
        verification_level=customer.verification_level,
        status=customer.status,
        blocked_until=customer.blocked_until,
        created_at=customer.created_at,
        wallet_id=wallet_id,
        wallet_total=total,
        wallet_held=held,
        wallet_available=available,
        payments=payments,
        billed=money(billed),
    )


def _customer_wallets(session: Session, customer_ids: list[UUID]) -> dict[UUID, WalletRecord]:
    if not customer_ids:
        return {}
    wallets = session.scalars(
        select(WalletRecord).where(
            WalletRecord.owner_type == "customer",
            WalletRecord.owner_id.in_(customer_ids),
        )
    ).all()
    return {wallet.owner_id: wallet for wallet in wallets}


def _customer_payment_totals(
    session: Session, customer_ids: list[UUID]
) -> dict[UUID, tuple[int, Decimal]]:
    if not customer_ids:
        return {}
    rows = session.execute(
        select(
            PaymentRecord.customer_id,
            func.count(PaymentRecord.id),
            func.coalesce(func.sum(PaymentRecord.amount + PaymentRecord.fee), Decimal("0")),
        )
        .where(PaymentRecord.customer_id.in_(customer_ids))
        .group_by(PaymentRecord.customer_id)
    ).all()
    return {customer_id: (count, amount) for customer_id, count, amount in rows}


# --------------------------------------------------------------------------
# overview
# --------------------------------------------------------------------------


@console_router.get(
    "/overview",
    response_model=Overview,
    summary="[Admin only] Console overview",
    description=(
        "Read-only dashboard: customer, wallet, payment, refund, outbox, "
        "reconciliation and catalog totals plus the five most recent payments."
    ),
    responses=AUTH_RESPONSES,
)
def read_overview(session: Session = Depends(get_db_session)) -> Overview:
    now = datetime.now(UTC)
    week_ago = now - timedelta(days=7)
    day_start = datetime.combine(now.date(), datetime.min.time(), tzinfo=UTC)

    customers_total = session.scalar(select(func.count(CustomerRecord.id))) or 0
    customers_active = (
        session.scalar(
            select(func.count(CustomerRecord.id)).where(CustomerRecord.status == "active")
        )
        or 0
    )
    customers_verified = (
        session.scalar(
            select(func.count(CustomerRecord.id)).where(
                CustomerRecord.verification_level == "verified"
            )
        )
        or 0
    )
    customers_new = (
        session.scalar(
            select(func.count(CustomerRecord.id)).where(CustomerRecord.created_at >= week_ago)
        )
        or 0
    )
    customers_with_login = session.scalar(select(func.count(UserRecord.id))) or 0
    customer_stats = CustomerStats(
        total=customers_total,
        active=customers_active,
        blocked=customers_total - customers_active,
        verified=customers_verified,
        basic=customers_total - customers_verified,
        new_last_7_days=customers_new,
        with_login=customers_with_login,
    )

    balances = _wallet_balances(session)
    wallet_rows = session.execute(select(WalletRecord.id, WalletRecord.owner_type)).all()
    empty = (Decimal("0.00"), Decimal("0.00"), Decimal("0.00"))
    wallet_total = sum(
        (balances.get(wallet_id, empty)[0] for wallet_id, _ in wallet_rows), Decimal()
    )
    wallet_held = sum(
        (balances.get(wallet_id, empty)[1] for wallet_id, _ in wallet_rows), Decimal()
    )
    wallet_available = sum(
        (balances.get(wallet_id, empty)[2] for wallet_id, _ in wallet_rows), Decimal()
    )
    wallet_stats = WalletStats(
        count=len(wallet_rows),
        total=money(wallet_total),
        held=money(wallet_held),
        available=money(wallet_available),
        customer_wallets=sum(1 for _, owner_type in wallet_rows if owner_type == "customer"),
        agent_wallets=sum(1 for _, owner_type in wallet_rows if owner_type == "agent"),
    )

    payment_total = session.scalar(select(func.count(PaymentRecord.id))) or 0
    volume_total = session.scalar(
        select(func.coalesce(func.sum(PaymentRecord.amount), Decimal("0")))
    )
    fees_total = session.scalar(select(func.coalesce(func.sum(PaymentRecord.fee), Decimal("0"))))
    today = (
        session.execute(
            select(
                func.count(PaymentRecord.id),
                func.coalesce(func.sum(PaymentRecord.amount), Decimal("0")),
                func.coalesce(func.sum(PaymentRecord.fee), Decimal("0")),
            ).where(PaymentRecord.created_at >= day_start)
        ).one()
    )
    payment_stats = PaymentStats(
        total=payment_total,
        today=today[0] or 0,
        volume_today=money(Decimal(today[1] or 0)),
        fees_today=money(Decimal(today[2] or 0)),
        volume_total=money(Decimal(volume_total or 0)),
        fees_total=money(Decimal(fees_total or 0)),
        by_state=_state_buckets(session),
    )

    refund_rows = session.execute(
        select(RefundRequestRecord.status, func.count(RefundRequestRecord.id))
        .group_by(RefundRequestRecord.status)
    ).all()
    refund_counts = {status: count for status, count in refund_rows}
    pending_amount = session.scalar(
        select(func.coalesce(func.sum(RefundRequestRecord.amount), Decimal("0"))).where(
            RefundRequestRecord.status == "pending"
        )
    )
    refund_stats = RefundStats(
        total=sum(refund_counts.values()),
        pending=refund_counts.get("pending", 0),
        approved=refund_counts.get("approved", 0),
        rejected=refund_counts.get("rejected", 0),
        pending_amount=money(Decimal(pending_amount or 0)),
    )

    last_run = session.scalars(
        select(SettlementRunRecord).order_by(SettlementRunRecord.run_date.desc()).limit(1)
    ).first()
    reconciliation_stats = ReconciliationStats(
        runs=session.scalar(select(func.count(SettlementRunRecord.id))) or 0,
        differences=session.scalar(select(func.count(ReconciliationItemRecord.id))) or 0,
        open_watches=(
            session.scalar(
                select(func.count(ReconciliationWatchRecord.id)).where(
                    ReconciliationWatchRecord.resolved_at.is_(None)
                )
            )
            or 0
        ),
        last_run_at=last_run.run_date if last_run is not None else None,
        last_run_biller=last_run.biller_key if last_run is not None else None,
        last_run_status=last_run.status if last_run is not None else None,
    )

    catalog_stats = CatalogStats(
        billers=session.scalar(select(func.count(BillerRecord.id))) or 0,
        active_billers=session.scalar(
            select(func.count(BillerRecord.id)).where(BillerRecord.active.is_(True))
        )
        or 0,
        services=session.scalar(select(func.count(BillerServiceRecord.id))) or 0,
        active_services=session.scalar(
            select(func.count(BillerServiceRecord.id)).where(BillerServiceRecord.active.is_(True))
        )
        or 0,
    )

    recent = _payment_rows(
        session, _payment_select().order_by(PaymentRecord.created_at.desc()).limit(6)
    )

    return Overview(
        generated_at=now,
        customers=customer_stats,
        wallets=wallet_stats,
        payments=payment_stats,
        refunds=refund_stats,
        outbox=_outbox_stats(session),
        reconciliation=reconciliation_stats,
        catalog=catalog_stats,
        recent_payments=recent,
    )


# --------------------------------------------------------------------------
# customers
# --------------------------------------------------------------------------


@console_router.get(
    "/customers",
    response_model=CustomerPage,
    summary="[Admin only] List customers",
    description="Read-only customer list with wallet balance and payment totals.",
    responses=AUTH_RESPONSES,
)
def list_customers(
    q: str = Query(default="", max_length=120, description="Name, mobile or customer id."),
    status: str = Query(default="", max_length=32, description="active or blocked."),
    verification: str = Query(default="", max_length=32, description="basic or verified."),
    limit: int = Query(default=25, ge=1, le=PAGE_LIMIT_MAX),
    offset: int = Query(default=0, ge=0),
    session: Session = Depends(get_db_session),
) -> CustomerPage:
    statement = (
        select(CustomerRecord, UserRecord)
        .join(UserRecord, UserRecord.id == CustomerRecord.id, isouter=True)
    )
    conditions = []
    if q.strip():
        term = f"%{q.strip()}%"
        conditions.append(
            or_(
                UserRecord.name.ilike(term),
                UserRecord.mobile.ilike(term),
                cast(CustomerRecord.id, String).ilike(term),
            )
        )
    if status.strip():
        conditions.append(CustomerRecord.status == status.strip())
    if verification.strip():
        conditions.append(CustomerRecord.verification_level == verification.strip())
    if conditions:
        statement = statement.where(*conditions)

    total = session.scalar(select(func.count()).select_from(statement.subquery())) or 0
    rows = session.execute(
        statement.order_by(CustomerRecord.created_at.desc()).limit(limit).offset(offset)
    ).all()
    customer_ids = [customer.id for customer, _ in rows]
    wallets = _customer_wallets(session, customer_ids)
    balances = _wallet_balances(session, [wallet.id for wallet in wallets.values()])
    totals = _customer_payment_totals(session, customer_ids)

    items = []
    for customer, user in rows:
        wallet = wallets.get(customer.id)
        count, billed = totals.get(customer.id, (0, Decimal("0")))
        items.append(
            _customer_row(
                session,
                customer,
                user,
                balances.get(wallet.id) if wallet is not None else None,
                wallet.id if wallet is not None else None,
                count,
                billed,
            )
        )
    return CustomerPage(items=items, total=total, limit=limit, offset=offset)


@console_router.get(
    "/customers/{customer_id}",
    response_model=CustomerDetail,
    summary="[Admin only] Read one customer",
    description=(
        "Read-only customer detail: the profile, wallet ledger, recent payments, "
        "refund requests and the audit trail of its payments."
    ),
    responses=AUTH_RESPONSES,
)
def read_customer(customer_id: UUID, session: Session = Depends(get_db_session)) -> CustomerDetail:
    customer = session.get(CustomerRecord, customer_id)
    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    user = session.get(UserRecord, customer_id)
    wallet = session.scalar(
        select(WalletRecord).where(
            WalletRecord.owner_type == "customer", WalletRecord.owner_id == customer_id
        )
    )
    balances = _wallet_balances(session, [wallet.id]) if wallet is not None else {}
    totals = _customer_payment_totals(session, [customer_id])
    count, billed = totals.get(customer_id, (0, Decimal("0")))
    row = _customer_row(
        session,
        customer,
        user,
        balances.get(wallet.id) if wallet is not None else None,
        wallet.id if wallet is not None else None,
        count,
        billed,
    )

    ledger = _ledger_rows(
        session,
        _ledger_select()
        .where(LedgerEntryRecord.wallet_id == wallet.id)
        .order_by(LedgerEntryRecord.created_at.desc())
        .limit(25)
        if wallet is not None
        else _ledger_select().where(LedgerEntryRecord.wallet_id.is_(None)).limit(0),
    )
    payments = _payment_rows(
        session,
        _payment_select()
        .where(PaymentRecord.customer_id == customer_id)
        .order_by(PaymentRecord.created_at.desc())
        .limit(25),
    )
    refunds = _refund_rows(
        session,
        _refund_select()
        .where(PaymentRecord.customer_id == customer_id)
        .order_by(RefundRequestRecord.requested_at.desc())
        .limit(25),
    )
    audit = _audit_rows(
        session,
        select(AuditRecord)
        .where(
            or_(
                AuditRecord.payment_id.in_(
                    select(PaymentRecord.id).where(PaymentRecord.customer_id == customer_id)
                ),
                AuditRecord.wallet_id == (wallet.id if wallet is not None else None),
            )
        )
        .order_by(AuditRecord.occurred_at.desc())
        .limit(25),
    )
    return CustomerDetail(
        customer=row,
        ledger=ledger,
        payments=payments,
        refunds=refunds,
        audit=audit,
        by_state=_state_buckets(session, PaymentRecord.customer_id == customer_id),
    )


def _wallet_row(
    session: Session,
    wallet: WalletRecord,
    owner_name: str | None,
    balances: dict[UUID, tuple[Decimal, Decimal, Decimal]],
    counts: dict[UUID, int],
    last_entry: dict[UUID, datetime | None],
) -> WalletRow:
    total, held, available = balances.get(
        wallet.id, (Decimal("0.00"), Decimal("0.00"), Decimal("0.00"))
    )
    status = None
    if wallet.owner_type == "customer":
        customer = session.get(CustomerRecord, wallet.owner_id)
        status = customer.status if customer is not None else None
    elif wallet.owner_type == "agent":
        agent = session.get(AgentRecord, wallet.owner_id)
        status = agent.status if agent is not None else None
    return WalletRow(
        id=wallet.id,
        owner_type=wallet.owner_type,
        owner_id=wallet.owner_id,
        owner_name=owner_name,
        owner_status=status,
        currency=wallet.currency,
        total=total,
        held=held,
        available=available,
        entries=counts.get(wallet.id, 0),
        last_entry_at=last_entry.get(wallet.id),
    )


# --------------------------------------------------------------------------
# wallets and funding
# --------------------------------------------------------------------------


@console_router.get(
    "/wallets",
    response_model=WalletPage,
    summary="[Admin only] List wallets",
    description="Read-only wallet list with ledger balance, holds and entry counts.",
    responses=AUTH_RESPONSES,
)
def list_wallets(
    q: str = Query(default="", max_length=120, description="Owner name or wallet id."),
    owner_type: str = Query(default="", max_length=16, description="customer or agent."),
    limit: int = Query(default=25, ge=1, le=PAGE_LIMIT_MAX),
    offset: int = Query(default=0, ge=0),
    session: Session = Depends(get_db_session),
) -> WalletPage:
    statement = select(WalletRecord, UserRecord.name).join(
        UserRecord, UserRecord.id == WalletRecord.owner_id, isouter=True
    )
    conditions = []
    if q.strip():
        term = f"%{q.strip()}%"
        conditions.append(
            or_(UserRecord.name.ilike(term), cast(WalletRecord.id, String).ilike(term))
        )
    if owner_type.strip():
        conditions.append(WalletRecord.owner_type == owner_type.strip())
    if conditions:
        statement = statement.where(*conditions)
    total = session.scalar(select(func.count()).select_from(statement.subquery())) or 0
    rows = session.execute(statement.order_by(WalletRecord.id).limit(limit).offset(offset)).all()
    wallet_ids = [wallet.id for wallet, _ in rows]
    balances = _wallet_balances(session, wallet_ids)
    counts = dict(
        session.execute(
            select(LedgerEntryRecord.wallet_id, func.count(LedgerEntryRecord.id))
            .where(LedgerEntryRecord.wallet_id.in_(wallet_ids) if wallet_ids else None)
            .group_by(LedgerEntryRecord.wallet_id)
        ).all()
    ) if wallet_ids else {}
    last_entry = dict(
        session.execute(
            select(LedgerEntryRecord.wallet_id, func.max(LedgerEntryRecord.created_at))
            .where(LedgerEntryRecord.wallet_id.in_(wallet_ids) if wallet_ids else None)
            .group_by(LedgerEntryRecord.wallet_id)
        ).all()
    ) if wallet_ids else {}

    items = []
    for wallet, owner_name in rows:
        items.append(_wallet_row(session, wallet, owner_name, balances, counts, last_entry))
    return WalletPage(items=items, total=total, limit=limit, offset=offset)


@console_router.get(
    "/wallets/{wallet_id}",
    response_model=WalletDetail,
    summary="[Admin only] Read one wallet",
    description=(
        "Read-only wallet detail: balance, the full ledger with payment references "
        "and the payments that moved this wallet."
    ),
    responses=AUTH_RESPONSES,
)
def read_wallet(wallet_id: UUID, session: Session = Depends(get_db_session)) -> WalletDetail:
    wallet = session.get(WalletRecord, wallet_id)
    if wallet is None:
        raise HTTPException(status_code=404, detail="Wallet not found")
    owner_name = session.scalar(select(UserRecord.name).where(UserRecord.id == wallet.owner_id))
    balances = _wallet_balances(session, [wallet.id])
    entries = session.scalar(
        select(func.count(LedgerEntryRecord.id)).where(LedgerEntryRecord.wallet_id == wallet.id)
    )
    last_entry_at = session.scalar(
        select(func.max(LedgerEntryRecord.created_at)).where(
            LedgerEntryRecord.wallet_id == wallet.id
        )
    )
    row = _wallet_row(
        session,
        wallet,
        owner_name,
        balances,
        {wallet.id: entries or 0},
        {wallet.id: last_entry_at},
    )
    ledger = _ledger_rows(
        session,
        _ledger_select()
        .where(LedgerEntryRecord.wallet_id == wallet.id)
        .order_by(LedgerEntryRecord.created_at.desc(), LedgerEntryRecord.id.desc())
        .limit(100),
    )
    payments = _payment_rows(
        session,
        _payment_select()
        .where(PaymentRecord.customer_id == wallet.owner_id)
        .order_by(PaymentRecord.created_at.desc())
        .limit(25),
    )
    return WalletDetail(wallet=row, ledger=ledger, payments=payments)


# --------------------------------------------------------------------------
# payments and refunds
# --------------------------------------------------------------------------


@console_router.get(
    "/payments",
    response_model=PaymentPage,
    summary="[Admin only] List payments",
    description="Read-only payment list with state, biller and customer filters.",
    responses=AUTH_RESPONSES,
)
def list_payments(
    q: str = Query(default="", max_length=120, description="Payment reference."),
    state: str = Query(default="", max_length=32),
    biller: str = Query(default="", max_length=80),
    limit: int = Query(default=25, ge=1, le=PAGE_LIMIT_MAX),
    offset: int = Query(default=0, ge=0),
    session: Session = Depends(get_db_session),
) -> PaymentPage:
    conditions = []
    if q.strip():
        conditions.append(PaymentRecord.reference.ilike(f"%{q.strip()}%"))
    if biller.strip():
        conditions.append(PaymentRecord.biller_key == biller.strip())
    if state.strip():
        conditions.append(PaymentRecord.state == state.strip())

    base = _payment_select()
    if conditions:
        base = base.where(*conditions)
    total = session.scalar(select(func.count()).select_from(base.subquery())) or 0
    items = _payment_rows(
        session, base.order_by(PaymentRecord.created_at.desc()).limit(limit).offset(offset)
    )

    sums = session.execute(
        select(
            func.coalesce(func.sum(PaymentRecord.amount), Decimal("0")),
            func.coalesce(func.sum(PaymentRecord.fee), Decimal("0")),
        ).where(*conditions)
        if conditions
        else select(
            func.coalesce(func.sum(PaymentRecord.amount), Decimal("0")),
            func.coalesce(func.sum(PaymentRecord.fee), Decimal("0")),
        )
    ).one()
    return PaymentPage(
        items=items,
        total=total,
        limit=limit,
        offset=offset,
        volume=money(Decimal(sums[0] or 0)),
        fees=money(Decimal(sums[1] or 0)),
        by_state=_state_buckets(session, *conditions),
    )


@console_router.get(
    "/payments/{reference}",
    response_model=PaymentDetail,
    summary="[Admin only] Read one payment",
    description=(
        "Read-only payment detail: the biller attempts, ledger movements, refund "
        "requests, audit trail and notification rows."
    ),
    responses=AUTH_RESPONSES,
)
def read_payment(reference: str, session: Session = Depends(get_db_session)) -> PaymentDetail:
    payment = session.scalar(select(PaymentRecord).where(PaymentRecord.reference == reference))
    if payment is None:
        raise HTTPException(status_code=404, detail="Payment not found")
    rows = _payment_rows(session, _payment_select().where(PaymentRecord.id == payment.id))
    attempts = [
        AttemptRow(
            id=item.id,
            biller_reference=item.biller_reference,
            result=item.result,
            attempted_at=item.attempted_at,
        )
        for item in session.scalars(
            select(PaymentAttemptRecord)
            .where(PaymentAttemptRecord.payment_id == payment.id)
            .order_by(PaymentAttemptRecord.attempted_at)
        ).all()
    ]
    ledger = _ledger_rows(
        session,
        _ledger_select()
        .where(LedgerEntryRecord.payment_id == payment.id)
        .order_by(LedgerEntryRecord.created_at),
    )
    audit = _audit_rows(
        session,
        select(AuditRecord)
        .where(AuditRecord.payment_id == payment.id)
        .order_by(AuditRecord.occurred_at),
    )
    refunds = _refund_rows(
        session,
        _refund_select()
        .where(RefundRequestRecord.payment_id == payment.id)
        .order_by(RefundRequestRecord.requested_at),
    )
    notifications = [
        NotificationRow(
            id=item.id,
            channel=item.channel,
            status=item.status,
            retry_count=item.retry_count,
            body=item.body,
        )
        for item in session.scalars(
            select(NotificationRecord)
            .where(NotificationRecord.payment_id == payment.id)
            .order_by(NotificationRecord.id)
        ).all()
    ]
    return PaymentDetail(
        payment=rows[0],
        biller_reference=payment.biller_reference,
        attempts=attempts,
        ledger=ledger,
        audit=audit,
        refunds=refunds,
        notifications=notifications,
    )


@console_router.get(
    "/refunds",
    response_model=RefundPage,
    summary="[Admin only] List refund requests",
    description=(
        "Read-only refund request list. Reviewing one uses "
        "POST /admin/refund-requests/{id}/review."
    ),
    responses=AUTH_RESPONSES,
)
def list_refunds(
    status: str = Query(default="", max_length=32),
    q: str = Query(default="", max_length=120, description="Payment reference."),
    limit: int = Query(default=25, ge=1, le=PAGE_LIMIT_MAX),
    offset: int = Query(default=0, ge=0),
    session: Session = Depends(get_db_session),
) -> RefundPage:
    base = _refund_select()
    conditions = []
    if status.strip():
        conditions.append(RefundRequestRecord.status == status.strip())
    if q.strip():
        conditions.append(PaymentRecord.reference.ilike(f"%{q.strip()}%"))
    if conditions:
        base = base.where(*conditions)
    total = session.scalar(select(func.count()).select_from(base.subquery())) or 0
    items = _refund_rows(
        session,
        base.order_by(RefundRequestRecord.requested_at.desc()).limit(limit).offset(offset),
    )
    by_status = dict(
        session.execute(
            select(RefundRequestRecord.status, func.count(RefundRequestRecord.id)).group_by(
                RefundRequestRecord.status
            )
        ).all()
    )
    return RefundPage(
        items=items, total=total, limit=limit, offset=offset, by_status=by_status
    )


# --------------------------------------------------------------------------
# reconciliation and outbox
# --------------------------------------------------------------------------


@console_router.get(
    "/reconciliation",
    response_model=ReconciliationPage,
    summary="[Admin only] Reconciliation runs and watches",
    description=(
        "Read-only reconciliation view: settlement runs with their difference counts "
        "and the Unknown payments waiting on a settlement file."
    ),
    responses=AUTH_RESPONSES,
)
def read_reconciliation(session: Session = Depends(get_db_session)) -> ReconciliationPage:
    runs = session.scalars(
        select(SettlementRunRecord).order_by(SettlementRunRecord.run_date.desc()).limit(25)
    ).all()
    run_ids = [run.id for run in runs]
    difference_counts: dict[UUID, int] = {}
    samples: dict[UUID, list[str]] = {}
    if run_ids:
        for run_id, difference in session.execute(
            select(ReconciliationItemRecord.run_id, ReconciliationItemRecord.difference)
            .where(ReconciliationItemRecord.run_id.in_(run_ids))
            .order_by(ReconciliationItemRecord.id)
        ).all():
            difference_counts[run_id] = difference_counts.get(run_id, 0) + 1
            samples.setdefault(run_id, [])
            if len(samples[run_id]) < 3:
                samples[run_id].append(difference)
    watches = session.scalars(
        select(ReconciliationWatchRecord)
        .order_by(ReconciliationWatchRecord.created_at.desc())
        .limit(25)
    ).all()
    return ReconciliationPage(
        runs=[
            ReconciliationRunRow(
                id=run.id,
                biller_key=run.biller_key,
                status=run.status,
                run_date=run.run_date,
                differences=difference_counts.get(run.id, 0),
                samples=samples.get(run.id, []),
            )
            for run in runs
        ],
        watches=[
            WatchRow(
                id=watch.id,
                reference=watch.reference,
                status=watch.status,
                created_at=watch.created_at,
                resolved_at=watch.resolved_at,
                payment_id=watch.payment_id,
            )
            for watch in watches
        ],
    )


@console_router.get(
    "/outbox",
    response_model=OutboxPage,
    summary="[Admin only] Outbox and worker progress",
    description=(
        "Read-only outbox view: the newest domain events, which consumers have "
        "delivered each one, and how many events are still pending per worker."
    ),
    responses=AUTH_RESPONSES,
)
def read_outbox(
    limit: int = Query(default=25, ge=1, le=100),
    event_type: str = Query(default="", max_length=64),
    session: Session = Depends(get_db_session),
) -> OutboxPage:
    statement = select(EventOutboxRecord)
    if event_type.strip():
        statement = statement.where(EventOutboxRecord.event_type == event_type.strip())
    events = session.scalars(statement.order_by(EventOutboxRecord.id.desc()).limit(limit)).all()
    event_ids = [event.id for event in events]
    deliveries: dict[int, list[str]] = {}
    if event_ids:
        for event_id, consumer in session.execute(
            select(EventDeliveryRecord.event_id, EventDeliveryRecord.consumer).where(
                EventDeliveryRecord.event_id.in_(event_ids)
            )
        ).all():
            deliveries.setdefault(event_id, []).append(consumer)
    rows = []
    for event in events:
        delivered = deliveries.get(event.id, [])
        rows.append(
            OutboxEventRow(
                id=event.id,
                event_type=event.event_type,
                occurred_at=event.occurred_at,
                delivered_to=delivered,
                pending_for=[consumer for consumer in CONSUMERS if consumer not in delivered],
                payload=event.payload,
            )
        )
    return OutboxPage(stats=_outbox_stats(session), events=rows)


# --------------------------------------------------------------------------
# biller catalog
# --------------------------------------------------------------------------


@console_router.get(
    "/billers",
    response_model=list[BillerRow],
    summary="[Admin only] Every biller and service",
    description="Read-only catalog view, including inactive billers and services.",
    responses=AUTH_RESPONSES,
)
def list_catalog(session: Session = Depends(get_db_session)) -> list[BillerRow]:
    billers = session.scalars(select(BillerRecord).order_by(BillerRecord.name)).all()
    services = session.scalars(
        select(BillerServiceRecord).order_by(BillerServiceRecord.name)
    ).all()
    inputs = session.scalars(select(RequiredInputRecord)).all()
    payments = dict(
        session.execute(
            select(PaymentRecord.service_id, func.count(PaymentRecord.id)).group_by(
                PaymentRecord.service_id
            )
        ).all()
    )
    inputs_by_service: dict[UUID, list[RequiredInputRow]] = {}
    for item in inputs:
        inputs_by_service.setdefault(item.service_id, []).append(
            RequiredInputRow(field_name=item.field_name, data_type=item.data_type)
        )
    services_by_biller: dict[UUID, list[ServiceRow]] = {}
    for service in services:
        services_by_biller.setdefault(service.biller_id, []).append(
            ServiceRow(
                id=service.id,
                name=service.name,
                minimum_amount=money(service.minimum_amount),
                maximum_amount=money(service.maximum_amount),
                active=service.active,
                required_inputs=inputs_by_service.get(service.id, []),
                payments=payments.get(service.id, 0),
            )
        )
    return [
        BillerRow(
            id=biller.id,
            name=biller.name,
            adapter_key=biller.adapter_key,
            active=biller.active,
            services=services_by_biller.get(biller.id, []),
        )
        for biller in billers
    ]


# --------------------------------------------------------------------------
# read-only database explorer
# --------------------------------------------------------------------------

TIME_COLUMNS = (
    "created_at",
    "occurred_at",
    "attempted_at",
    "requested_at",
    "delivered_at",
    "run_date",
)

TABLE_MODULES = {
    "users": "auth",
    "login_attempts": "auth",
    "customers": "accounts & wallet",
    "agents": "accounts & wallet",
    "wallets": "accounts & wallet",
    "ledger_entries": "accounts & wallet",
    "refund_requests": "accounts & wallet",
    "billers": "biller catalog",
    "biller_services": "biller catalog",
    "required_inputs": "biller catalog",
    "payments": "payment processing",
    "payment_attempts": "payment processing",
    "idempotency_records": "payment processing",
    "settlement_runs": "reconciliation",
    "reconciliation_items": "reconciliation",
    "reconciliation_watches": "reconciliation",
    "notifications": "notifications",
    "event_outbox": "outbox / event bus",
    "event_deliveries": "outbox / event bus",
    "audit_records": "audit",
}


def _table_or_404(name: str) -> Any:
    table = Base.metadata.tables.get(name)
    if table is None:
        raise HTTPException(status_code=404, detail="Unknown table")
    return table


def _cell(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return repr(bytes(value))
    if isinstance(value, (dict, list)):
        return json.dumps(value)
    return value


@console_router.get(
    "/database/tables",
    response_model=list[TableSummary],
    summary="[Admin only] List database tables",
    description="Read-only. Every table in the schema with its row and column counts.",
    responses=AUTH_RESPONSES,
)
def list_tables(session: Session = Depends(get_db_session)) -> list[TableSummary]:
    inspector = inspect(session.get_bind())
    summaries = []
    for table in Base.metadata.sorted_tables:
        rows = session.scalar(select(func.count()).select_from(table)) or 0
        summaries.append(
            TableSummary(
                name=table.name,
                rows=rows,
                columns=len(inspector.get_columns(table.name)),
                module=TABLE_MODULES.get(table.name, "other"),
            )
        )
    return summaries


@console_router.get(
    "/database/tables/{table_name}",
    response_model=TablePage,
    summary="[Admin only] Read one table",
    description=(
        "Read-only page of one table: its columns and its rows. Values are returned "
        "as text, so nothing is edited from here."
    ),
    responses=AUTH_RESPONSES,
)
def read_table(
    table_name: str,
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    filter: list[str] = Query(
        default=[],
        description="Repeatable exact match filter written as column=value.",
        examples=["wallet_id=7c1d2e3f-4a5b-6c7d-8e9f-0a1b2c3d4e5f"],
    ),
    session: Session = Depends(get_db_session),
) -> TablePage:
    table = _table_or_404(table_name)
    inspector = inspect(session.get_bind())
    primary_keys = {column.name for column in table.primary_key.columns}
    columns = [
        ColumnInfo(
            name=column["name"],
            type=str(column["type"]),
            nullable=bool(column["nullable"]),
            primary_key=column["name"] in primary_keys,
            default=None if column.get("default") is None else str(column.get("default")),
        )
        for column in inspector.get_columns(table.name)
    ]
    conditions = []
    for item in filter:
        column_name, _, value = item.partition("=")
        column = table.c.get(column_name.strip())
        if column is None:
            raise HTTPException(status_code=422, detail=f"Unknown column {column_name!r}")
        conditions.append(cast(column, String) == value.strip())
    count_statement = select(func.count()).select_from(table)
    if conditions:
        count_statement = count_statement.where(*conditions)
    total = session.scalar(count_statement) or 0
    statement = select(table).where(*conditions).limit(limit).offset(offset)
    # Newest first where the table records a write time, so a page of rows reads
    # like a log of what just happened. Otherwise fall back to the primary key.
    time_column = next((name for name in TIME_COLUMNS if name in table.c), None)
    if time_column is not None:
        statement = statement.order_by(table.c[time_column].desc())
    elif table.primary_key.columns:
        statement = statement.order_by(
            *[table.c[column.name] for column in table.primary_key.columns]
        )
    rows = [
        {name: _cell(value) for name, value in row._mapping.items()}
        for row in session.execute(statement).all()
    ]
    return TablePage(
        name=table.name,
        columns=columns,
        rows=rows,
        total=total,
        limit=limit,
        offset=offset,
    )


# The tables that record when a row was written, with the column that holds the
# time and the two columns that make a row readable in a list.
WRITE_SOURCES: tuple[tuple[str, str, str, str | None], ...] = (
    ("payments", "created_at", "reference", "state"),
    ("ledger_entries", "created_at", "entry_type", "amount"),
    ("payment_attempts", "attempted_at", "result", "biller_reference"),
    ("refund_requests", "requested_at", "status", "reason"),
    ("customers", "created_at", "status", "verification_level"),
    ("users", "created_at", "name", "mobile"),
    ("event_outbox", "occurred_at", "event_type", None),
    ("event_deliveries", "delivered_at", "consumer", None),
    ("audit_records", "occurred_at", "reason", "actor"),
    ("settlement_runs", "run_date", "biller_key", "status"),
    ("reconciliation_watches", "created_at", "reference", "status"),
)


@console_router.get(
    "/database/recent",
    response_model=list[WriteRow],
    summary="[Admin only] Recent writes across the schema",
    description=(
        "Read-only. The newest rows from every table that records a write time, "
        "merged newest first, so an action can be traced to the rows it wrote."
    ),
    responses=AUTH_RESPONSES,
)
def read_recent_writes(
    limit: int = Query(default=40, ge=1, le=200),
    table: str = Query(default="", max_length=64, description="Only this table."),
    session: Session = Depends(get_db_session),
) -> list[WriteRow]:
    rows: list[WriteRow] = []
    for name, time_column, label_column, detail_column in WRITE_SOURCES:
        if table.strip() and table.strip() != name:
            continue
        source = Base.metadata.tables[name]
        statement = (
            select(source)
            .where(source.c[time_column].is_not(None))
            .order_by(source.c[time_column].desc())
            .limit(limit)
        )
        for row in session.execute(statement).all():
            occurred_at = row._mapping[time_column]
            label = str(row._mapping.get(label_column) or "")
            detail = None
            if detail_column is not None and row._mapping.get(detail_column) is not None:
                detail = str(row._mapping.get(detail_column))
            row_id = None
            if source.primary_key.columns:
                key = list(source.primary_key.columns)[0].name
                row_id = str(row._mapping.get(key))
            rows.append(
                WriteRow(
                    table=name,
                    at=occurred_at,
                    label=label,
                    detail=detail,
                    row_id=row_id,
                )
            )
    rows.sort(key=lambda item: item.at, reverse=True)
    return rows[:limit]


__all__ = ["console_router"]
