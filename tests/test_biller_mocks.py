import asyncio
from decimal import Decimal

import httpx

from paylink.modules.biller_integration.adapters import (
    AquaCoAdapter,
    ElectroCoAdapter,
    TopUpNetAdapter,
)
from paylink.modules.biller_integration.contracts import (
    InquiryRequest,
    PaymentOutcome,
    PaymentRequest,
)
from paylink.modules.biller_integration.mocks import aquaco, electroco, topupnet


def _client(app: object) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://mock-biller",
    )


def test_electroco_mock_supports_adapter_inquiry_payment_and_status() -> None:
    async def run() -> None:
        electroco.payments.clear()
        async with _client(electroco.app) as client:
            adapter = ElectroCoAdapter("http://mock-biller", client)
            inquiry = await adapter.inquire(
                InquiryRequest("electricity", {"meter_number": "12345"})
            )
            payment = await adapter.pay(
                PaymentRequest(
                    "pay-1",
                    "electricity",
                    Decimal("350.00"),
                    {"meter_number": "12345"},
                )
            )
            status = await adapter.query(payment.biller_reference or "")

        assert inquiry.amount == Decimal("350.00")
        assert payment.outcome is PaymentOutcome.COMPLETED
        assert status.outcome is PaymentOutcome.COMPLETED

    asyncio.run(run())


def test_electroco_v2_signing_and_piaster_conversion(monkeypatch) -> None:
    async def run() -> None:
        electroco.v2_payments.clear()
        async with _client(electroco.app) as client:
            adapter = ElectroCoAdapter(
                "http://mock-biller",
                client,
                api_version="v2",
                signing_secret=secret.encode(),
            )
            inquiry = await adapter.inquire(
                InquiryRequest("electricity", {"meter_number": "12345"})
            )
            payment = await adapter.pay(
                PaymentRequest(
                    "pay-v2",
                    "electricity",
                    Decimal("352.50"),
                    {"meter_number": "12345"},
                )
            )
            status = await adapter.query(payment.biller_reference or "")

        assert inquiry.amount == Decimal("350.00")
        assert payment.outcome is PaymentOutcome.COMPLETED
        assert status.outcome is PaymentOutcome.COMPLETED

    secret = "local-electroco-v2-test-secret"
    monkeypatch.setenv("ELECTROCO_V2_SIGNING_SECRET", secret)
    asyncio.run(run())


def test_electroco_v2_rejects_missing_signing_secret() -> None:
    async def run() -> None:
        async with _client(electroco.app) as client:
            try:
                ElectroCoAdapter("http://mock-biller", client, api_version="v2")
            except ValueError as error:
                assert "signing secret" in str(error)
            else:
                raise AssertionError("ElectroCo v2 must require a signing secret")

    asyncio.run(run())


def test_aquaco_mock_refuses_amount_above_bill_amount() -> None:
    async def run() -> None:
        aquaco.payments.clear()
        async with _client(aquaco.app) as client:
            adapter = AquaCoAdapter("http://mock-biller", client)
            result = await adapter.pay(
                PaymentRequest(
                    "pay-2",
                    "water",
                    Decimal("101.00"),
                    {"account_number": "ACC-1"},
                )
            )
            status = await adapter.query(result.biller_reference or "")

        assert result.outcome is PaymentOutcome.FAILED
        assert result.reason == "Payment exceeds bill amount"
        assert status.outcome is PaymentOutcome.FAILED

    asyncio.run(run())


def test_topupnet_mock_accepts_then_completes_async_payment() -> None:
    async def run() -> None:
        topupnet.topups.clear()
        async with _client(topupnet.app) as client:
            adapter = TopUpNetAdapter("http://mock-biller", client)
            accepted = await adapter.pay(
                PaymentRequest(
                    "pay-3",
                    "mobile",
                    Decimal("50.00"),
                    {"phone": "01000000000"},
                )
            )
            completed = await adapter.query(accepted.biller_reference or "")

        assert accepted.outcome is PaymentOutcome.ACCEPTED
        assert completed.outcome is PaymentOutcome.COMPLETED

    asyncio.run(run())
