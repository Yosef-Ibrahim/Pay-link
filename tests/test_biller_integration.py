import asyncio
from decimal import Decimal

import httpx
import pytest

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
from paylink.modules.biller_integration.errors import (
    AdapterNotConfigured,
    BillerProtocolError,
)
from paylink.modules.biller_integration.factory import BillerAdapterFactory


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_electroco_adapter_maps_json_inquiry_and_payment() -> None:
    async def run() -> None:
        seen_requests: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen_requests.append(request)
            if request.url.path == "/inquiries":
                return httpx.Response(200, json={"amount": "350.00", "reference": "E-100"})
            return httpx.Response(200, json={"status": "paid", "reference": "E-101"})

        async with _client(handler) as client:
            adapter = ElectroCoAdapter("http://electroco", client)
            inquiry = await adapter.inquire(InquiryRequest("electricity", {"meter_number": "123"}))
            payment = await adapter.pay(
                PaymentRequest("pay-1", "electricity", Decimal("352.50"), {"meter_number": "123"})
            )

        assert inquiry.amount == Decimal("350.00")
        assert inquiry.biller_reference == "E-100"
        assert payment.outcome is PaymentOutcome.COMPLETED
        assert seen_requests[1].url.path == "/payments"
        assert b'"amount":"352.50"' in seen_requests[1].content

    asyncio.run(run())


def test_aquaco_adapter_maps_soap_refusal_without_losing_reason() -> None:
    async def run() -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            assert request.url.path == "/soap"
            assert b"<PaymentReference>pay&amp;1</PaymentReference>" in request.content
            return httpx.Response(
                200,
                text=(
                    "<Response><Status>failed</Status><Reference>A-1</Reference>"
                    "<Message>amount exceeds bill</Message></Response>"
                ),
            )

        async with _client(handler) as client:
            adapter = AquaCoAdapter("http://aquaco", client)
            result = await adapter.pay(
                PaymentRequest("pay&1", "water", Decimal("20.00"), {"account": "A&1"})
            )

        assert result.outcome is PaymentOutcome.FAILED
        assert result.biller_reference == "A-1"
        assert result.reason == "amount exceeds bill"

    asyncio.run(run())


def test_topupnet_adapter_requires_async_acceptance() -> None:
    async def run() -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(202, json={"status": "accepted", "reference": "T-1"})

        async with _client(handler) as client:
            adapter = TopUpNetAdapter("http://topupnet", client)
            result = await adapter.pay(
                PaymentRequest("pay-1", "mobile", Decimal("50.00"), {"phone": "01000000000"})
            )

        assert result.outcome is PaymentOutcome.ACCEPTED
        assert result.biller_reference == "T-1"

    asyncio.run(run())


def test_adapter_timeout_returns_unknown_for_a_payment() -> None:
    async def run() -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("mock timeout")

        async with _client(handler) as client:
            adapter = ElectroCoAdapter("http://electroco", client)
            result = await adapter.pay(
                PaymentRequest("pay-1", "electricity", Decimal("20.00"), {"meter_number": "123"})
            )

        assert result.outcome is PaymentOutcome.UNKNOWN
        assert result.biller_reference is None

    asyncio.run(run())


def test_adapter_rejects_malformed_provider_response() -> None:
    async def run() -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"status": "mystery"})

        async with _client(handler) as client:
            adapter = ElectroCoAdapter("http://electroco", client)
            with pytest.raises(BillerProtocolError):
                await adapter.pay(
                    PaymentRequest(
                        "pay-1",
                        "electricity",
                        Decimal("20.00"),
                        {"meter_number": "123"},
                    )
                )

    asyncio.run(run())


def test_adapter_factory_resolves_configured_adapter_and_rejects_unknown_key() -> None:
    adapter = object()
    factory = BillerAdapterFactory({"electroco": adapter})

    assert factory.create("electroco") is adapter
    with pytest.raises(AdapterNotConfigured):
        factory.create("unknown")
