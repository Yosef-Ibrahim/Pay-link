"""Accounts and wallet HTTP routes (P1)."""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from paylink.audit import record_audit
from paylink.auth import require_admin_token
from paylink.database import get_db_session
from paylink.modules.accounts_wallet.models import (
    AgentRecord,
    CustomerRecord,
    LedgerEntryRecord,
    WalletRecord,
)
from paylink.modules.accounts_wallet.service import (
    WalletNotFound,
    WalletService,
)
from paylink.money import require_positive_money

customers_router = APIRouter(prefix="/customers", tags=["customers"])
wallets_router = APIRouter(prefix="/wallets", tags=["wallets"])
accounts_admin_router = APIRouter(prefix="/admin/customers", tags=["customers"])


class CustomerCreate(BaseModel):
    verification_level: str = Field(default="basic", pattern="^(basic|verified)$")


class CustomerResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    verification_level: str
    status: str


class VerificationUpdate(BaseModel):
    level: str = Field(pattern="^verified$")


class BlockUpdate(BaseModel):
    blocked: bool


class WalletCreate(BaseModel):
    owner_type: str = Field(pattern="^(customer|agent)$")
    owner_id: UUID


class WalletResponse(BaseModel):
    id: UUID
    owner_type: str
    owner_id: UUID
    total: Decimal
    held: Decimal
    available: Decimal


class TopUpCreate(BaseModel):
    amount: Decimal

    @field_validator("amount")
    @classmethod
    def check_amount(cls, value: Decimal) -> Decimal:
        return require_positive_money(value, "amount")


class TopUpResponse(BaseModel):
    entry_id: UUID
    wallet_id: UUID
    amount: Decimal
    total: Decimal
    held: Decimal
    available: Decimal


class LedgerEntryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    entry_type: str
    amount: Decimal
    payment_id: UUID | None


def _customer_or_404(session: Session, customer_id: UUID) -> CustomerRecord:
    customer = session.get(CustomerRecord, customer_id)
    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return customer


def _wallet_response(session: Session, wallet: WalletRecord) -> WalletResponse:
    balance = WalletService(session).balance(wallet.id)
    return WalletResponse(
        id=wallet.id,
        owner_type=wallet.owner_type,
        owner_id=wallet.owner_id,
        total=balance.total,
        held=balance.held,
        available=balance.available,
    )


@customers_router.post("", response_model=CustomerResponse, status_code=status.HTTP_201_CREATED)
def register_customer(
    request: CustomerCreate, session: Session = Depends(get_db_session)
) -> CustomerRecord:
    customer = CustomerRecord(verification_level=request.verification_level, status="active")
    session.add(customer)
    session.commit()
    return customer


@customers_router.get("/{customer_id}", response_model=CustomerResponse)
def read_customer(customer_id: UUID, session: Session = Depends(get_db_session)) -> CustomerRecord:
    return _customer_or_404(session, customer_id)


@customers_router.post("/{customer_id}/verification", response_model=CustomerResponse)
def upgrade_customer(
    customer_id: UUID,
    _request: VerificationUpdate,
    session: Session = Depends(get_db_session),
) -> CustomerRecord:
    customer = _customer_or_404(session, customer_id)
    customer.verification_level = "verified"
    record_audit(session, actor="support", reason="Verification upgraded to verified")
    session.commit()
    return customer


@accounts_admin_router.post("/{customer_id}/block", response_model=CustomerResponse)
def change_block_status(
    customer_id: UUID,
    request: BlockUpdate,
    _actor: str = Depends(require_admin_token),
    session: Session = Depends(get_db_session),
) -> CustomerRecord:
    customer = _customer_or_404(session, customer_id)
    customer.status = "blocked" if request.blocked else "active"
    if not request.blocked:
        customer.blocked_until = None
    record_audit(
        session,
        actor="admin",
        reason="Account blocked" if request.blocked else "Account unblocked",
    )
    session.commit()
    return customer


@wallets_router.post("", response_model=WalletResponse, status_code=status.HTTP_201_CREATED)
def open_wallet(
    request: WalletCreate, session: Session = Depends(get_db_session)
) -> WalletResponse:
    owner_type = "customer" if request.owner_type == "customer" else "agent"
    owner = (
        session.get(CustomerRecord, request.owner_id)
        if owner_type == "customer"
        else session.get(AgentRecord, request.owner_id)
    )
    if owner is None:
        raise HTTPException(status_code=404, detail="Wallet owner not found")
    existing = session.scalar(
        select(WalletRecord).where(
            WalletRecord.owner_type == owner_type,
            WalletRecord.owner_id == request.owner_id,
        )
    )
    if existing is not None:
        return _wallet_response(session, existing)
    wallet = WalletService(session).open_wallet(owner_type=owner_type, owner_id=request.owner_id)
    session.commit()
    return _wallet_response(session, wallet)


@wallets_router.get("/{wallet_id}", response_model=WalletResponse)
def read_wallet(wallet_id: UUID, session: Session = Depends(get_db_session)) -> WalletResponse:
    try:
        wallet = WalletService(session).get_wallet(wallet_id)
    except WalletNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return _wallet_response(session, wallet)


@wallets_router.post(
    "/{wallet_id}/top-ups", response_model=TopUpResponse, status_code=status.HTTP_201_CREATED
)
def top_up_wallet(
    wallet_id: UUID,
    request: TopUpCreate,
    session: Session = Depends(get_db_session),
) -> TopUpResponse:
    service = WalletService(session)
    try:
        entry = service.top_up(wallet_id, request.amount)
    except WalletNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    session.commit()
    balance = service.balance(wallet_id)
    return TopUpResponse(
        entry_id=entry.id,
        wallet_id=wallet_id,
        amount=entry.amount,
        total=balance.total,
        held=balance.held,
        available=balance.available,
    )


@wallets_router.get("/{wallet_id}/ledger", response_model=list[LedgerEntryResponse])
def read_ledger(
    wallet_id: UUID, session: Session = Depends(get_db_session)
) -> list[LedgerEntryRecord]:
    try:
        WalletService(session).get_wallet(wallet_id)
    except WalletNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return list(
        session.scalars(
            select(LedgerEntryRecord)
            .where(LedgerEntryRecord.wallet_id == wallet_id)
            .order_by(LedgerEntryRecord.created_at, LedgerEntryRecord.id)
        )
    )
