"""Admin console routes.

The operations dashboard (``frontend/``) reads across modules: payments,
wallets, the whole biller catalog, the notification log and a read-only look at
the database. Every route is closed by the administrator token. Reads only
compose data that the owning modules already store; the two writes here (delete
a biller, delete a notification row) are guarded so they can never orphan a
payment.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Mapping
from datetime import UTC, datetime, time, timedelta
from datetime import date as Date
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import String, Table, cast, false, func, or_, select
from sqlalchemy.orm import Session

import paylink.models  # noqa: F401  (every table is registered on Base.metadata)
from paylink.audit import AuditRecord, record_audit
from paylink.auth import check_password_rules, hash_password, require_admin_token
from paylink.config import ConfigError, get_config, update_yaml_section
from paylink.database import Base, get_db_session
from paylink.modules.accounts_wallet.funding import FundingService
from paylink.modules.accounts_wallet.models import (
    CustomerRecord,
    FundingSourceRecord,
    LedgerEntryRecord,
    WalletRecord,
)
from paylink.modules.accounts_wallet.service import WalletService
from paylink.modules.biller_catalog.api import BillerResponse
from paylink.modules.biller_catalog.configuration import (
    adapter_kinds,
    configured_billers,
)
from paylink.modules.biller_catalog.configuration import remove_biller as remove_biller_config
from paylink.modules.biller_catalog.csv_import import (
    BillerCsvImporter,
    CsvImportError,
    ImportPreview,
    ImportResult,
    export_csv,
)
from paylink.modules.biller_catalog.models import (
    BillerRecord,
    BillerServiceRecord,
    RequiredInputRecord,
)
from paylink.modules.notifications.models import NotificationRecord
from paylink.modules.payment_processing.models import PaymentRecord
from paylink.modules.payment_processing.states import PaymentState
from paylink.money import money

console_router = APIRouter(
    prefix="/admin",
    tags=["admin console"],
    dependencies=[Depends(require_admin_token)],
)

HOLD_ENTRY_TYPES = ("hold", "release", "capture")
CUSTOMER_STATUSES = ("active", "blocked")
CUSTOMER_VERIFICATIONS = ("basic", "verified")


class PaymentRow(BaseModel):
    reference: str
    state: str
    biller_key: str
    biller_name: str | None = None
    service_name: str | None = None
    amount: Decimal
    fee: Decimal
    customer_id: UUID
    created_at: datetime


class PaymentPage(BaseModel):
    items: list[PaymentRow]
    total: int
    limit: int
    offset: int
    total_amount: Decimal
    total_fee: Decimal
    by_state: dict[str, int]


class WalletHold(BaseModel):
    payment_id: UUID | None = None
    reference: str | None = None
    amount: Decimal
    opened_at: datetime


class WalletRow(BaseModel):
    id: UUID
    owner_type: str
    owner_id: UUID
    currency: str
    total: Decimal
    held: Decimal
    available: Decimal
    owner_status: str | None = None
    verification_level: str | None = None
    holds: list[WalletHold]


class WalletPage(BaseModel):
    items: list[WalletRow]
    total: int


class CustomerWalletRow(BaseModel):
    id: UUID
    currency: str
    total: Decimal
    held: Decimal
    available: Decimal
    open_holds: int
    open_hold_amount: Decimal


class CustomerRow(BaseModel):
    id: UUID
    verification_level: str
    status: str
    blocked_until: datetime | None = None
    created_at: datetime
    wallet_id: UUID | None = None
    wallet_total: Decimal = Decimal("0.00")
    wallet_held: Decimal = Decimal("0.00")
    wallet_available: Decimal = Decimal("0.00")
    payments_count: int = 0
    payments_total: Decimal = Decimal("0.00")


class CustomerPage(BaseModel):
    items: list[CustomerRow]
    total: int
    limit: int
    offset: int
    by_status: dict[str, int]
    by_verification: dict[str, int]


class CustomerPaymentRow(BaseModel):
    reference: str
    state: str
    biller_key: str
    biller_name: str | None = None
    service_name: str | None = None
    amount: Decimal
    fee: Decimal
    created_at: datetime


class CustomerEvent(BaseModel):
    actor: str
    reason: str
    occurred_at: datetime


class CustomerDetail(BaseModel):
    id: UUID
    verification_level: str
    status: str
    blocked_until: datetime | None = None
    created_at: datetime
    can_log_in: bool = False
    wallets: list[CustomerWalletRow]
    payments: list[CustomerPaymentRow]
    payments_total: int
    billed_total: Decimal
    fee_total: Decimal
    by_state: dict[str, int]
    events: list[CustomerEvent]


class CustomerRecordBody(BaseModel):
    verification_level: str = Field(default="basic", pattern="^(basic|verified)$")
    # Optional: a customer created without one cannot sign in until it is set.
    password: str | None = Field(default=None, min_length=1, max_length=256)


class CustomerRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    verification_level: str
    status: str
    blocked_until: datetime | None = None
    created_at: datetime


class FundingRow(BaseModel):
    id: UUID
    owner_type: str
    owner_id: UUID
    kind: str
    reference: str
    label: str | None = None
    status: str
    opening_balance: Decimal
    available: Decimal
    funded_total: Decimal
    created_at: datetime
    # The owner's wallet, when one is open, so the console can top it up here.
    wallet_id: UUID | None = None


class ReconciliationSummary(BaseModel):
    ok: bool
    debits: Decimal
    credits: Decimal
    difference: Decimal
    unmatched: int
    unfunded_credits: int


class FundingPage(BaseModel):
    items: list[FundingRow]
    total: int
    available_total: Decimal
    funded_total: Decimal
    succeeded: int
    declined: int
    failed: int
    reconciliation: ReconciliationSummary


class CsvTextBody(BaseModel):
    csv_text: str = Field(min_length=1, max_length=1_000_000)
    adapter_kind: str | None = Field(
        default=None,
        max_length=40,
        description=(
            "Protocol adapter used for rows that do not name one. It is written to "
            "config/billers.yaml with every company the import creates."
        ),
    )


class ConfiguredBiller(BaseModel):
    key: str
    name: str | None = None
    adapter: str
    base_url_env: str | None = None


class AdapterCatalog(BaseModel):
    kinds: list[str]
    configured: list[ConfiguredBiller]


class ColumnInfo(BaseModel):
    name: str
    type: str
    nullable: bool
    primary_key: bool


class TableSummary(BaseModel):
    name: str
    columns: list[ColumnInfo]


class TablePage(BaseModel):
    table: str
    columns: list[ColumnInfo]
    rows: list[list[Any]]
    total: int
    limit: int
    offset: int


class NotificationRow(BaseModel):
    id: UUID
    payment_id: UUID
    payment_reference: str | None = None
    channel: str
    status: str
    retry_count: int
    body: str | None = None


class NotificationPage(BaseModel):
    items: list[NotificationRow]
    total: int
    templates: dict[str, str]
    channels: list[str]
    max_retries: int


class TemplateBody(BaseModel):
    key: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9_]+$")
    body: str = Field(min_length=1, max_length=500)


def _day_bounds(day: Date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time.min, tzinfo=UTC)
    return start, start + timedelta(days=1)


def _json_value(value: Any) -> Any:
    """Turn a column value into something JSON can carry unchanged."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, (bytes, bytearray)):
        return value.hex()
    return str(value)


def _columns(table: Table) -> list[ColumnInfo]:
    return [
        ColumnInfo(
            name=column.name,
            type=str(column.type),
            nullable=bool(column.nullable),
            primary_key=bool(column.primary_key),
        )
        for column in table.columns
    ]


def _allowed_table(name: str) -> Table:
    """Only tables this application declares, never arbitrary SQL."""
    table = Base.metadata.tables.get(name)
    if table is None:
        raise HTTPException(status_code=404, detail=f"Unknown table '{name}'")
    return table


# --------------------------------------------------------------------------- #
# payments
# --------------------------------------------------------------------------- #


@console_router.get("/payments", response_model=PaymentPage)
def list_payments(
    state: PaymentState | None = Query(default=None),
    biller_key: str | None = Query(default=None, max_length=80),
    reference: str | None = Query(default=None, max_length=80),
    day: Date | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: Session = Depends(get_db_session),
) -> PaymentPage:
    """Newest first, with the filters the dashboard offers."""
    conditions = []
    if state is not None:
        conditions.append(PaymentRecord.state == state.value)
    if biller_key:
        conditions.append(PaymentRecord.biller_key == biller_key)
    if reference:
        conditions.append(PaymentRecord.reference.ilike(f"%{reference.strip()}%"))
    if day is not None:
        start, end = _day_bounds(day)
        conditions.append(PaymentRecord.created_at >= start)
        conditions.append(PaymentRecord.created_at < end)

    total = session.scalar(select(func.count()).select_from(PaymentRecord).where(*conditions)) or 0
    sums = session.execute(
        select(
            func.coalesce(func.sum(PaymentRecord.amount), 0),
            func.coalesce(func.sum(PaymentRecord.fee), 0),
        ).where(*conditions)
    ).one()
    by_state = {
        str(row_state): count
        for row_state, count in session.execute(
            select(PaymentRecord.state, func.count())
            .where(*conditions)
            .group_by(PaymentRecord.state)
        ).all()
    }

    rows = session.execute(
        select(PaymentRecord, BillerServiceRecord.name, BillerRecord.name)
        .outerjoin(BillerServiceRecord, BillerServiceRecord.id == PaymentRecord.service_id)
        .outerjoin(BillerRecord, BillerRecord.id == BillerServiceRecord.biller_id)
        .where(*conditions)
        .order_by(PaymentRecord.created_at.desc(), PaymentRecord.reference.desc())
        .limit(limit)
        .offset(offset)
    ).all()

    return PaymentPage(
        items=[
            PaymentRow(
                reference=payment.reference,
                state=payment.state,
                biller_key=payment.biller_key,
                biller_name=biller_name,
                service_name=service_name,
                amount=payment.amount,
                fee=payment.fee,
                customer_id=payment.customer_id,
                created_at=payment.created_at,
            )
            for payment, service_name, biller_name in rows
        ],
        total=total,
        limit=limit,
        offset=offset,
        total_amount=Decimal(str(sums[0] or 0)),
        total_fee=Decimal(str(sums[1] or 0)),
        by_state=by_state,
    )


# --------------------------------------------------------------------------- #
# wallets
# --------------------------------------------------------------------------- #


def _open_holds(session: Session, wallet_ids: list[UUID]) -> dict[UUID, list[WalletHold]]:
    """The holds still open per wallet: held minus released and captured, per payment."""
    open_holds: dict[UUID, list[WalletHold]] = defaultdict(list)
    if not wallet_ids:
        return open_holds

    entries = session.execute(
        select(
            LedgerEntryRecord.wallet_id,
            LedgerEntryRecord.payment_id,
            LedgerEntryRecord.entry_type,
            func.sum(LedgerEntryRecord.amount),
            func.min(LedgerEntryRecord.created_at),
        )
        .where(
            LedgerEntryRecord.wallet_id.in_(wallet_ids),
            LedgerEntryRecord.entry_type.in_(HOLD_ENTRY_TYPES),
        )
        .group_by(
            LedgerEntryRecord.wallet_id,
            LedgerEntryRecord.payment_id,
            LedgerEntryRecord.entry_type,
        )
    ).all()

    net: dict[tuple[UUID, UUID | None], Decimal] = defaultdict(lambda: Decimal("0.00"))
    opened: dict[tuple[UUID, UUID | None], datetime] = {}
    for wallet_id, payment_id, entry_type, amount, first_at in entries:
        key = (wallet_id, payment_id)
        value = Decimal(str(amount or 0))
        net[key] += value if entry_type == "hold" else -value
        if entry_type == "hold" and first_at is not None:
            opened[key] = first_at

    references: dict[UUID, str] = {}
    payment_ids = [key[1] for key, value in net.items() if key[1] is not None and value > 0]
    if payment_ids:
        references = dict(
            session.execute(
                select(PaymentRecord.id, PaymentRecord.reference).where(
                    PaymentRecord.id.in_(payment_ids)
                )
            ).all()
        )

    for (wallet_id, payment_id), value in net.items():
        if value <= 0:
            continue
        open_holds[wallet_id].append(
            WalletHold(
                payment_id=payment_id,
                reference=references.get(payment_id) if payment_id else None,
                amount=value,
                opened_at=opened.get((wallet_id, payment_id)) or datetime.now(UTC),
            )
        )
    return open_holds


def _wallet_rows(session: Session, wallets: list[WalletRecord]) -> list[CustomerWalletRow]:
    """Balance and open holds for each wallet, from the ledger."""
    holds = _open_holds(session, [wallet.id for wallet in wallets])
    service = WalletService(session)
    rows = []
    for wallet in wallets:
        balance = service.balance(wallet.id)
        open_for_wallet = holds.get(wallet.id, [])
        rows.append(
            CustomerWalletRow(
                id=wallet.id,
                currency=wallet.currency,
                total=balance.total,
                held=balance.held,
                available=balance.available,
                open_holds=len(open_for_wallet),
                open_hold_amount=money(
                    sum((hold.amount for hold in open_for_wallet), Decimal("0.00"))
                ),
            )
        )
    return rows


@console_router.get("/wallets", response_model=WalletPage)
def list_wallets(
    owner_type: str | None = Query(default=None, pattern="^(customer|agent)$"),
    limit: int = Query(default=100, ge=1, le=200),
    session: Session = Depends(get_db_session),
) -> WalletPage:
    """Every wallet with its ledger-derived balance and the holds still open."""
    wallets = list(
        session.scalars(
            select(WalletRecord)
            .where(*([] if owner_type is None else [WalletRecord.owner_type == owner_type]))
            .order_by(WalletRecord.owner_type, WalletRecord.owner_id)
            .limit(limit)
        )
    )
    wallet_ids = [wallet.id for wallet in wallets]
    open_holds = _open_holds(session, wallet_ids)

    customers = {}
    customer_ids = [wallet.owner_id for wallet in wallets if wallet.owner_type == "customer"]
    if customer_ids:
        customers = {
            customer.id: customer
            for customer in session.scalars(
                select(CustomerRecord).where(CustomerRecord.id.in_(customer_ids))
            )
        }

    service = WalletService(session)
    items = []
    for wallet in wallets:
        balance = service.balance(wallet.id)
        customer = customers.get(wallet.owner_id)
        items.append(
            WalletRow(
                id=wallet.id,
                owner_type=wallet.owner_type,
                owner_id=wallet.owner_id,
                currency=wallet.currency,
                total=balance.total,
                held=balance.held,
                available=balance.available,
                owner_status=None if customer is None else customer.status,
                verification_level=None if customer is None else customer.verification_level,
                holds=sorted(open_holds[wallet.id], key=lambda hold: hold.opened_at),
            )
        )
    return WalletPage(items=items, total=len(items))


# --------------------------------------------------------------------------- #
# customers
# --------------------------------------------------------------------------- #


def _customer_or_404(session: Session, customer_id: UUID) -> CustomerRecord:
    customer = session.get(CustomerRecord, customer_id)
    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return customer


@console_router.get("/customers", response_model=CustomerPage)
def list_customers(
    query: str | None = Query(default=None, max_length=64),
    status_filter: str | None = Query(default=None, alias="status", pattern="^(active|blocked)$"),
    verification: str | None = Query(default=None, pattern="^(basic|verified)$"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: Session = Depends(get_db_session),
) -> CustomerPage:
    """Every customer with their wallet balance and payment count, newest first."""
    conditions = []
    if status_filter:
        conditions.append(CustomerRecord.status == status_filter)
    if verification:
        conditions.append(CustomerRecord.verification_level == verification)
    if query and query.strip():
        # The customer table holds an id only, so the search box takes an id
        # fragment, with or without the dashes. Anything else matches nothing.
        candidate = query.strip()
        if re.fullmatch(r"[0-9a-fA-F-]{4,36}", candidate):
            digits = candidate.replace("-", "").lower()
            conditions.append(
                func.replace(cast(CustomerRecord.id, String), "-", "").like(f"%{digits}%")
            )
        else:
            conditions.append(false())

    total = session.scalar(select(func.count()).select_from(CustomerRecord).where(*conditions)) or 0
    by_status = {
        str(row_status): count
        for row_status, count in session.execute(
            select(CustomerRecord.status, func.count())
            .where(*conditions)
            .group_by(CustomerRecord.status)
        ).all()
    }
    by_verification = {
        str(level): count
        for level, count in session.execute(
            select(CustomerRecord.verification_level, func.count())
            .where(*conditions)
            .group_by(CustomerRecord.verification_level)
        ).all()
    }

    customers = list(
        session.scalars(
            select(CustomerRecord)
            .where(*conditions)
            .order_by(CustomerRecord.created_at.desc(), CustomerRecord.id.desc())
            .limit(limit)
            .offset(offset)
        )
    )
    customer_ids = [customer.id for customer in customers]

    wallets: dict[UUID, WalletRecord] = {}
    wallet_rows: dict[UUID, CustomerWalletRow] = {}
    payment_totals: dict[UUID, tuple[int, Decimal]] = {}
    if customer_ids:
        for wallet in session.scalars(
            select(WalletRecord).where(
                WalletRecord.owner_type == "customer",
                WalletRecord.owner_id.in_(customer_ids),
            )
        ):
            wallets[wallet.owner_id] = wallet
        wallet_rows = {row.id: row for row in _wallet_rows(session, list(wallets.values()))}
        for customer_id, count, amount in session.execute(
            select(
                PaymentRecord.customer_id,
                func.count(),
                func.coalesce(func.sum(PaymentRecord.amount), 0),
            )
            .where(PaymentRecord.customer_id.in_(customer_ids))
            .group_by(PaymentRecord.customer_id)
        ).all():
            payment_totals[customer_id] = (int(count), Decimal(str(amount or 0)))

    items = []
    for customer in customers:
        wallet = wallets.get(customer.id)
        wallet_row = wallet_rows.get(wallet.id) if wallet is not None else None
        count, amount = payment_totals.get(customer.id, (0, Decimal("0.00")))
        items.append(
            CustomerRow(
                id=customer.id,
                verification_level=customer.verification_level,
                status=customer.status,
                blocked_until=customer.blocked_until,
                created_at=customer.created_at,
                wallet_id=None if wallet is None else wallet.id,
                wallet_total=Decimal("0.00") if wallet_row is None else wallet_row.total,
                wallet_held=Decimal("0.00") if wallet_row is None else wallet_row.held,
                wallet_available=Decimal("0.00") if wallet_row is None else wallet_row.available,
                payments_count=count,
                payments_total=amount,
            )
        )
    return CustomerPage(
        items=items,
        total=total,
        limit=limit,
        offset=offset,
        by_status=by_status,
        by_verification=by_verification,
    )


@console_router.post(
    "/customers", response_model=CustomerRecordResponse, status_code=status.HTTP_201_CREATED
)
def create_customer(
    request: CustomerRecordBody, session: Session = Depends(get_db_session)
) -> CustomerRecord:
    """Create one customer. The customer table holds no name or phone yet.

    With a password the customer can sign in with its id at ``POST /auth/login``;
    without one it exists but cannot log in until a password is set.
    """
    password_hash = None
    if request.password is not None:
        check_password_rules(request.password)
        password_hash = hash_password(request.password)
    customer = CustomerRecord(
        verification_level=request.verification_level,
        status="active",
        password_hash=password_hash,
    )
    session.add(customer)
    record_audit(
        session,
        actor="admin",
        reason=(
            f"Customer created from the console ({request.verification_level}"
            f"{', password set' if password_hash else ', no password'})"
        ),
    )
    session.commit()
    return customer


@console_router.get("/customers/{customer_id}", response_model=CustomerDetail)
def read_customer_detail(
    customer_id: UUID, session: Session = Depends(get_db_session)
) -> CustomerDetail:
    """One customer's wallets, payments, verification and recent events."""
    customer = _customer_or_404(session, customer_id)

    wallets = list(
        session.scalars(
            select(WalletRecord)
            .where(
                WalletRecord.owner_type == "customer",
                WalletRecord.owner_id == customer_id,
            )
            .order_by(WalletRecord.id)
        )
    )
    wallet_ids = [wallet.id for wallet in wallets]

    rows = session.execute(
        select(PaymentRecord, BillerServiceRecord.name, BillerRecord.name)
        .outerjoin(BillerServiceRecord, BillerServiceRecord.id == PaymentRecord.service_id)
        .outerjoin(BillerRecord, BillerRecord.id == BillerServiceRecord.biller_id)
        .where(PaymentRecord.customer_id == customer_id)
        .order_by(PaymentRecord.created_at.desc(), PaymentRecord.reference.desc())
        .limit(20)
    ).all()

    count, billed, fees = session.execute(
        select(
            func.count(),
            func.coalesce(func.sum(PaymentRecord.amount), 0),
            func.coalesce(func.sum(PaymentRecord.fee), 0),
        ).where(PaymentRecord.customer_id == customer_id)
    ).one()
    by_state = {
        str(row_state): state_count
        for row_state, state_count in session.execute(
            select(PaymentRecord.state, func.count())
            .where(PaymentRecord.customer_id == customer_id)
            .group_by(PaymentRecord.state)
        ).all()
    }

    event_conditions = [
        AuditRecord.payment_id.in_(
            select(PaymentRecord.id).where(PaymentRecord.customer_id == customer_id)
        )
    ]
    if wallet_ids:
        event_conditions.append(AuditRecord.wallet_id.in_(wallet_ids))
    events = session.execute(
        select(AuditRecord.actor, AuditRecord.reason, AuditRecord.occurred_at)
        .where(or_(*event_conditions))
        .order_by(AuditRecord.occurred_at.desc())
        .limit(20)
    ).all()

    return CustomerDetail(
        id=customer.id,
        verification_level=customer.verification_level,
        status=customer.status,
        blocked_until=customer.blocked_until,
        created_at=customer.created_at,
        can_log_in=customer.password_hash is not None,
        wallets=_wallet_rows(session, wallets),
        payments=[
            CustomerPaymentRow(
                reference=payment.reference,
                state=payment.state,
                biller_key=payment.biller_key,
                biller_name=biller_name,
                service_name=service_name,
                amount=payment.amount,
                fee=payment.fee,
                created_at=payment.created_at,
            )
            for payment, service_name, biller_name in rows
        ],
        payments_total=int(count or 0),
        billed_total=Decimal(str(billed or 0)),
        fee_total=Decimal(str(fees or 0)),
        by_state=by_state,
        events=[
            CustomerEvent(actor=actor, reason=reason, occurred_at=occurred_at)
            for actor, reason, occurred_at in events
        ],
    )


@console_router.post("/customers/{customer_id}/verification", response_model=CustomerRecordResponse)
def verify_customer(
    customer_id: UUID, session: Session = Depends(get_db_session)
) -> CustomerRecord:
    """Move a customer to the verified level from the console."""
    customer = _customer_or_404(session, customer_id)
    if customer.verification_level != "verified":
        customer.verification_level = "verified"
        record_audit(session, actor="admin", reason="Verification upgraded to verified")
        session.commit()
    return customer


@console_router.post(
    "/customers/{customer_id}/wallets",
    response_model=CustomerWalletRow,
    status_code=status.HTTP_201_CREATED,
)
def open_customer_wallet(
    customer_id: UUID, session: Session = Depends(get_db_session)
) -> CustomerWalletRow:
    """Open the customer's wallet, or return the one they already have."""
    _customer_or_404(session, customer_id)
    wallet = session.scalar(
        select(WalletRecord).where(
            WalletRecord.owner_type == "customer",
            WalletRecord.owner_id == customer_id,
        )
    )
    if wallet is None:
        wallet = WalletService(session).open_wallet(owner_type="customer", owner_id=customer_id)
        record_audit(
            session, actor="admin", reason="Wallet opened from the console", wallet_id=wallet.id
        )
        session.commit()
    return _wallet_rows(session, [wallet])[0]


# --------------------------------------------------------------------------- #
# biller catalog
# --------------------------------------------------------------------------- #


@console_router.get("/billers", response_model=list[BillerResponse])
def list_all_billers(session: Session = Depends(get_db_session)) -> list[BillerRecord]:
    """The whole catalog, including billers that are switched off."""
    return list(session.scalars(select(BillerRecord).order_by(BillerRecord.adapter_key)))


@console_router.delete("/billers/{adapter_key}", status_code=status.HTTP_204_NO_CONTENT)
def delete_biller(adapter_key: str, session: Session = Depends(get_db_session)) -> None:
    """Remove a biller and its services. Refused once payments reference them."""
    biller = session.scalar(select(BillerRecord).where(BillerRecord.adapter_key == adapter_key))
    if biller is None:
        raise HTTPException(status_code=404, detail=f"Biller '{adapter_key}' does not exist")

    service_ids = list(
        session.scalars(
            select(BillerServiceRecord.id).where(BillerServiceRecord.biller_id == biller.id)
        )
    )
    if service_ids:
        payments = session.scalar(
            select(func.count())
            .select_from(PaymentRecord)
            .where(PaymentRecord.service_id.in_(service_ids))
        )
        if payments:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"'{biller.name}' still has {payments} payment(s) and cannot be deleted. "
                    "Switch the biller off instead to keep the history intact."
                ),
            )
        session.execute(
            RequiredInputRecord.__table__.delete().where(
                RequiredInputRecord.service_id.in_(service_ids)
            )
        )
        session.execute(
            BillerServiceRecord.__table__.delete().where(BillerServiceRecord.id.in_(service_ids))
        )

    try:
        remove_biller_config(adapter_key)
    except ConfigError as error:
        raise HTTPException(status_code=500, detail=str(error)) from error
    record_audit(session, actor="admin", reason=f"Biller deleted: {adapter_key}")
    session.delete(biller)
    session.commit()


# --------------------------------------------------------------------------- #
# biller catalog: bulk CSV import and export
# --------------------------------------------------------------------------- #


def _configured_adapter_keys() -> list[str]:
    """The adapter keys that config/billers.yaml can route payments to."""
    try:
        return sorted(str(key) for key in get_config().section("billers"))
    except ConfigError:
        return []


@console_router.get("/billers/adapters", response_model=AdapterCatalog)
def list_adapters() -> AdapterCatalog:
    """The protocol adapters an entry may name, and the configured billers."""
    return AdapterCatalog(
        kinds=adapter_kinds(),
        configured=[
            ConfiguredBiller(
                key=key,
                name=str(spec.get("name"))
                if isinstance(spec, Mapping) and spec.get("name")
                else None,
                adapter=str(spec.get("adapter") or key) if isinstance(spec, Mapping) else key,
                base_url_env=str(spec.get("base_url_env"))
                if isinstance(spec, Mapping) and spec.get("base_url_env")
                else None,
            )
            for key, spec in sorted(configured_billers().items())
        ],
    )


def _biller_importer(session: Session, request: CsvTextBody) -> BillerCsvImporter:
    return BillerCsvImporter(
        session,
        adapter_keys=_configured_adapter_keys(),
        default_adapter_kind=request.adapter_kind,
    )


@console_router.post("/billers/import/preview", response_model=ImportPreview)
def preview_biller_import(
    request: CsvTextBody, session: Session = Depends(get_db_session)
) -> ImportPreview:
    """Parse the uploaded CSV and say what would happen. Writes nothing."""
    try:
        return _biller_importer(session, request).preview(request.csv_text)
    except CsvImportError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@console_router.post("/billers/import", response_model=ImportResult)
def import_billers(
    request: CsvTextBody, session: Session = Depends(get_db_session)
) -> ImportResult:
    """Create the rows that passed the preview, one commit per company."""
    try:
        return _biller_importer(session, request).run(request.csv_text)
    except CsvImportError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@console_router.get("/billers/export.csv")
def export_billers(session: Session = Depends(get_db_session)) -> Response:
    """The current catalog as CSV, in the shape the import accepts."""
    return Response(
        content=export_csv(session),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="paylink-billers.csv"'},
    )


# --------------------------------------------------------------------------- #
# notifications
# --------------------------------------------------------------------------- #


def _notification_section() -> dict[str, Any]:
    section = dict(get_config().section("notifications"))
    templates = section.get("templates") or {}
    section["templates"] = {str(key): str(value) for key, value in dict(templates).items()}
    section["channels"] = [str(channel) for channel in section.get("channels") or []]
    return section


@console_router.get("/notifications", response_model=NotificationPage)
def list_notifications(
    status_filter: str | None = Query(default=None, alias="status", max_length=32),
    channel: str | None = Query(default=None, max_length=32),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: Session = Depends(get_db_session),
) -> NotificationPage:
    """The notification log the workers write, newest first."""
    conditions = []
    if status_filter:
        conditions.append(NotificationRecord.status == status_filter)
    if channel:
        conditions.append(NotificationRecord.channel == channel)

    total = (
        session.scalar(select(func.count()).select_from(NotificationRecord).where(*conditions)) or 0
    )
    rows = session.execute(
        select(NotificationRecord, PaymentRecord.reference)
        .outerjoin(PaymentRecord, PaymentRecord.id == NotificationRecord.payment_id)
        .where(*conditions)
        .order_by(NotificationRecord.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()

    section = _notification_section()
    return NotificationPage(
        items=[
            NotificationRow(
                id=record.id,
                payment_id=record.payment_id,
                payment_reference=reference,
                channel=record.channel,
                status=record.status,
                retry_count=record.retry_count,
                body=record.body,
            )
            for record, reference in rows
        ],
        total=total,
        templates=section["templates"],
        channels=section["channels"],
        max_retries=int(section.get("max_retries") or 0),
    )


@console_router.post("/notifications/templates", status_code=status.HTTP_201_CREATED)
def upsert_notification_template(
    request: TemplateBody, session: Session = Depends(get_db_session)
) -> dict[str, str]:
    """Add or replace one message template in notifications.yaml."""
    section = _notification_section()
    templates = dict(section["templates"])
    templates[request.key] = request.body
    section["templates"] = templates
    try:
        update_yaml_section("notifications.yaml", "notifications", section)
    except ConfigError as error:
        raise HTTPException(status_code=500, detail=str(error)) from error
    record_audit(session, actor="admin", reason=f"Notification template saved: {request.key}")
    session.commit()
    return templates


@console_router.delete("/notifications/templates/{key}", status_code=status.HTTP_204_NO_CONTENT)
def delete_notification_template(key: str, session: Session = Depends(get_db_session)) -> None:
    section = _notification_section()
    templates = dict(section["templates"])
    if key not in templates:
        raise HTTPException(status_code=404, detail=f"Template '{key}' does not exist")
    templates.pop(key)
    section["templates"] = templates
    try:
        update_yaml_section("notifications.yaml", "notifications", section)
    except ConfigError as error:
        raise HTTPException(status_code=500, detail=str(error)) from error
    record_audit(session, actor="admin", reason=f"Notification template deleted: {key}")
    session.commit()


@console_router.delete("/notifications/{notification_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_notification(notification_id: UUID, session: Session = Depends(get_db_session)) -> None:
    record = session.get(NotificationRecord, notification_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Notification not found")
    record_audit(session, actor="admin", reason=f"Notification deleted: {notification_id}")
    session.delete(record)
    session.commit()


# --------------------------------------------------------------------------- #
# read-only database browser
# --------------------------------------------------------------------------- #


@console_router.get("/database/tables", response_model=list[TableSummary])
def list_tables() -> list[TableSummary]:
    """The tables this application declares, with their columns."""
    return [
        TableSummary(name=name, columns=_columns(table))
        for name, table in sorted(Base.metadata.tables.items())
    ]


@console_router.get("/database/tables/{table_name}", response_model=TablePage)
def read_table(
    table_name: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: Session = Depends(get_db_session),
) -> TablePage:
    """Rows of one known table. Read-only: there is no write route here."""
    table = _allowed_table(table_name)
    total = session.scalar(select(func.count()).select_from(table)) or 0
    statement = select(table)
    primary_key = list(table.primary_key.columns)
    if primary_key:
        statement = statement.order_by(*primary_key)
    result = session.execute(statement.limit(limit).offset(offset))
    return TablePage(
        table=table_name,
        columns=_columns(table),
        rows=[[_json_value(value) for value in row] for row in result.all()],
        total=total,
        limit=limit,
        offset=offset,
    )


# --------------------------------------------------------------------------- #
# funding sources: where the money comes from
# --------------------------------------------------------------------------- #


def _reconciliation_summary(session: Session) -> ReconciliationSummary:
    summary = FundingService(session).reconcile()
    return ReconciliationSummary(
        ok=summary.ok,
        debits=summary.debits,
        credits=summary.credits,
        difference=summary.difference,
        unmatched=summary.unmatched,
        unfunded_credits=summary.unfunded_credits,
    )


@console_router.get("/funding-sources", response_model=FundingPage)
def list_funding_sources(
    status_filter: str | None = Query(default=None, alias="status", pattern="^(active|removed)$"),
    kind: str | None = Query(default=None, pattern="^(card|bank_account)$"),
    limit: int = Query(default=100, ge=1, le=200),
    session: Session = Depends(get_db_session),
) -> FundingPage:
    """Every card and bank account, what it still has, and what it has paid."""
    conditions = []
    if status_filter:
        conditions.append(FundingSourceRecord.status == status_filter)
    if kind:
        conditions.append(FundingSourceRecord.kind == kind)

    sources = list(
        session.scalars(
            select(FundingSourceRecord)
            .where(*conditions)
            .order_by(FundingSourceRecord.created_at.desc(), FundingSourceRecord.id.desc())
            .limit(limit)
        )
    )
    wallets: dict[tuple[str, UUID], UUID] = {
        (wallet.owner_type, wallet.owner_id): wallet.id
        for wallet in session.scalars(select(WalletRecord))
    }
    service = FundingService(session)
    summary = service.reconcile()
    items = [
        FundingRow(
            id=source.id,
            owner_type=source.owner_type,
            owner_id=source.owner_id,
            kind=source.kind,
            reference=source.reference,
            label=source.label,
            status=source.status,
            opening_balance=source.opening_balance,
            available=service.available(source),
            funded_total=service.funded_total(source),
            created_at=source.created_at,
            wallet_id=wallets.get((source.owner_type, source.owner_id)),
        )
        for source in sources
    ]
    return FundingPage(
        items=items,
        total=len(items),
        available_total=money(sum((item.available for item in items), Decimal("0.00"))),
        funded_total=money(sum((item.funded_total for item in items), Decimal("0.00"))),
        succeeded=summary.succeeded,
        declined=summary.declined,
        failed=summary.failed,
        reconciliation=_reconciliation_summary(session),
    )


@console_router.get("/funding/reconciliation", response_model=ReconciliationSummary)
def funding_reconciliation(session: Session = Depends(get_db_session)) -> ReconciliationSummary:
    """Both ledger sides added up: the debit on the source and the credit on the wallet."""
    return _reconciliation_summary(session)
