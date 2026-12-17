"""The mock funding provider: a card network and a bank in one object.

A real deployment would ask an acquirer or a bank to move the money and would
trust only its answer. Here the provider is the same idea without the network:
it reads the sandbox numbers from ``config/funding.yaml``, decides one of three
outcomes, and never touches the ledger. The ledger is written by
``paylink.modules.accounts_wallet.funding`` from the decision this returns.

Three outcomes, like a payment sandbox:

* ``approved``  the money is available;
* ``declined``  the issuer or the balance said no (insufficient funds);
* ``failed``    the provider could not be reached, so nobody knows.

Two sandbox values make the last two reachable on demand: a source whose
reference ends with ``sandbox_decline_suffix`` always declines, and one that
ends with ``sandbox_failure_suffix`` always fails.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from uuid import uuid4

from paylink.config import Config
from paylink.money import money

CARD = "card"
BANK_ACCOUNT = "bank_account"
KINDS = (CARD, BANK_ACCOUNT)

APPROVED = "approved"
DECLINED = "declined"
FAILED = "failed"


@dataclass(frozen=True)
class ProviderDecision:
    status: str
    reference: str | None = None
    reason: str | None = None


class MockFundingProvider:
    def __init__(self, config: Config) -> None:
        self._config = config

    @property
    def name(self) -> str:
        return str(self._config.value("funding.provider.name"))

    def opening_balance(self, kind: str) -> Decimal:
        """What the provider says a brand new source of this kind can fund."""
        return money(self._config.decimal(f"funding.provider.opening_balance.{kind}"))

    def default_last4(self, kind: str) -> str:
        return str(self._config.value(f"funding.provider.default_last4.{kind}"))

    def reference_for(self, kind: str, last4: str) -> str:
        if kind == CARD:
            return f"**** **** **** {last4}"
        return f"MOCK-EG-**** {last4}"

    def authorize(
        self, *, kind: str, reference: str, amount: Decimal, available: Decimal
    ) -> ProviderDecision:
        """Ask the provider to charge ``amount`` on ``reference``."""
        if reference.endswith(str(self._config.value("funding.provider.sandbox_failure_suffix"))):
            return ProviderDecision(
                FAILED,
                None,
                f"The provider did not answer (sandbox {kind} "
                f"{self._config.value('funding.provider.sandbox_failure_suffix')})",
            )
        if reference.endswith(str(self._config.value("funding.provider.sandbox_decline_suffix"))):
            return ProviderDecision(
                DECLINED,
                None,
                f"The issuer declined the charge (sandbox {kind} "
                f"{self._config.value('funding.provider.sandbox_decline_suffix')})",
            )
        if amount > available:
            return ProviderDecision(
                DECLINED,
                None,
                f"Insufficient funds on the funding source: {money(available)} EGP available, "
                f"{money(amount)} EGP asked",
            )
        return ProviderDecision(APPROVED, f"MOCK-{uuid4().hex[:10].upper()}")
