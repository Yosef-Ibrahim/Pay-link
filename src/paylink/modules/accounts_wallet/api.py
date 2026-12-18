"""Accounts and wallet HTTP routes (P1)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from paylink.api_docs import error_responses
from paylink.audit import record_audit
from paylink.auth import Principal, get_current_user, require_admin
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

customers_router = APIRouter(prefix="/customers", tags=["Wallet & Fees"])
wallets_router = APIRouter(prefix="/wallets", tags=["Wallet & Fees"])
accounts_admin_router = APIRouter(prefix="/admin/customers", tags=["Admin"])
agents_admin_router = APIRouter(prefix="/admin/agents", tags=["Admin"])


class CustomerCreate(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{"verification_level": "basic"}]})
    verification_level: str = Field(
        default="basic",
        pattern="^(basic|verified)$",
        description="Customer verification level used for daily payment limits.",
        examples=["basic"],
    )


class CustomerResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "examples": [
                {
                    "id": "0b6f1a52-6f2a-4d3b-8f7e-1a2b3c4d5e6f",
                    "verification_level": "basic",
                    "status": "active",
                }
            ]
        },
    )
    id: UUID = Field(description="Customer identifier.")
    verification_level: str = Field(description="basic or verified.", examples=["basic"])
    status: str = Field(description="active or blocked.", examples=["active"])


class VerificationUpdate(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{"level": "verified"}]})
    level: str = Field(
        pattern="^verified$",
        description="Only verified is accepted; upgrades the customer level.",
        examples=["verified"],
    )


class BlockUpdate(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{"blocked": True}]})
    blocked: bool = Field(description="True blocks the customer; false unblocks.")


class WalletCreate(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "owner_type": "customer",
                    "owner_id": "0b6f1a52-6f2a-4d3b-8f7e-1a2b3c4d5e6f",
                }
            ]
        }
    )
    owner_type: str = Field(
        pattern="^(customer|agent)$",
        description="Owner kind. A normal user may only open a customer wallet for themself.",
        examples=["customer"],
    )
    owner_id: UUID = Field(
        description="Owner identifier. Must match the token user for non-admin callers."
    )


class WalletResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "id": "7c1d2e3f-4a5b-6c7d-8e9f-0a1b2c3d4e5f",
                    "owner_type": "customer",
                    "owner_id": "0b6f1a52-6f2a-4d3b-8f7e-1a2b3c4d5e6f",
                    "total": "500.00",
                    "held": "0.00",
                    "available": "500.00",
                }
            ]
        }
    )
    id: UUID = Field(description="Wallet identifier.")
    owner_type: str = Field(description="customer or agent.", examples=["customer"])
    owner_id: UUID = Field(description="Owner identifier.")
    total: Decimal = Field(description="Ledger total balance in EGP.", examples=["500.00"])
    held: Decimal = Field(description="Amount reserved by holds in EGP.", examples=["0.00"])
    available: Decimal = Field(description="Total minus held in EGP.", examples=["500.00"])


class TopUpCreate(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{"amount": "500.00"}]})
    amount: Decimal = Field(
        description="Positive top-up amount with at most 2 decimal places.",
        examples=["500.00"],
    )

    @field_validator("amount")
    @classmethod
    def check_amount(cls, value: Decimal) -> Decimal:
        return require_positive_money(value, "amount")


class TopUpResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "entry_id": "9a8b7c6d-5e4f-4a3b-8c2d-1e0f2a3b4c5d",
                    "wallet_id": "7c1d2e3f-4a5b-6c7d-8e9f-0a1b2c3d4e5f",
                    "amount": "500.00",
                    "total": "500.00",
                    "held": "0.00",
                    "available": "500.00",
                }
            ]
        }
    )
    entry_id: UUID = Field(description="New ledger entry identifier.")
    wallet_id: UUID = Field(description="Wallet identifier.")
    amount: Decimal = Field(description="Top-up amount in EGP.", examples=["500.00"])
    total: Decimal = Field(description="New total balance.", examples=["500.00"])
    held: Decimal = Field(description="Held amount.", examples=["0.00"])
    available: Decimal = Field(description="Available amount.", examples=["500.00"])


class AgentResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "examples": [
                {
                    "id": "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d",
                    "status": "active",
                }
            ]
        },
    )
    id: UUID = Field(description="Agent identifier.")
    status: str = Field(description="Agent status.", examples=["active"])


class LedgerEntryResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "examples": [
                {
                    "id": "9a8b7c6d-5e4f-4a3b-8c2d-1e0f2a3b4c5d",
                    "entry_type": "top_up",
                    "amount": "500.00",
                    "payment_id": None,
                    "created_at": "2026-12-18T10:00:00Z",
                    "description": "Wallet top-up",
                }
            ]
        },
    )
    id: UUID = Field(description="Ledger entry identifier.")
    entry_type: str = Field(
        description="Entry type: top_up, hold, release, capture, refund or commission.",
        examples=["top_up"],
    )
    amount: Decimal = Field(description="Entry amount in EGP.", examples=["500.00"])
    payment_id: UUID | None = Field(default=None, description="Related payment id when applicable.")
    created_at: datetime = Field(description="UTC creation time.")
    description: str = Field(
        description="Human-readable ledger description.", examples=["Wallet top-up"]
    )


LEDGER_DESCRIPTIONS = {
    "top_up": "Wallet top-up",
    "refund": "Payment refund",
    "commission": "Agent commission",
    "hold": "Funds held",
    "release": "Hold released",
    "capture": "Funds captured",
}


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


def _ensure_self_or_admin(principal: Principal, owner_id: UUID, message: str) -> None:
    if not principal.is_admin and principal.id != owner_id:
        raise HTTPException(status_code=403, detail=message)


def _verify_wallet_owner(principal: Principal, wallet: WalletRecord) -> None:
    if principal.is_admin:
        return
    if wallet.owner_type != "customer" or wallet.owner_id != principal.id:
        raise HTTPException(status_code=403, detail="Cannot access another customer's wallet")


@customers_router.post(
    "",
    response_model=CustomerResponse,
    status_code=status.HTTP_201_CREATED,
    summary="[Admin only] Create a bare customer record",
    description=(
        "Admin-only endpoint. Creates a customer row without login credentials. "
        "Normal users register with POST /auth/register, which also creates the wallet."
    ),
    operation_id="admin_create_customer",
    responses=error_responses(401, 403, 422),
)
def register_customer(
    request: CustomerCreate,
    _principal: Principal = Depends(require_admin),
    session: Session = Depends(get_db_session),
) -> CustomerRecord:
    customer = CustomerRecord(verification_level=request.verification_level, status="active")
    session.add(customer)
    session.commit()
    return customer


@customers_router.get(
    "/{customer_id}",
    response_model=CustomerResponse,
    summary="Read a customer",
    description=(
        "Returns one customer record. A normal user can read only their own record; "
        "admin can read any customer. Returns 403 for another user's record."
    ),
    operation_id="read_customer",
    responses=error_responses(401, 403, 404),
)
def read_customer(
    customer_id: UUID,
    principal: Principal = Depends(get_current_user),
    session: Session = Depends(get_db_session),
) -> CustomerRecord:
    _ensure_self_or_admin(principal, customer_id, "Cannot access another customer")
    return _customer_or_404(session, customer_id)


@customers_router.post(
    "/{customer_id}/verification",
    response_model=CustomerResponse,
    summary="[Admin only] Upgrade a customer to verified",
    description=(
        "Admin-only endpoint. Sets the verification level to verified so the customer "
        "can use the higher daily payment limit. Writes an audit record."
    ),
    operation_id="admin_upgrade_customer",
    responses=error_responses(401, 403, 404, 422),
)
def upgrade_customer(
    customer_id: UUID,
    _request: VerificationUpdate,
    _principal: Principal = Depends(require_admin),
    session: Session = Depends(get_db_session),
) -> CustomerRecord:
    customer = _customer_or_404(session, customer_id)
    customer.verification_level = "verified"
    record_audit(session, actor="support", reason="Verification upgraded to verified")
    session.commit()
    return customer


@accounts_admin_router.post(
    "/{customer_id}/block",
    response_model=CustomerResponse,
    summary="[Admin only] Block or unblock a customer",
    description=(
        "Admin-only endpoint. Blocks or reactivates a customer account and writes an audit record."
    ),
    operation_id="admin_block_customer",
    responses=error_responses(401, 403, 404, 422),
)
def change_block_status(
    customer_id: UUID,
    request: BlockUpdate,
    principal: Principal = Depends(require_admin),
    session: Session = Depends(get_db_session),
) -> CustomerRecord:
    customer = _customer_or_404(session, customer_id)
    customer.status = "blocked" if request.blocked else "active"
    if not request.blocked:
        customer.blocked_until = None
    record_audit(
        session,
        actor=principal.role,
        reason="Account blocked" if request.blocked else "Account unblocked",
    )
    session.commit()
    return customer


@agents_admin_router.post(
    "",
    response_model=AgentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="[Admin only] Create an agent account",
    description="Admin-only endpoint. Creates an agent row and writes an audit record.",
    operation_id="admin_create_agent",
    responses=error_responses(401, 403),
)
def create_agent(
    _principal: Principal = Depends(require_admin),
    session: Session = Depends(get_db_session),
) -> AgentRecord:
    agent = AgentRecord(status="active")
    session.add(agent)
    record_audit(session, actor="admin", reason="Agent created")
    session.commit()
    return agent


@agents_admin_router.get(
    "/{agent_id}",
    response_model=AgentResponse,
    summary="[Admin only] Read an agent account",
    description="Admin-only endpoint. Returns one agent or 404.",
    operation_id="admin_read_agent",
    responses=error_responses(401, 403, 404),
)
def read_agent(
    agent_id: UUID,
    _principal: Principal = Depends(require_admin),
    session: Session = Depends(get_db_session),
) -> AgentRecord:
    agent = session.get(AgentRecord, agent_id)
    if agent is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    return agent


@wallets_router.post(
    "",
    response_model=WalletResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Open a wallet (idempotent)",
    description=(
        "Opens a ledger wallet for a customer or agent. If the wallet already exists, "
        "returns it. A normal user can open only their own customer wallet; admin can "
        "open any wallet. Registration already opens the user's wallet."
    ),
    operation_id="open_wallet",
    responses=error_responses(401, 403, 404, 422),
)
def open_wallet(
    request: WalletCreate,
    principal: Principal = Depends(get_current_user),
    session: Session = Depends(get_db_session),
) -> WalletResponse:
    if not principal.is_admin:
        if request.owner_type != "customer" or request.owner_id != principal.id:
            raise HTTPException(status_code=403, detail="Cannot open another customer's wallet")
    owner_type = request.owner_type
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


@wallets_router.get(
    "/{wallet_id}",
    response_model=WalletResponse,
    summary="Read a wallet balance",
    description=(
        "Returns total, held and available balances computed from ledger entries. "
        "A normal user can read only their own wallet; admin can read any wallet."
    ),
    operation_id="read_wallet",
    responses=error_responses(401, 403, 404),
)
def read_wallet(
    wallet_id: UUID,
    principal: Principal = Depends(get_current_user),
    session: Session = Depends(get_db_session),
) -> WalletResponse:
    try:
        wallet = WalletService(session).get_wallet(wallet_id)
    except WalletNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    _verify_wallet_owner(principal, wallet)
    return _wallet_response(session, wallet)


@wallets_router.post(
    "/{wallet_id}/top-ups",
    response_model=TopUpResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Top up a wallet",
    description=(
        "Adds a credit ledger entry. A normal user can top up only their own wallet; "
        "admin can top up any wallet. Writes an audit record and returns the new balance."
    ),
    operation_id="top_up_wallet",
    responses=error_responses(401, 403, 404, 422),
)
def top_up_wallet(
    wallet_id: UUID,
    request: TopUpCreate,
    principal: Principal = Depends(get_current_user),
    session: Session = Depends(get_db_session),
) -> TopUpResponse:
    service = WalletService(session)
    try:
        wallet = service.get_wallet(wallet_id)
    except WalletNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    _verify_wallet_owner(principal, wallet)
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


@wallets_router.get(
    "/{wallet_id}/ledger",
    response_model=list[LedgerEntryResponse],
    summary="Read wallet ledger entries",
    description=(
        "Lists ledger entries in time order with descriptions. A normal user can read "
        "only their own wallet; admin can read any wallet."
    ),
    operation_id="read_wallet_ledger",
    responses=error_responses(401, 403, 404),
)
def read_ledger(
    wallet_id: UUID,
    principal: Principal = Depends(get_current_user),
    session: Session = Depends(get_db_session),
) -> list[LedgerEntryResponse]:
    try:
        wallet = WalletService(session).get_wallet(wallet_id)
    except WalletNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    _verify_wallet_owner(principal, wallet)
    entries = session.scalars(
        select(LedgerEntryRecord)
        .where(LedgerEntryRecord.wallet_id == wallet_id)
        .order_by(LedgerEntryRecord.created_at, LedgerEntryRecord.id)
    )
    return [
        LedgerEntryResponse(
            id=entry.id,
            entry_type=entry.entry_type,
            amount=entry.amount,
            payment_id=entry.payment_id,
            created_at=entry.created_at,
            description=LEDGER_DESCRIPTIONS.get(entry.entry_type, entry.entry_type),
        )
        for entry in entries
    ]
