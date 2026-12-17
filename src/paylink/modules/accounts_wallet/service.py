"""Ledger-only wallet.

The balance is never stored. It is the sum of ledger entries:

* ``top_up``, ``refund`` and ``commission`` add money.
* ``capture`` takes money out of the balance.
* ``hold`` reserves money, ``release`` frees it again, ``capture`` consumes it.

available = total - held
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paylink.audit import record_audit
from paylink.modules.accounts_wallet.models import LedgerEntryRecord, WalletRecord
from paylink.money import money, require_positive_money

CREDIT_TYPES = ("top_up", "refund", "commission")
HOLD_TYPE = "hold"
RELEASE_TYPE = "release"
CAPTURE_TYPE = "capture"


class WalletNotFound(Exception):
    pass


class InsufficientFunds(Exception):
    pass


class AlreadyRefunded(Exception):
    """The payment already has a refund entry in its ledger."""


@dataclass(frozen=True)
class WalletBalance:
    total: Decimal
    held: Decimal
    available: Decimal


class WalletService:
    def __init__(self, session: Session) -> None:
        self._session = session

    def open_wallet(self, *, owner_type: str, owner_id: UUID) -> WalletRecord:
        wallet = WalletRecord(owner_type=owner_type, owner_id=owner_id, currency="EGP")
        self._session.add(wallet)
        self._session.flush()
        return wallet

    def get_wallet(self, wallet_id: UUID) -> WalletRecord:
        wallet = self._session.get(WalletRecord, wallet_id)
        if wallet is None:
            raise WalletNotFound("Wallet not found")
        return wallet

    def wallet_for_owner(self, owner_type: str, owner_id: UUID) -> WalletRecord:
        wallet = self._session.scalar(
            select(WalletRecord).where(
                WalletRecord.owner_type == owner_type,
                WalletRecord.owner_id == owner_id,
            )
        )
        if wallet is None:
            raise WalletNotFound("Wallet not found")
        return wallet

    def balance(self, wallet_id: UUID) -> WalletBalance:
        self.get_wallet(wallet_id)
        totals = dict(
            self._session.execute(
                select(LedgerEntryRecord.entry_type, func.sum(LedgerEntryRecord.amount))
                .where(LedgerEntryRecord.wallet_id == wallet_id)
                .group_by(LedgerEntryRecord.entry_type)
            ).all()
        )
        credits = sum((totals.get(name, Decimal("0.00")) for name in CREDIT_TYPES), Decimal())
        captured = totals.get(CAPTURE_TYPE, Decimal("0.00"))
        holds = totals.get(HOLD_TYPE, Decimal("0.00"))
        released = totals.get(RELEASE_TYPE, Decimal("0.00"))
        total = money(Decimal(credits) - Decimal(captured))
        held = money(Decimal(holds) - Decimal(released) - Decimal(captured))
        return WalletBalance(total=total, held=held, available=money(total - held))

    def top_up(
        self,
        wallet_id: UUID,
        amount: Decimal,
        *,
        actor: str = "customer",
        payment_id: UUID | None = None,
        reason: str = "Wallet top-up",
    ) -> LedgerEntryRecord:
        """Credit the wallet. The funding path (``accounts_wallet.funding``) is
        the only caller that moves real money here: it names the source in
        ``reason`` after the provider has approved the charge."""
        return self._credit(wallet_id, "top_up", amount, actor, payment_id, reason)

    def refund(
        self,
        wallet_id: UUID,
        amount: Decimal,
        *,
        actor: str = "support",
        payment_id: UUID | None = None,
    ) -> LedgerEntryRecord:
        """Credit a refund once: a payment can never be refunded twice."""
        require_positive_money(amount, "amount")
        self._lock(wallet_id)
        if payment_id is not None and self._refunded(payment_id):
            raise AlreadyRefunded("Payment was already refunded")
        return self._entry(wallet_id, "refund", amount, actor, payment_id, "Payment refund")

    def _refunded(self, payment_id: UUID) -> bool:
        return (
            self._session.scalar(
                select(LedgerEntryRecord.id)
                .where(
                    LedgerEntryRecord.payment_id == payment_id,
                    LedgerEntryRecord.entry_type == "refund",
                )
                .limit(1)
            )
            is not None
        )

    def credit_commission(
        self,
        wallet_id: UUID,
        amount: Decimal,
        *,
        payment_id: UUID | None = None,
    ) -> LedgerEntryRecord:
        return self._credit(
            wallet_id, "commission", amount, "system", payment_id, "Agent commission"
        )

    def hold(
        self,
        wallet_id: UUID,
        amount: Decimal,
        *,
        payment_id: UUID | None = None,
        actor: str = "system",
    ) -> LedgerEntryRecord:
        """Reserve money before the biller call. Never lets the balance go negative."""
        require_positive_money(amount, "amount")
        self._lock(wallet_id)
        if self.balance(wallet_id).available < amount:
            raise InsufficientFunds("Wallet does not have enough available balance")
        return self._entry(wallet_id, HOLD_TYPE, amount, actor, payment_id, "Funds held")

    def release(
        self,
        wallet_id: UUID,
        amount: Decimal,
        *,
        payment_id: UUID | None = None,
        actor: str = "system",
    ) -> LedgerEntryRecord:
        require_positive_money(amount, "amount")
        self._lock(wallet_id)
        return self._entry(wallet_id, RELEASE_TYPE, amount, actor, payment_id, "Hold released")

    def capture(
        self,
        wallet_id: UUID,
        amount: Decimal,
        *,
        payment_id: UUID | None = None,
        actor: str = "system",
    ) -> LedgerEntryRecord:
        require_positive_money(amount, "amount")
        self._lock(wallet_id)
        return self._entry(wallet_id, CAPTURE_TYPE, amount, actor, payment_id, "Funds captured")

    def _credit(
        self,
        wallet_id: UUID,
        entry_type: str,
        amount: Decimal,
        actor: str,
        payment_id: UUID | None,
        reason: str,
    ) -> LedgerEntryRecord:
        require_positive_money(amount, "amount")
        self._lock(wallet_id)
        return self._entry(wallet_id, entry_type, amount, actor, payment_id, reason)

    def _lock(self, wallet_id: UUID) -> WalletRecord:
        """Lock the wallet row so two writers cannot spend the same money."""
        wallet = self._session.scalar(
            select(WalletRecord).where(WalletRecord.id == wallet_id).with_for_update()
        )
        if wallet is None:
            raise WalletNotFound("Wallet not found")
        return wallet

    def _entry(
        self,
        wallet_id: UUID,
        entry_type: str,
        amount: Decimal,
        actor: str,
        payment_id: UUID | None,
        reason: str,
    ) -> LedgerEntryRecord:
        entry = LedgerEntryRecord(
            wallet_id=wallet_id,
            payment_id=payment_id,
            amount=money(amount),
            entry_type=entry_type,
        )
        self._session.add(entry)
        record_audit(
            self._session,
            actor=actor,
            reason=f"{reason}: {money(amount)} EGP",
            payment_id=payment_id,
            wallet_id=wallet_id,
        )
        self._session.flush()
        return entry
