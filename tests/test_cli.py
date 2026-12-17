import json

import pytest

from paylink import cli


class FakeResponse:
    def __init__(self, status_code: int, payload: object) -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = json.dumps(payload)

    def json(self) -> object:
        return self._payload


class FakeClient:
    calls: list[dict[str, object]] = []
    next_response: FakeResponse = FakeResponse(200, {"status": "ok"})
    base_url = ""

    def __init__(self, base_url: str, timeout: float) -> None:
        self.base_url = base_url
        self.timeout = timeout

    def __enter__(self) -> "FakeClient":
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def request(self, method: str, path: str, **kwargs: object) -> FakeResponse:
        self.calls.append({"base_url": self.base_url, "method": method, "path": path, **kwargs})
        return self.next_response


@pytest.fixture
def fake_client(monkeypatch: pytest.MonkeyPatch) -> type[FakeClient]:
    FakeClient.calls = []
    FakeClient.next_response = FakeResponse(200, {"status": "ok"})
    monkeypatch.setattr(cli.httpx, "Client", FakeClient)
    return FakeClient


def test_cli_health_and_inquire(fake_client: type[FakeClient], capsys) -> None:
    assert cli.main(["--base-url", "http://api:8000/", "health"]) == 0
    assert fake_client.calls[0] == {
        "base_url": "http://api:8000",
        "method": "GET",
        "path": "/health",
    }
    assert json.loads(capsys.readouterr().out) == {"status": "ok"}

    assert cli.main(["inquire", "electroco", "--input", "meter_number=12345"]) == 0
    call = fake_client.calls[1]
    assert call["method"] == "POST"
    assert call["path"] == "/inquiries"
    assert call["json"] == {
        "biller_key": "electroco",
        "customer_inputs": {"meter_number": "12345"},
    }


def test_cli_pay_sends_idempotency_key_and_inputs(
    fake_client: type[FakeClient],
) -> None:
    fake_client.next_response = FakeResponse(201, {"reference": "PAY-1", "state": "completed"})

    code = cli.main(
        [
            "pay",
            "--customer-id",
            "c-1",
            "--service-id",
            "s-1",
            "--amount",
            "100.00",
            "--idempotency-key",
            "key-1",
            "--input",
            "meter_number=12345",
        ]
    )

    assert code == 0
    call = fake_client.calls[0]
    assert call["path"] == "/payments"
    assert call["headers"] == {"Idempotency-Key": "key-1"}
    assert call["json"] == {
        "customer_id": "c-1",
        "service_id": "s-1",
        "amount": "100.00",
        "customer_inputs": {"meter_number": "12345"},
    }


def test_cli_payment_history_and_http_error(fake_client: type[FakeClient]) -> None:
    fake_client.next_response = FakeResponse(
        200, {"payment": {"reference": "PAY-1"}, "attempts": [], "audit": []}
    )
    assert cli.main(["payment", "--reference", "PAY-1", "--history"]) == 0
    assert fake_client.calls[0]["path"] == "/payments/PAY-1/history"

    fake_client.next_response = FakeResponse(404, {"detail": "Payment not found"})
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["payment", "--reference", "missing"])
    assert exit_info.value.code == 404


def test_cli_rejects_input_without_equals() -> None:
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["inquire", "electroco", "--input", "meter_number"])
    assert exit_info.value.code == 2
