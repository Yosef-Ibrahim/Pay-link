"""Customer authentication: register, log in, and reach only your own records.

Each test names the failure it prevents: a customer proving who they are, and a
customer who tries to touch somebody else's money.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from uuid import UUID, uuid4

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from support import add_funding_source, fund_wallet

import paylink.models  # noqa: F401  (registers every table)
from paylink.audit import AuditRecord
from paylink.auth import decode_access_token, hash_password, verify_password
from paylink.config import Config
from paylink.database import Base, get_db_session
from paylink.deps import get_runtime
from paylink.main import app
from paylink.modules.accounts_wallet.models import CustomerRecord
from paylink.modules.biller_integration.contracts import (
    InquiryResult,
    PaymentOutcome,
    PaymentResult,
)
from paylink.modules.biller_integration.factory import BillerAdapterFactory
from paylink.runtime import Runtime

ADMIN_TOKEN = "test-admin-token"
PASSWORD = "customer-password-1"


class StubAdapter:
    def __init__(self) -> None:
        self.result = PaymentResult(PaymentOutcome.COMPLETED, "E-1")
        self.pay_calls = 0

    async def inquire(self, request: object) -> InquiryResult:
        return InquiryResult(Decimal("350.00"), "E-INQ")

    async def pay(self, request: object) -> PaymentResult:
        self.pay_calls += 1
        return self.result

    async def query(self, biller_reference: str) -> PaymentResult:
        return self.result


@pytest.fixture
def api(config: Config, monkeypatch: pytest.MonkeyPatch) -> Iterator[SimpleNamespace]:
    monkeypatch.setenv("PAYLINK_ADMIN_TOKEN", ADMIN_TOKEN)
    monkeypatch.setenv("PAYLINK_JWT_SECRET", "test-jwt-secret-for-the-unit-tests")
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    adapter = StubAdapter()
    runtime = Runtime(
        config=config,
        adapters=BillerAdapterFactory({"electroco": adapter}),
        senders={},
    )

    def override_session() -> Iterator[Session]:
        with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_session
    app.dependency_overrides[get_runtime] = lambda: runtime
    try:
        yield SimpleNamespace(
            client=TestClient(app), adapter=adapter, runtime=runtime, factory=factory
        )
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def _admin() -> dict[str, str]:
    return {"X-Admin-Token": ADMIN_TOKEN}


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _register(api: SimpleNamespace, password: str = PASSWORD) -> dict:
    response = api.client.post("/customers", json={"password": password})
    assert response.status_code == 201, response.text
    return response.json()


def _wallet_for(api: SimpleNamespace, customer_id: str, amount: str = "500.00") -> str:
    wallet = api.client.post(
        "/wallets", headers=_admin(), json={"owner_type": "customer", "owner_id": customer_id}
    ).json()
    assert fund_wallet(api.client, wallet, amount, headers=_admin()).status_code == 201
    return wallet["id"]


def _service(api: SimpleNamespace) -> str:
    assert (
        api.client.post(
            "/admin/billers",
            headers=_admin(),
            json={"name": "ElectroCo", "adapter_key": "electroco"},
        ).status_code
        == 201
    )
    service = api.client.post(
        "/admin/billers/electroco/services",
        headers=_admin(),
        json={
            "name": "Electricity",
            "minimum_amount": "5.00",
            "maximum_amount": "10000.00",
            "required_inputs": [{"field_name": "meter_number", "data_type": "string"}],
        },
    ).json()
    return service["id"]


def _payment_body(customer_id: str, service_id: str, amount: str = "100.00") -> dict:
    return {
        "customer_id": customer_id,
        "service_id": service_id,
        "amount": amount,
        "customer_inputs": {"meter_number": "12345"},
    }


def _handcrafted_token(
    customer_id: str, *, secret: str | None = None, expires_in: int = 900
) -> str:
    """A token built here, so expiry and signing key can be wrong on purpose."""
    now = datetime.now(UTC)
    payload = {
        "sub": customer_id,
        "iss": "paylink",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=expires_in)).timestamp()),
        "typ": "customer",
    }
    return jwt.encode(
        payload,
        secret or os.environ["PAYLINK_JWT_SECRET"],
        algorithm="HS256",
    )


# --------------------------------------------------------------------------- #
# passwords and tokens
# --------------------------------------------------------------------------- #


def test_a_password_is_stored_as_a_salted_digest_not_as_text() -> None:
    stored = hash_password("correct horse battery", iterations=1000)

    assert stored.startswith("pbkdf2_sha256$1000$")
    assert "correct horse battery" not in stored
    assert verify_password("correct horse battery", stored)
    assert not verify_password("correct horse battery ", stored)
    assert not verify_password("anything", None)
    assert hash_password("correct horse battery", iterations=1000) != stored


def test_register_returns_a_short_lived_access_token(api: SimpleNamespace) -> None:
    registered = _register(api)

    assert registered["verification_level"] == "basic"
    assert registered["token_type"] == "bearer"
    assert registered["expires_in"] == 1800  # 30 minutes, from config/auth.yaml
    assert decode_access_token(registered["access_token"]) == UUID(registered["id"])
    with api.factory() as session:
        stored = session.get(CustomerRecord, UUID(registered["id"]))
        assert stored.password_hash is not None
        assert PASSWORD not in stored.password_hash


def test_register_refuses_a_password_below_the_configured_length(api: SimpleNamespace) -> None:
    response = api.client.post("/customers", json={"password": "short"})

    assert response.status_code == 422
    assert "at least 8 characters" in response.json()["detail"]


def test_register_refuses_a_self_granted_verification_level(api: SimpleNamespace) -> None:
    response = api.client.post(
        "/customers", json={"password": PASSWORD, "verification_level": "verified"}
    )

    assert response.status_code == 422


def test_login_returns_a_token_and_a_wrong_password_is_refused(api: SimpleNamespace) -> None:
    registered = _register(api)

    good = api.client.post(
        "/auth/login", json={"customer_id": registered["id"], "password": PASSWORD}
    )
    wrong = api.client.post(
        "/auth/login", json={"customer_id": registered["id"], "password": "not-my-password"}
    )
    unknown = api.client.post(
        "/auth/login", json={"customer_id": str(uuid4()), "password": PASSWORD}
    )

    assert good.status_code == 200
    assert decode_access_token(good.json()["access_token"]) == UUID(registered["id"])
    assert wrong.status_code == 401
    assert wrong.json()["detail"] == "Customer id or password is incorrect"
    assert unknown.status_code == 401
    assert unknown.json()["detail"] == "Customer id or password is incorrect"


def test_an_expired_token_is_refused(api: SimpleNamespace) -> None:
    registered = _register(api)
    expired = _handcrafted_token(registered["id"], expires_in=-60)

    response = api.client.get(f"/customers/{registered['id']}", headers=_bearer(expired))

    assert response.status_code == 401
    assert "expired" in response.json()["detail"]


def test_a_token_signed_with_another_key_is_refused(api: SimpleNamespace) -> None:
    registered = _register(api)
    forged = _handcrafted_token(registered["id"], secret="another-signing-key-that-is-long-enough")

    response = api.client.get(f"/customers/{registered['id']}", headers=_bearer(forged))

    assert response.status_code == 401


def test_a_token_of_a_customer_that_no_longer_exists_is_refused(api: SimpleNamespace) -> None:
    registered = _register(api)
    with api.factory() as session:
        session.delete(session.get(CustomerRecord, UUID(registered["id"])))
        session.commit()

    response = api.client.get(
        f"/customers/{registered['id']}", headers=_bearer(registered["access_token"])
    )

    assert response.status_code == 401


def test_me_answers_the_signed_in_customer_only(api: SimpleNamespace) -> None:
    registered = _register(api)

    mine = api.client.get("/auth/me", headers=_bearer(registered["access_token"]))
    as_admin = api.client.get("/auth/me", headers=_admin())

    assert mine.status_code == 200
    assert mine.json()["id"] == registered["id"]
    assert as_admin.status_code == 403


# --------------------------------------------------------------------------- #
# the routes are closed
# --------------------------------------------------------------------------- #


def test_customer_routes_refuse_an_anonymous_caller(api: SimpleNamespace) -> None:
    registered = _register(api)
    wallet_id = _wallet_for(api, registered["id"])
    service_id = _service(api)

    anonymous = [
        api.client.get(f"/customers/{registered['id']}"),
        api.client.get(f"/wallets/{wallet_id}"),
        api.client.get(f"/wallets/{wallet_id}/ledger"),
        api.client.post(f"/wallets/{wallet_id}/top-ups", json={"amount": "10.00"}),
        api.client.post("/payments", json=_payment_body(registered["id"], service_id)),
        api.client.post(f"/customers/{registered['id']}/verification", json={"level": "verified"}),
    ]

    assert [response.status_code for response in anonymous] == [401] * len(anonymous)
    assert all(response.headers.get("www-authenticate") == "Bearer" for response in anonymous)


def test_the_admin_token_still_reaches_everything_it_reached_before(api: SimpleNamespace) -> None:
    registered = _register(api)
    wallet_id = _wallet_for(api, registered["id"])
    service_id = _service(api)

    read = api.client.get(f"/customers/{registered['id']}", headers=_admin())
    wallet = api.client.get(f"/wallets/{wallet_id}", headers=_admin())
    ledger = api.client.get(f"/wallets/{wallet_id}/ledger", headers=_admin())
    paid = api.client.post(
        "/payments", headers=_admin(), json=_payment_body(registered["id"], service_id)
    )
    upgraded = api.client.post(
        f"/customers/{registered['id']}/verification",
        headers=_admin(),
        json={"level": "verified"},
    )

    assert read.status_code == 200
    assert wallet.json()["total"] == "500.00"
    assert len(ledger.json()) == 1
    assert paid.status_code == 201
    assert upgraded.json()["verification_level"] == "verified"


def test_a_customer_reads_its_own_records(api: SimpleNamespace) -> None:
    registered = _register(api)
    wallet_id = _wallet_for(api, registered["id"])
    headers = _bearer(registered["access_token"])

    record = api.client.get(f"/customers/{registered['id']}", headers=headers)
    wallet = api.client.get(f"/wallets/{wallet_id}", headers=headers)
    ledger = api.client.get(f"/wallets/{wallet_id}/ledger", headers=headers)
    source = add_funding_source(
        api.client, owner_type="customer", owner_id=registered["id"], headers=headers
    )
    top_up = api.client.post(
        f"/wallets/{wallet_id}/top-ups",
        headers=headers,
        json={"amount": "50.00", "funding_source_id": source["id"]},
    )

    assert record.json()["id"] == registered["id"]
    assert wallet.json()["available"] == "500.00"
    assert ledger.status_code == 200
    assert top_up.status_code == 201
    assert top_up.json()["total"] == "550.00"


# --------------------------------------------------------------------------- #
# one customer can never touch another customer
# --------------------------------------------------------------------------- #


def test_customer_a_cannot_read_customer_bs_wallet(api: SimpleNamespace) -> None:
    alice = _register(api)
    bob = _register(api)
    bob_wallet = _wallet_for(api, bob["id"])

    response = api.client.get(f"/wallets/{bob_wallet}", headers=_bearer(alice["access_token"]))

    assert response.status_code == 403
    assert response.json()["detail"] == "A customer may only reach their own wallets"


def test_customer_a_cannot_read_or_change_customer_bs_record(api: SimpleNamespace) -> None:
    alice = _register(api)
    bob = _register(api)
    headers = _bearer(alice["access_token"])

    record = api.client.get(f"/customers/{bob['id']}", headers=headers)
    verification = api.client.post(
        f"/customers/{bob['id']}/verification", headers=headers, json={"level": "verified"}
    )

    assert record.status_code == 403
    assert verification.status_code == 403
    with api.factory() as session:
        assert session.get(CustomerRecord, UUID(bob["id"])).verification_level == "basic"


def test_customer_a_cannot_pay_from_customer_bs_account(api: SimpleNamespace) -> None:
    alice = _register(api)
    bob = _register(api)
    _wallet_for(api, alice["id"])
    _wallet_for(api, bob["id"])
    service_id = _service(api)

    response = api.client.post(
        "/payments",
        headers=_bearer(alice["access_token"]),
        json=_payment_body(bob["id"], service_id),
    )

    assert response.status_code == 403
    assert api.adapter.pay_calls == 0


def test_customer_a_cannot_read_customer_bs_payment(api: SimpleNamespace) -> None:
    alice = _register(api)
    bob = _register(api)
    _wallet_for(api, bob["id"])
    service_id = _service(api)
    bob_payment = api.client.post(
        "/payments", headers=_admin(), json=_payment_body(bob["id"], service_id)
    ).json()

    reference = bob_payment["reference"]
    read = api.client.get(f"/payments/{reference}", headers=_bearer(alice["access_token"]))
    history = api.client.get(
        f"/payments/{reference}/history", headers=_bearer(alice["access_token"])
    )
    refund = api.client.post(
        f"/payments/{reference}/refund-requests",
        headers=_bearer(alice["access_token"]),
        json={"reason": "Not mine"},
    )

    assert read.status_code == 403
    assert history.status_code == 403
    assert refund.status_code == 403


def test_customer_a_cannot_open_or_fill_a_wallet_for_customer_b(api: SimpleNamespace) -> None:
    alice = _register(api)
    bob = _register(api)
    bob_wallet = _wallet_for(api, bob["id"])

    opened = api.client.post(
        "/wallets",
        headers=_bearer(alice["access_token"]),
        json={"owner_type": "customer", "owner_id": bob["id"]},
    )
    topped_up = api.client.post(
        f"/wallets/{bob_wallet}/top-ups",
        headers=_bearer(alice["access_token"]),
        json={"amount": "999.00"},
    )

    assert opened.status_code == 403
    assert topped_up.status_code == 403
    with api.factory() as session:
        assert session.get(CustomerRecord, UUID(bob["id"])) is not None


def test_a_customer_cannot_open_an_agent_wallet(api: SimpleNamespace) -> None:
    alice = _register(api)
    agent = api.client.post("/admin/agents", headers=_admin()).json()

    response = api.client.post(
        "/wallets",
        headers=_bearer(alice["access_token"]),
        json={"owner_type": "agent", "owner_id": agent["id"]},
    )

    assert response.status_code == 403


def test_a_customer_cannot_ask_for_an_agent_payment(api: SimpleNamespace) -> None:
    alice = _register(api)
    _wallet_for(api, alice["id"])
    agent = api.client.post("/admin/agents", headers=_admin()).json()
    service_id = _service(api)

    response = api.client.post(
        "/payments",
        headers=_bearer(alice["access_token"]),
        json={**_payment_body(alice["id"], service_id), "agent_id": agent["id"]},
    )

    assert response.status_code == 403


def test_a_customer_verification_request_stays_pending_for_the_admin(
    api: SimpleNamespace,
) -> None:
    registered = _register(api)
    headers = _bearer(registered["access_token"])

    requested = api.client.post(
        f"/customers/{registered['id']}/verification", headers=headers, json={"level": "verified"}
    )

    assert requested.status_code == 200
    assert requested.json()["verification_level"] == "basic"
    assert requested.json()["verification_request"] == "pending"
    with api.factory() as session:
        reasons = list(session.scalars(select(AuditRecord.reason)))
    assert "Verification requested by the customer" in reasons

    approved = api.client.post(
        f"/customers/{registered['id']}/verification",
        headers=_admin(),
        json={"level": "verified"},
    )
    assert approved.json()["verification_level"] == "verified"
    assert approved.json()["verification_request"] == "approved"


def test_a_password_set_from_the_console_lets_that_customer_log_in(
    console_api: SimpleNamespace,
) -> None:
    created = console_api.client.post(
        "/admin/customers",
        headers=_admin(),
        json={"verification_level": "basic", "password": "console-password-1"},
    )
    detail = console_api.client.get(f"/admin/customers/{created.json()['id']}", headers=_admin())
    login = console_api.client.post(
        "/auth/login",
        json={"customer_id": created.json()["id"], "password": "console-password-1"},
    )
    no_password = console_api.client.post(
        "/admin/customers", headers=_admin(), json={"verification_level": "basic"}
    )
    login_without = console_api.client.post(
        "/auth/login",
        json={"customer_id": no_password.json()["id"], "password": "console-password-1"},
    )

    assert created.status_code == 201
    assert detail.json()["can_log_in"] is True
    assert login.status_code == 200
    assert login_without.status_code == 401
