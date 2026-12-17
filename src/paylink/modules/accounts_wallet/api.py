"""Accounts and wallet HTTP routes (P1).

Customer-facing routes are closed: a caller must present either a customer
access token (and may then reach only their own records) or the administrator
token (which keeps the operations console working as before).
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from paylink.audit import record_audit
from paylink.auth import (
    Principal,
    authorize_customer,
    check_password_rules,
    create_access_token,
    current_principal,
    get_current_customer,
    hash_password,
    require_admin_token,
    verify_password,
)
from paylink.database import get_db_session
from paylink.modules.accounts_wallet.funding import (
    DECLINED,
    FAILED,
    FundingService,
    FundingSourceNotActive,
    FundingSourceNotFound,
    FundingSourceNotOwned,
    TopUpNeedsFundingSource,
)
from paylink.modules.accounts_wallet.models import (
    AgentRecord,
    CustomerRecord,
    FundingSourceRecord,
    FundingTransactionRecord,
    LedgerEntryRecord,
    WalletRecord,
)
from paylink.modules.accounts_wallet.service import (
    WalletNotFound,
    WalletService,
)
from paylink.modules.payment_processing.idempotency import IdempotencyConflict
from paylink.money import require_positive_money

customers_router = APIRouter(prefix="/customers", tags=["customers"])
auth_router = APIRouter(prefix="/auth", tags=["authentication"])
wallets_router = APIRouter(prefix="/wallets", tags=["wallets"])
funding_router = APIRouter(prefix="/funding-sources", tags=["funding"])
accounts_admin_router = APIRouter(prefix="/admin/customers", tags=["customers"])
agents_admin_router = APIRouter(prefix="/admin/agents", tags=["agents"])


class CustomerCreate(BaseModel):
    """Registration. A new customer always starts at the basic level: only an
    administrator can grant the verified level (KYC), so it is not accepted here."""

    model_config = ConfigDict(extra="forbid")

    password: str = Field(min_length=1, max_length=256)


class LoginRequest(BaseModel):
    customer_id: UUID
    password: str = Field(min_length=1, max_length=256)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    customer_id: UUID


class CustomerResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    verification_level: str
    status: str
    # Filled by the register and login routes so a customer can start at once.
    access_token: str | None = None
    token_type: str | None = None
    expires_in: int | None = None
    # "pending" when the customer asked for the verified level itself.
    verification_request: str | None = None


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


class FundingSourceCreate(BaseModel):
    """Add a mock card or bank account for a customer or an agent."""

    model_config = ConfigDict(extra="forbid")

    owner_type: str = Field(pattern="^(customer|agent)$")
    owner_id: UUID
    kind: str = Field(pattern="^(card|bank_account)$")
    # Four sandbox digits, like a test card number. 0002 always declines and
    # 0003 always fails; any other value charges normally.
    last4: str | None = Field(default=None, pattern="^[0-9]{4}$")
    label: str | None = Field(default=None, max_length=120)


class FundingSourceResponse(BaseModel):
    id: UUID
    owner_type: str
    owner_id: UUID
    kind: str
    label: str | None
    reference: str
    status: str
    opening_balance: Decimal
    available: Decimal
    funded_total: Decimal
    created_at: datetime


class FundingEntryResponse(BaseModel):
    id: UUID
    entry_type: str
    amount: Decimal
    created_at: datetime
    description: str


class TopUpCreate(BaseModel):
    amount: Decimal
    # The money has to come from somewhere: a funding source of the wallet owner.
    funding_source_id: UUID | None = None

    @field_validator("amount")
    @classmethod
    def check_amount(cls, value: Decimal) -> Decimal:
        return require_positive_money(value, "amount")


class TopUpResponse(BaseModel):
    status: str
    transaction_id: UUID
    entry_id: UUID
    source_entry_id: UUID | None = None
    wallet_id: UUID
    funding_source_id: UUID
    provider_reference: str | None = None
    amount: Decimal
    total: Decimal
    held: Decimal
    available: Decimal
    replayed: bool = False


class AgentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    status: str


class LedgerEntryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    entry_type: str
    amount: Decimal
    payment_id: UUID | None
    created_at: datetime
    description: str
    # Set on a top-up: the card or bank account the money came from.
    funding_source_id: UUID | None = None
    funding_source_reference: str | None = None


LEDGER_DESCRIPTIONS = {
    "top_up": "Wallet top-up",
    "refund": "Payment refund",
    "commission": "Agent commission",
    "hold": "Funds held",
    "release": "Hold released",
    "capture": "Funds captured",
    "funding_debit": "Charged to the funding source",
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


def _authorize_wallet(principal: Principal, wallet: WalletRecord) -> None:
    """A customer reaches its own wallets; the administrator reaches every wallet."""
    if principal.is_admin:
        return
    if wallet.owner_type == "customer" and wallet.owner_id == principal.customer_id:
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="A customer may only reach their own wallets",
    )


def _issued_customer(customer: CustomerRecord) -> CustomerResponse:
    token, expires_in = create_access_token(customer.id)
    return CustomerResponse(
        id=customer.id,
        verification_level=customer.verification_level,
        status=customer.status,
        access_token=token,
        token_type="bearer",
        expires_in=expires_in,
    )


# --------------------------------------------------------------------------- #
# registration and login
# --------------------------------------------------------------------------- #


@customers_router.post("", response_model=CustomerResponse, status_code=status.HTTP_201_CREATED)
def register_customer(
    request: CustomerCreate, session: Session = Depends(get_db_session)
) -> CustomerResponse:
    """Register a customer and hand back its first short-lived access token."""
    check_password_rules(request.password)
    customer = CustomerRecord(
        verification_level="basic",
        status="active",
        password_hash=hash_password(request.password),
    )
    session.add(customer)
    session.commit()
    return _issued_customer(customer)


@auth_router.post("/login", response_model=TokenResponse)
def login(request: LoginRequest, session: Session = Depends(get_db_session)) -> TokenResponse:
    """Exchange the customer id (the account number) and password for a token."""
    customer = session.get(CustomerRecord, request.customer_id)
    if customer is None or not verify_password(request.password, customer.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Customer id or password is incorrect",
            headers={"WWW-Authenticate": "Bearer"},
        )
    token, expires_in = create_access_token(customer.id)
    return TokenResponse(
        access_token=token,
        expires_in=expires_in,
        customer_id=customer.id,
    )


@auth_router.get("/me", response_model=CustomerResponse)
def read_signed_in_customer(
    customer: CustomerRecord = Depends(get_current_customer),
) -> CustomerResponse:
    """The record behind the bearer token: the customer can only see its own."""
    return CustomerResponse(
        id=customer.id,
        verification_level=customer.verification_level,
        status=customer.status,
    )


# --------------------------------------------------------------------------- #
# customers
# --------------------------------------------------------------------------- #


@customers_router.get("/{customer_id}", response_model=CustomerResponse)
def read_customer(
    customer_id: UUID,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_db_session),
) -> CustomerRecord:
    authorize_customer(principal, customer_id)
    return _customer_or_404(session, customer_id)


@customers_router.post("/{customer_id}/verification", response_model=CustomerResponse)
def upgrade_customer(
    customer_id: UUID,
    _request: VerificationUpdate,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_db_session),
) -> CustomerResponse:
    """The administrator grants the verified level; a customer may only ask for it."""
    authorize_customer(principal, customer_id)
    customer = _customer_or_404(session, customer_id)
    if principal.is_admin:
        customer.verification_level = "verified"
        record_audit(session, actor="admin", reason="Verification upgraded to verified")
        session.commit()
        return CustomerResponse(
            id=customer.id,
            verification_level=customer.verification_level,
            status=customer.status,
            verification_request="approved",
        )
    record_audit(
        session,
        actor=f"customer:{customer.id}",
        reason="Verification requested by the customer",
    )
    session.commit()
    return CustomerResponse(
        id=customer.id,
        verification_level=customer.verification_level,
        status=customer.status,
        verification_request="pending",
    )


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


@agents_admin_router.post("", response_model=AgentResponse, status_code=status.HTTP_201_CREATED)
def create_agent(
    _actor: str = Depends(require_admin_token),
    session: Session = Depends(get_db_session),
) -> AgentRecord:
    agent = AgentRecord(status="active")
    session.add(agent)
    record_audit(session, actor="admin", reason="Agent created")
    session.commit()
    return agent


@agents_admin_router.get("/{agent_id}", response_model=AgentResponse)
def read_agent(
    agent_id: UUID,
    _actor: str = Depends(require_admin_token),
    session: Session = Depends(get_db_session),
) -> AgentRecord:
    agent = session.get(AgentRecord, agent_id)
    if agent is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    return agent


# --------------------------------------------------------------------------- #
# wallets
# --------------------------------------------------------------------------- #


@wallets_router.post("", response_model=WalletResponse, status_code=status.HTTP_201_CREATED)
def open_wallet(
    request: WalletCreate,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_db_session),
) -> WalletResponse:
    owner_type = request.owner_type
    if owner_type == "customer":
        authorize_customer(principal, request.owner_id)
    elif not principal.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only an administrator can open an agent wallet",
        )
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
def read_wallet(
    wallet_id: UUID,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_db_session),
) -> WalletResponse:
    try:
        wallet = WalletService(session).get_wallet(wallet_id)
    except WalletNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    _authorize_wallet(principal, wallet)
    return _wallet_response(session, wallet)


@wallets_router.post(
    "/{wallet_id}/top-ups", response_model=TopUpResponse, status_code=status.HTTP_201_CREATED
)
def top_up_wallet(
    wallet_id: UUID,
    request: TopUpCreate,
    idempotency_key: str | None = Header(
        default=None, alias="Idempotency-Key", min_length=1, max_length=200
    ),
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_db_session),
) -> TopUpResponse:
    """Credit a wallet from a funding source. A customer may only top up its own wallet.

    The money comes from a card or a bank account the owner added: the provider
    approves or refuses the charge, a refusal writes nothing to the wallet, and
    an approval writes both ledger sides. A retry with the same
    ``Idempotency-Key`` returns the first transaction instead of charging twice.
    """
    service = WalletService(session)
    try:
        wallet = service.get_wallet(wallet_id)
    except WalletNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    _authorize_wallet(principal, wallet)
    actor = "admin" if principal.is_admin else "customer"
    try:
        outcome = FundingService(session).top_up(
            wallet_id,
            request.amount,
            funding_source_id=request.funding_source_id,
            idempotency_key=idempotency_key,
            actor=actor,
        )
    except TopUpNeedsFundingSource as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except FundingSourceNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except FundingSourceNotOwned as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    except FundingSourceNotActive as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except IdempotencyConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    if outcome.status == DECLINED:
        raise HTTPException(status_code=402, detail=f"Top-up declined: {outcome.reason}")
    if outcome.status == FAILED:
        raise HTTPException(
            status_code=502, detail=f"The funding provider failed: {outcome.reason}"
        )
    balance = outcome.balance
    return TopUpResponse(
        status=outcome.status,
        transaction_id=outcome.transaction_id,
        entry_id=outcome.entry_id,
        source_entry_id=outcome.source_entry_id,
        wallet_id=wallet_id,
        funding_source_id=outcome.funding_source_id,
        provider_reference=outcome.provider_reference,
        amount=outcome.amount,
        total=balance.total,
        held=balance.held,
        available=balance.available,
        replayed=outcome.replayed,
    )


@wallets_router.get("/{wallet_id}/funding-sources", response_model=list[FundingSourceResponse])
def read_wallet_funding_sources(
    wallet_id: UUID,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_db_session),
) -> list[FundingSourceResponse]:
    """The cards and bank accounts that can fund this wallet."""
    try:
        wallet = WalletService(session).get_wallet(wallet_id)
    except WalletNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    _authorize_wallet(principal, wallet)
    service = FundingService(session)
    return [
        _funding_response(service, source)
        for source in service.list_sources(wallet.owner_type, wallet.owner_id)
    ]


@wallets_router.get("/{wallet_id}/ledger", response_model=list[LedgerEntryResponse])
def read_ledger(
    wallet_id: UUID,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_db_session),
) -> list[LedgerEntryResponse]:
    try:
        wallet = WalletService(session).get_wallet(wallet_id)
    except WalletNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    _authorize_wallet(principal, wallet)
    # The wallet side of a top-up carries the source it came from, so the
    # ledger answers "where did this money come from" on its own.
    rows = session.execute(
        select(
            LedgerEntryRecord,
            FundingTransactionRecord.funding_source_id,
            FundingSourceRecord.reference,
        )
        .outerjoin(
            FundingTransactionRecord,
            FundingTransactionRecord.wallet_entry_id == LedgerEntryRecord.id,
        )
        .outerjoin(
            FundingSourceRecord,
            FundingSourceRecord.id == FundingTransactionRecord.funding_source_id,
        )
        .where(LedgerEntryRecord.wallet_id == wallet_id)
        .order_by(LedgerEntryRecord.created_at, LedgerEntryRecord.id)
    ).all()
    return [
        LedgerEntryResponse(
            id=entry.id,
            entry_type=entry.entry_type,
            amount=entry.amount,
            payment_id=entry.payment_id,
            created_at=entry.created_at,
            description=LEDGER_DESCRIPTIONS.get(entry.entry_type, entry.entry_type),
            funding_source_id=source_id,
            funding_source_reference=source_reference,
        )
        for entry, source_id, source_reference in rows
    ]


# --------------------------------------------------------------------------- #
# funding sources: where the money comes from
# --------------------------------------------------------------------------- #


def _funding_response(
    service: FundingService, source: FundingSourceRecord
) -> FundingSourceResponse:
    return FundingSourceResponse(
        id=source.id,
        owner_type=source.owner_type,
        owner_id=source.owner_id,
        kind=source.kind,
        label=source.label,
        reference=source.reference,
        status=source.status,
        opening_balance=source.opening_balance,
        available=service.available(source),
        funded_total=service.funded_total(source),
        created_at=source.created_at,
    )


def _authorize_source(principal: Principal, source: FundingSourceRecord) -> None:
    """A customer reaches its own funding sources; the administrator reaches every one."""
    if principal.is_admin:
        return
    if source.owner_type == "customer" and source.owner_id == principal.customer_id:
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="A customer may only reach their own funding sources",
    )


@funding_router.post("", response_model=FundingSourceResponse, status_code=status.HTTP_201_CREATED)
def add_funding_source(
    request: FundingSourceCreate,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_db_session),
) -> FundingSourceResponse:
    """Add a mock card or bank account that can fund the owner's wallet."""
    if request.owner_type == "customer":
        authorize_customer(principal, request.owner_id)
        owner = session.get(CustomerRecord, request.owner_id)
    elif principal.is_admin:
        owner = session.get(AgentRecord, request.owner_id)
    else:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only an administrator can add an agent funding source",
        )
    if owner is None:
        raise HTTPException(status_code=404, detail="Funding source owner not found")
    service = FundingService(session)
    try:
        source = service.add_source(
            owner_type=request.owner_type,
            owner_id=request.owner_id,
            kind=request.kind,
            last4=request.last4,
            label=request.label,
            actor="admin" if principal.is_admin else "customer",
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    session.commit()
    return _funding_response(service, source)


@funding_router.get("/{source_id}", response_model=FundingSourceResponse)
def read_funding_source(
    source_id: UUID,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_db_session),
) -> FundingSourceResponse:
    service = FundingService(session)
    try:
        source = service.get_source(source_id)
    except FundingSourceNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    _authorize_source(principal, source)
    return _funding_response(service, source)


@funding_router.delete("/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_funding_source(
    source_id: UUID,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_db_session),
) -> None:
    """Stop using a source. Its past debits stay in the ledger."""
    service = FundingService(session)
    try:
        source = service.get_source(source_id)
    except FundingSourceNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    _authorize_source(principal, source)
    service.remove_source(source_id, actor="admin" if principal.is_admin else "customer")
    session.commit()


@funding_router.get("/{source_id}/ledger", response_model=list[FundingEntryResponse])
def read_funding_source_ledger(
    source_id: UUID,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_db_session),
) -> list[FundingEntryResponse]:
    """Every debit this source has paid, newest last."""
    service = FundingService(session)
    try:
        source = service.get_source(source_id)
    except FundingSourceNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    _authorize_source(principal, source)
    return [
        FundingEntryResponse(
            id=entry.id,
            entry_type=entry.entry_type,
            amount=entry.amount,
            created_at=entry.created_at,
            description=LEDGER_DESCRIPTIONS.get(entry.entry_type, entry.entry_type),
        )
        for entry in service.ledger(source_id)
    ]
