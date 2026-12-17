from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from paylink.database import Base


class CustomerRecord(Base):
    __tablename__ = "customers"
    __table_args__ = (
        CheckConstraint(
            "verification_level IN ('basic', 'verified')",
            name="ck_customers_verification_level",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    verification_level: Mapped[str] = mapped_column(String(32), nullable=False, default="basic")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    # PBKDF2 digest of the customer password (see paylink.auth). Nullable so a
    # customer created before customer login existed, or created from the
    # console without a password, simply cannot sign in yet.
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    blocked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class AgentRecord(Base):
    __tablename__ = "agents"

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class WalletRecord(Base):
    __tablename__ = "wallets"
    __table_args__ = (
        CheckConstraint("owner_type IN ('customer', 'agent')", name="ck_wallets_owner_type"),
        CheckConstraint("currency = 'EGP'", name="ck_wallets_currency"),
        UniqueConstraint("owner_type", "owner_id", name="uq_wallets_owner"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(Uuid(), nullable=False)
    owner_type: Mapped[str] = mapped_column(String(16), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="EGP")


class FundingSourceRecord(Base):
    """Where the money comes from: a mock card or a mock bank account.

    The account belongs to the same owner as the wallet it can fund. The
    balance the provider still has for it is never stored: it is
    ``opening_balance`` minus the funding debits in the ledger, the same way a
    wallet balance is the sum of its entries.
    """

    __tablename__ = "funding_sources"
    __table_args__ = (
        CheckConstraint(
            "owner_type IN ('customer', 'agent')", name="ck_funding_sources_owner_type"
        ),
        CheckConstraint("kind IN ('card', 'bank_account')", name="ck_funding_sources_kind"),
        CheckConstraint("status IN ('active', 'removed')", name="ck_funding_sources_status"),
        CheckConstraint("opening_balance >= 0", name="ck_funding_sources_opening_balance"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(Uuid(), nullable=False)
    owner_type: Mapped[str] = mapped_column(String(16), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    # Masked display value, e.g. "**** **** **** 4242". It is what the mock
    # provider reads to recognise its sandbox cards.
    reference: Mapped[str] = mapped_column(String(64), nullable=False)
    label: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    # What the provider said the source could fund when it was added.
    opening_balance: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class LedgerEntryRecord(Base):
    """One side of a money movement.

    Every row belongs to exactly one account: a wallet (``wallet_id``) or a
    funding source (``funding_source_id``). A successful top-up writes two
    rows of the same amount, one on each side.
    """

    __tablename__ = "ledger_entries"
    __table_args__ = (
        CheckConstraint(
            "(wallet_id IS NULL) <> (funding_source_id IS NULL)",
            name="ck_ledger_entries_one_account",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    wallet_id: Mapped[UUID | None] = mapped_column(
        Uuid(), ForeignKey("wallets.id", ondelete="RESTRICT"), nullable=True
    )
    funding_source_id: Mapped[UUID | None] = mapped_column(
        Uuid(), ForeignKey("funding_sources.id", ondelete="RESTRICT"), nullable=True
    )
    payment_id: Mapped[UUID | None] = mapped_column(
        Uuid(), ForeignKey("payments.id", ondelete="RESTRICT"), nullable=True
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    entry_type: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class FundingTransactionRecord(Base):
    """One attempt to move money from a funding source into a wallet.

    Succeeded rows point at the two ledger rows they wrote, so the two sides
    can always be reconciled. A declined or failed attempt writes no ledger
    row at all.
    """

    __tablename__ = "funding_transactions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('succeeded', 'declined', 'failed')",
            name="ck_funding_transactions_status",
        ),
        CheckConstraint("amount > 0", name="ck_funding_transactions_amount_positive"),
        UniqueConstraint("idempotency_key", name="uq_funding_transactions_idempotency_key"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    funding_source_id: Mapped[UUID] = mapped_column(
        Uuid(), ForeignKey("funding_sources.id", ondelete="RESTRICT"), nullable=False
    )
    wallet_id: Mapped[UUID] = mapped_column(
        Uuid(), ForeignKey("wallets.id", ondelete="RESTRICT"), nullable=False
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    # The provider's own reference for an approved charge.
    provider_reference: Mapped[str | None] = mapped_column(String(120), nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # The two ledger rows of a successful top-up: the debit on the source and
    # the credit on the wallet.
    source_entry_id: Mapped[UUID | None] = mapped_column(
        Uuid(), ForeignKey("ledger_entries.id", ondelete="RESTRICT"), nullable=True
    )
    wallet_entry_id: Mapped[UUID | None] = mapped_column(
        Uuid(), ForeignKey("ledger_entries.id", ondelete="RESTRICT"), nullable=True
    )
    # "<wallet id>:<Idempotency-Key>", so two customers can never collide.
    idempotency_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    request_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class RefundRequestRecord(Base):
    __tablename__ = "refund_requests"

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True, default=uuid4)
    payment_id: Mapped[UUID] = mapped_column(
        Uuid(), ForeignKey("payments.id", ondelete="RESTRICT"), nullable=False
    )
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reviewed_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
