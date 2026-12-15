"""Hard case 8: a new biller is only a new adapter class plus config.

The test writes a brand-new GasCo adapter, adds one config entry, and runs a
full payment through the existing payment, wallet and fee modules.
"""

import asyncio
from collections.abc import Mapping
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx
from sqlalchemy.orm import Session

import paylink.models  # noqa: F401  (registers every table)
from paylink.config import Config
from paylink.events import EventBus
from paylink.modules.accounts_wallet.models import CustomerRecord
from paylink.modules.accounts_wallet.service import WalletService
from paylink.modules.biller_catalog.models import BillerRecord, BillerServiceRecord
from paylink.modules.biller_integration.adapters import ElectroCoAdapter
from paylink.modules.biller_integration.contracts import (
    BillerAdapter,
    InquiryRequest,
    InquiryResult,
    PaymentOutcome,
    PaymentRequest,
    PaymentResult,
)
from paylink.modules.biller_integration.registry import ADAPTER_BUILDERS
from paylink.modules.payment_processing.models import PaymentRecord
from paylink.modules.payment_processing.service import NewPayment, PaymentService
from paylink.modules.payment_processing.states import PaymentState
from paylink.runtime import build_adapters, build_runtime

NOW = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)


class GasCoAdapter:
    """A new biller integration. Nothing else in the code base knows GasCo."""

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url

    async def inquire(self, request: InquiryRequest) -> InquiryResult:
        return InquiryResult(Decimal("40.00"), "GAS-INQ")

    async def pay(self, request: PaymentRequest) -> PaymentResult:
        return PaymentResult(PaymentOutcome.COMPLETED, "GAS-1")

    async def query(self, biller_reference: str) -> PaymentResult:
        return PaymentResult(PaymentOutcome.COMPLETED, biller_reference)


def _gasco_builder(
    base_url: str, spec: Mapping[str, Any], client: httpx.AsyncClient
) -> BillerAdapter:
    return GasCoAdapter(base_url)


def _config_with_gasco(config: Config) -> Config:
    values = dict(config.values)
    billers = dict(values["billers"])
    billers["gasco"] = {
        "name": "GasCo",
        "adapter": "gasco",
        "base_url_env": "GASCO_BASE_URL",
    }
    values["billers"] = billers
    return Config(values)


def test_hard_case_8_new_biller_needs_only_an_adapter_and_config(
    session: Session, config: Config
) -> None:
    new_config = _config_with_gasco(config)
    builders = {**ADAPTER_BUILDERS, "gasco": _gasco_builder}
    factory = build_adapters(new_config, httpx.AsyncClient(), builders)

    customer = CustomerRecord(verification_level="basic", status="active")
    session.add(customer)
    session.flush()
    wallets = WalletService(session)
    wallet = wallets.open_wallet(owner_type="customer", owner_id=customer.id)
    wallets.top_up(wallet.id, Decimal("200.00"))
    biller = BillerRecord(name="GasCo", adapter_key="gasco", active=True)
    session.add(biller)
    session.flush()
    service = BillerServiceRecord(
        biller_id=biller.id,
        name="Gas",
        minimum_amount=Decimal("5.00"),
        maximum_amount=Decimal("10000.00"),
        active=True,
    )
    session.add(service)
    session.flush()
    payment_service = PaymentService(
        session, config=new_config, adapters=factory, bus=EventBus(), clock=lambda: NOW
    )

    view = asyncio.run(
        payment_service.create(
            NewPayment(
                customer_id=customer.id,
                service_id=service.id,
                amount=Decimal("40.00"),
                customer_inputs={},
            )
        )
    )

    assert view.state is PaymentState.COMPLETED
    assert view.biller_reference == "GAS-1"
    assert WalletService(session).balance(wallet.id).total == Decimal("160.00")
    assert session.query(PaymentRecord).one().biller_key == "gasco"


def test_an_unregistered_adapter_is_rejected_with_a_clear_error(
    config: Config,
) -> None:
    bytes_config = dict(config.values)
    billers = dict(bytes_config["billers"])
    billers["ghost"] = {
        "name": "Ghost",
        "adapter": "ghost",
        "base_url_env": "GHOST_BASE_URL",
    }
    bytes_config["billers"] = billers

    try:
        build_adapters(Config(bytes_config), httpx.AsyncClient())
    except Exception as error:
        assert "No adapter class is registered for 'ghost'" in str(error)
    else:
        raise AssertionError("An unknown adapter kind must fail at startup")


def test_runtime_builds_one_adapter_per_configured_biller(config: Config) -> None:
    runtime = build_runtime(config)

    assert isinstance(runtime.adapters.create("electroco"), ElectroCoAdapter)
    assert runtime.adapters.create("aquaco").__class__.__name__ == "AquaCoAdapter"
    assert runtime.adapters.create("topupnet").__class__.__name__ == "TopUpNetAdapter"
    assert set(runtime.senders) == {"sms", "push"}
