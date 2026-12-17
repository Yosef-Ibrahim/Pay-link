import asyncio
import hashlib
import hmac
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
            with pytest.raises(ValueError, match="signing secret"):
                ElectroCoAdapter("http://mock-biller", client, api_version="v2")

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


def test_electroco_mock_simulates_failure_and_delay(monkeypatch) -> None:
    import time

    async def run() -> None:
        electroco.payments.clear()
        async with _client(electroco.app) as client:
            adapter = ElectroCoAdapter("http://mock-biller", client)
            started = time.monotonic()
            payment = await adapter.pay(
                PaymentRequest(
                    "pay-fail",
                    "electricity",
                    Decimal("350.00"),
                    {"meter_number": "12345"},
                )
            )
            elapsed = time.monotonic() - started

        assert payment.outcome is PaymentOutcome.FAILED
        assert payment.reason == "Simulated biller refusal"
        assert elapsed >= 0.015

    monkeypatch.setenv("ELECTROCO_SIMULATE_FAILURE", "1")
    monkeypatch.setenv("ELECTROCO_RESPONSE_DELAY_SECONDS", "0.02")
    asyncio.run(run())


def test_aquaco_mock_simulates_refusal_and_delay(monkeypatch) -> None:
    import time

    async def run() -> None:
        aquaco.payments.clear()
        async with _client(aquaco.app) as client:
            adapter = AquaCoAdapter("http://mock-biller", client)
            started = time.monotonic()
            result = await adapter.pay(
                PaymentRequest(
                    "pay-refuse",
                    "water",
                    Decimal("50.00"),
                    {"account_number": "ACC-1"},
                )
            )
            elapsed = time.monotonic() - started

        assert result.outcome is PaymentOutcome.FAILED
        assert result.reason == "Simulated biller refusal"
        assert elapsed >= 0.015

    monkeypatch.setenv("AQUACO_FORCE_REFUSAL", "1")
    monkeypatch.setenv("AQUACO_RESPONSE_DELAY_SECONDS", "0.02")
    asyncio.run(run())


def test_topupnet_mock_posts_the_async_callback_when_configured(monkeypatch) -> None:
    from types import SimpleNamespace

    class ImmediateTimer:
        def __init__(self, delay, function, args=(), kwargs=None) -> None:
            self.delay = delay
            self.function = function
            self.args = args
            self.kwargs = kwargs or {}
            scheduled.append(self)

        def start(self) -> None:
            return None

        def fire(self) -> None:
            self.function(*self.args, **self.kwargs)

    scheduled: list[ImmediateTimer] = []

    calls: list[dict[str, object]] = []

    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

    def fake_post(
        url: str, json: dict[str, object], timeout: float, **options: object
    ) -> FakeResponse:
        calls.append({"url": url, "json": json, "timeout": timeout, **options})
        return FakeResponse()

    topupnet.topups.clear()
    monkeypatch.setenv("TOPUPNET_CALLBACK_URL", "http://api:8000/billers/topupnet/callbacks")
    monkeypatch.setenv("TOPUPNET_CALLBACK_DELAY_SECONDS", "2")
    monkeypatch.setenv("TOPUPNET_CALLBACK_SIGNING_SECRET", "test-topupnet-callback-secret")
    monkeypatch.setattr(topupnet.threading, "Timer", ImmediateTimer)
    monkeypatch.setattr(topupnet, "httpx", SimpleNamespace(post=fake_post))

    async def run() -> None:
        async with _client(topupnet.app) as client:
            adapter = TopUpNetAdapter("http://mock-biller", client)
            await adapter.pay(
                PaymentRequest(
                    "pay-cb",
                    "mobile",
                    Decimal("50.00"),
                    {"phone": "01000000000"},
                )
            )

    asyncio.run(run())

    assert len(scheduled) == 1
    assert scheduled[0].delay == 2
    assert calls == []
    scheduled[0].fire()

    assert len(calls) == 1
    assert calls[0]["url"] == "http://api:8000/billers/topupnet/callbacks"
    payload = calls[0]["json"]
    assert isinstance(payload, dict)
    assert payload["status"] == "success"
    assert payload["reference"] in topupnet.topups
    assert topupnet.topups[payload["reference"]]["status"] == "completed"
    canonical = "\n".join(
        ["topupnet", str(payload["reference"]), str(payload["status"]), str(payload["message"])]
    ).encode()
    expected = hmac.new(b"test-topupnet-callback-secret", canonical, hashlib.sha256).hexdigest()
    assert calls[0]["headers"] == {"X-Signature": expected}


def test_topupnet_mock_callback_reports_forced_failure(monkeypatch) -> None:
    from types import SimpleNamespace

    calls: list[dict[str, object]] = []

    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

    def fake_post(
        url: str, json: dict[str, object], timeout: float, **options: object
    ) -> FakeResponse:
        calls.append({"url": url, "json": json, "timeout": timeout, **options})
        return FakeResponse()

    topupnet.topups["topup-fail"] = {
        "status": "accepted",
        "reference": "topup-fail",
        "message": "Top-up accepted for asynchronous processing",
    }
    monkeypatch.setenv("TOPUPNET_CALLBACK_URL", "http://api:8000/billers/topupnet/callbacks")
    monkeypatch.setenv("TOPUPNET_FORCE_FAILURE", "true")
    monkeypatch.setattr(topupnet, "httpx", SimpleNamespace(post=fake_post))

    topupnet._deliver_callback("topup-fail")

    assert len(calls) == 1
    payload = calls[0]["json"]
    assert isinstance(payload, dict)
    assert payload["status"] == "failed"
    assert topupnet.topups["topup-fail"]["status"] == "failed"
