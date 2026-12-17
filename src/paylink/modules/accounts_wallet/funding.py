"""Funding: where the money in a wallet comes from.

Before this module a top-up credited the wallet out of nowhere. Now every
top-up names a funding source (a mock card or a mock bank account), the
provider decides, and only an approval moves money. A successful top-up writes
both sides of the movement into the ledger:

* a debit on the funding source (``entry_type = 'funding_debit'``), and
* a credit on the wallet (``entry_type = 'top_up'``),

and one ``funding_transactions`` row that points at both, so the two sides can
always be reconciled. A decline or a provider failure writes no ledger row at
all: the wallet is untouched and the reason is kept.

A retried top-up with the same ``Idempotency-Key`` replays the first
transaction instead of pulling the money twice, exactly like a payment.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from paylink.audit import record_audit
from paylink.config import Config, get_config
from paylink.modules.accounts_wallet.models import (
    FundingSourceRecord,
    FundingTransactionRecord,
    LedgerEntryRecord,
)
from paylink.modules.accounts_wallet.provider import (
    APPROVED,
    KINDS,
    MockFundingProvider,
    ProviderDecision,
)
from paylink.modules.accounts_wallet.service import WalletBalance, WalletService
from paylink.modules.payment_processing.idempotency import IdempotencyConflict, request_hash
from paylink.money import money, require_positive_money

FUNDING_DEBIT = "funding_debit"
SUCCEEDED = "succeeded"
DECLINED = "declined"
FAILED = "failed"

Clock = Callable[[], datetime]


def utc_now() -> datetime:
    return datetime.now(UTC)


class FundingError(Exception):
    """Base error for a funding request that cannot run."""


class FundingSourceNotFound(FundingError):
    pass


class FundingSourceNotActive(FundingError):
    pass


class FundingSourceNotOwned(FundingError):
    pass


class TopUpNeedsFundingSource(FundingError):
    """A top-up without a funding source is refused: money never comes from nowhere."""


@dataclass(frozen=True)
class FundingOutcome:
    """The answer to one top-up, successful or not."""

    status: str
    transaction_id: UUID
    wallet_id: UUID
    funding_source_id: UUID
    amount: Decimal
    entry_id: UUID | None
    source_entry_id: UUID | None
    provider_reference: str | None
    reason: str | None
    balance: WalletBalance
    replayed: bool = False

    @property
    def succeeded(self) -> bool:
        return self.status == SUCCEEDED


@dataclass(frozen=True)
class FundingReconciliation:
    """Both sides of the ledger, added up and compared."""

    sources: int
    succeeded: int
    declined: int
    failed: int
    debits: Decimal
    credits: Decimal
    difference: Decimal
    unmatched: int
    unfunded_credits: int

    @property
    def ok(self) -> bool:
        return self.difference == Decimal("0.00") and self.unmatched == 0


class FundingService:
    def __init__(
        self,
        session: Session,
        *,
        config: Config | None = None,
        provider: MockFundingProvider | None = None,
        clock: Clock = utc_now,
    ) -> None:
        self._session = session
        self._config = config or get_config()
        self._provider = provider or MockFundingProvider(self._config)
        self._wallets = WalletService(session)
        self._clock = clock

    # ------------------------------------------------------------------ #
    # funding sources
    # ------------------------------------------------------------------ #

    def add_source(
        self,
        *,
        owner_type: str,
        owner_id: UUID,
        kind: str,
        last4: str | None = None,
        label: str | None = None,
        actor: str = "customer",
    ) -> FundingSourceRecord:
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {', '.join(KINDS)}")
        digits = (last4 or self._provider.default_last4(kind)).strip()
        if len(digits) != 4 or not digits.isdigit():
            raise ValueError("last4 must be four digits")
        source = FundingSourceRecord(
            owner_type=owner_type,
            owner_id=owner_id,
            kind=kind,
            reference=self._provider.reference_for(kind, digits),
            label=label,
            status="active",
            opening_balance=self._provider.opening_balance(kind),
            created_at=self._clock(),
        )
        self._session.add(source)
        self._session.flush()
        record_audit(
            self._session,
            actor=actor,
            reason=f"Funding source added: {kind} {source.reference}",
        )
        return source

    def get_source(self, source_id: UUID) -> FundingSourceRecord:
        source = self._session.get(FundingSourceRecord, source_id)
        if source is None:
            raise FundingSourceNotFound("Funding source not found")
        return source

    def list_sources(self, owner_type: str, owner_id: UUID) -> list[FundingSourceRecord]:
        return list(
            self._session.scalars(
                select(FundingSourceRecord)
                .where(
                    FundingSourceRecord.owner_type == owner_type,
                    FundingSourceRecord.owner_id == owner_id,
                )
                .order_by(FundingSourceRecord.created_at, FundingSourceRecord.id)
            )
        )

    def remove_source(self, source_id: UUID, *, actor: str = "customer") -> FundingSourceRecord:
        source = self.get_source(source_id)
        source.status = "removed"
        record_audit(
            self._session,
            actor=actor,
            reason=f"Funding source removed: {source.kind} {source.reference}",
        )
        return source

    def funded_total(self, source: FundingSourceRecord) -> Decimal:
        """How much this source has already paid into a wallet."""
        total = self._session.scalar(
            select(func.coalesce(func.sum(LedgerEntryRecord.amount), 0)).where(
                LedgerEntryRecord.funding_source_id == source.id
            )
        )
        return money(Decimal(str(total or 0)))

    def available(self, source: FundingSourceRecord) -> Decimal:
        """What the provider still has for this source: opening balance - debits."""
        return money(Decimal(source.opening_balance) - self.funded_total(source))

    def ledger(self, source_id: UUID) -> list[LedgerEntryRecord]:
        return list(
            self._session.scalars(
                select(LedgerEntryRecord)
                .where(LedgerEntryRecord.funding_source_id == source_id)
                .order_by(LedgerEntryRecord.created_at, LedgerEntryRecord.id)
            )
        )

    # ------------------------------------------------------------------ #
    # moving the money
    # ------------------------------------------------------------------ #

    def top_up(
        self,
        wallet_id: UUID,
        amount: Decimal,
        *,
        funding_source_id: UUID | None = None,
        idempotency_key: str | None = None,
        actor: str = "customer",
    ) -> FundingOutcome:
        amount = require_positive_money(amount, "amount")
        self._check_limits(amount)
        wallet = self._wallets.get_wallet(wallet_id)
        if funding_source_id is None:
            raise TopUpNeedsFundingSource(
                "A top-up must come from a funding source. Add one with POST /funding-sources "
                "and send its id as funding_source_id. Nothing was credited."
            )

        digest = request_hash(
            {
                "wallet_id": str(wallet_id),
                "funding_source_id": str(funding_source_id),
                "amount": format(money(amount), "f"),
            }
        )
        key = None if idempotency_key is None else f"{wallet_id}:{idempotency_key}"
        if key is not None:
            replay = self._find_by_key(key)
            if replay is not None:
                if replay.request_hash != digest:
                    raise IdempotencyConflict(
                        "Idempotency key was already used with different data"
                    )
                return self._replay(replay)

        source = self._lock_source(funding_source_id)
        if source.owner_type != wallet.owner_type or source.owner_id != wallet.owner_id:
            raise FundingSourceNotOwned("The funding source belongs to another account")
        if source.status != "active":
            raise FundingSourceNotActive("The funding source was removed")

        decision = self._provider.authorize(
            kind=source.kind,
            reference=source.reference,
            amount=amount,
            available=self.available(source),
        )
        if decision.status != APPROVED:
            return self._record_failure(source, wallet.id, amount, decision, key, digest, actor)
        return self._record_success(source, wallet.id, amount, decision, key, digest, actor)

    def _record_failure(
        self,
        source: FundingSourceRecord,
        wallet_id: UUID,
        amount: Decimal,
        decision: ProviderDecision,
        key: str | None,
        digest: str,
        actor: str,
    ) -> FundingOutcome:
        """A decline or a provider failure: no ledger row, the wallet keeps its money."""
        transaction = FundingTransactionRecord(
            funding_source_id=source.id,
            wallet_id=wallet_id,
            amount=money(amount),
            status=decision.status,
            failure_reason=decision.reason,
            idempotency_key=key,
            request_hash=digest,
            created_at=self._clock(),
        )
        self._session.add(transaction)
        record_audit(
            self._session,
            actor=actor,
            reason=(
                f"Top-up {decision.status}: {money(amount)} EGP from {source.reference}"
                f" ({decision.reason})"
            )[:500],
            wallet_id=wallet_id,
        )
        try:
            self._session.flush()
        except IntegrityError as error:  # the same key landed at the same moment
            self._session.rollback()
            replay = self._find_by_key(key) if key is not None else None
            if replay is None:
                raise error
            if replay.request_hash != digest:
                raise IdempotencyConflict(
                    "Idempotency key was already used with different data"
                ) from error
            return self._replay(replay)
        self._session.commit()
        return FundingOutcome(
            status=decision.status,
            transaction_id=transaction.id,
            wallet_id=wallet_id,
            funding_source_id=source.id,
            amount=transaction.amount,
            entry_id=None,
            source_entry_id=None,
            provider_reference=None,
            reason=decision.reason,
            balance=self._wallets.balance(wallet_id),
        )

    def _record_success(
        self,
        source: FundingSourceRecord,
        wallet_id: UUID,
        amount: Decimal,
        decision: ProviderDecision,
        key: str | None,
        digest: str,
        actor: str,
    ) -> FundingOutcome:
        """An approval: one debit on the source, one credit on the wallet, one row joining them."""
        credit = self._wallets.top_up(
            wallet_id,
            amount,
            actor=actor,
            reason=f"Wallet top-up from {source.reference}",
        )
        debit = LedgerEntryRecord(
            wallet_id=None,
            funding_source_id=source.id,
            amount=money(amount),
            entry_type=FUNDING_DEBIT,
        )
        self._session.add(debit)
        self._session.flush()
        transaction = FundingTransactionRecord(
            funding_source_id=source.id,
            wallet_id=wallet_id,
            amount=money(amount),
            status=SUCCEEDED,
            provider_reference=decision.reference,
            source_entry_id=debit.id,
            wallet_entry_id=credit.id,
            idempotency_key=key,
            request_hash=digest,
            created_at=self._clock(),
        )
        self._session.add(transaction)
        try:
            self._session.flush()
        except IntegrityError as error:  # the same key landed at the same moment
            self._session.rollback()
            replay = self._find_by_key(key) if key is not None else None
            if replay is None:
                raise error
            if replay.request_hash != digest:
                raise IdempotencyConflict(
                    "Idempotency key was already used with different data"
                ) from error
            return self._replay(replay)
        self._session.commit()
        return FundingOutcome(
            status=SUCCEEDED,
            transaction_id=transaction.id,
            wallet_id=wallet_id,
            funding_source_id=source.id,
            amount=transaction.amount,
            entry_id=credit.id,
            source_entry_id=debit.id,
            provider_reference=decision.reference,
            reason=None,
            balance=self._wallets.balance(wallet_id),
        )

    def _replay(self, transaction: FundingTransactionRecord) -> FundingOutcome:
        """The first transaction with this key: same ids, same status, same reason."""
        return FundingOutcome(
            status=transaction.status,
            transaction_id=transaction.id,
            wallet_id=transaction.wallet_id,
            funding_source_id=transaction.funding_source_id,
            amount=transaction.amount,
            entry_id=transaction.wallet_entry_id,
            source_entry_id=transaction.source_entry_id,
            provider_reference=transaction.provider_reference,
            reason=transaction.failure_reason,
            balance=self._wallets.balance(transaction.wallet_id),
            replayed=True,
        )

    def _find_by_key(self, key: str) -> FundingTransactionRecord | None:
        return self._session.scalar(
            select(FundingTransactionRecord)
            .where(FundingTransactionRecord.idempotency_key == key)
            .execution_options(populate_existing=True)
        )

    def _lock_source(self, source_id: UUID) -> FundingSourceRecord:
        """Lock the source row so two top-ups cannot spend the same money at once."""
        source = self._session.scalar(
            select(FundingSourceRecord).where(FundingSourceRecord.id == source_id).with_for_update()
        )
        if source is None:
            raise FundingSourceNotFound("Funding source not found")
        return source

    def _check_limits(self, amount: Decimal) -> None:
        minimum = self._config.decimal("funding.limits.minimum_top_up")
        maximum = self._config.decimal("funding.limits.maximum_top_up")
        if amount < minimum:
            raise ValueError(f"amount must be at least {money(minimum)} EGP")
        if amount > maximum:
            raise ValueError(f"amount must be at most {money(maximum)} EGP")

    # ------------------------------------------------------------------ #
    # the two sides, reconciled
    # ------------------------------------------------------------------ #

    def reconcile(self, source_id: UUID | None = None) -> FundingReconciliation:
        conditions = (
            [] if source_id is None else [FundingTransactionRecord.funding_source_id == source_id]
        )
        transactions = list(
            self._session.scalars(select(FundingTransactionRecord).where(*conditions))
        )
        debits = Decimal("0.00")
        credits = Decimal("0.00")
        unmatched = 0
        for transaction in transactions:
            if transaction.status != SUCCEEDED:
                continue
            debit = (
                self._session.get(LedgerEntryRecord, transaction.source_entry_id)
                if transaction.source_entry_id
                else None
            )
            credit = (
                self._session.get(LedgerEntryRecord, transaction.wallet_entry_id)
                if transaction.wallet_entry_id
                else None
            )
            if (
                debit is None
                or credit is None
                or debit.entry_type != FUNDING_DEBIT
                or credit.entry_type != "top_up"
                or Decimal(debit.amount) != Decimal(transaction.amount)
                or Decimal(credit.amount) != Decimal(transaction.amount)
            ):
                unmatched += 1
                continue
            debits += Decimal(debit.amount)
            credits += Decimal(credit.amount)

        source_conditions = (
            [] if source_id is None else [LedgerEntryRecord.funding_source_id == source_id]
        )
        all_debits = money(
            Decimal(
                str(
                    self._session.scalar(
                        select(func.coalesce(func.sum(LedgerEntryRecord.amount), 0)).where(
                            LedgerEntryRecord.entry_type == FUNDING_DEBIT,
                            *source_conditions,
                        )
                    )
                    or 0
                )
            )
        )
        linked_credits = select(FundingTransactionRecord.wallet_entry_id).where(
            FundingTransactionRecord.wallet_entry_id.is_not(None)
        )
        unfunded = (
            self._session.scalar(
                select(func.count())
                .select_from(LedgerEntryRecord)
                .where(
                    LedgerEntryRecord.entry_type == "top_up",
                    LedgerEntryRecord.wallet_id.is_not(None),
                    LedgerEntryRecord.id.not_in(linked_credits),
                )
            )
            or 0
        )
        return FundingReconciliation(
            sources=(
                self._session.scalar(
                    select(func.count())
                    .select_from(FundingSourceRecord)
                    .where(*([] if source_id is None else [FundingSourceRecord.id == source_id]))
                )
                or 0
            ),
            succeeded=sum(1 for item in transactions if item.status == SUCCEEDED),
            declined=sum(1 for item in transactions if item.status == DECLINED),
            failed=sum(1 for item in transactions if item.status == FAILED),
            debits=all_debits,
            credits=money(credits),
            difference=money(all_debits - credits),
            unmatched=unmatched,
            unfunded_credits=int(unfunded),
        )
