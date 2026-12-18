"""Authentication, admin seeding, lockout and resource isolation tests."""

from collections.abc import Iterator
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import paylink.models  # noqa: F401  (registers every table)
from paylink.auth import make_principal_token
from paylink.config import Config
from paylink.database import Base, get_db_session
from paylink.deps import get_runtime
from paylink.main import app
from paylink.modules.accounts_wallet.models import WalletRecord
from paylink.modules.auth.models import UserRecord
from paylink.modules.auth.service import (
    StartupConfigError,
    bootstrap_startup,
    seed_admin,
)
from paylink.modules.biller_integration.contracts import (
    InquiryResult,
    PaymentOutcome,
    PaymentResult,
)
from paylink.modules.biller_integration.factory import BillerAdapterFactory
from paylink.runtime import Runtime
from paylink.security import verify_password

ADMIN_NAME = "admin"
ADMIN_PASSWORD = "Admin#Pass123"
JWT_SECRET = "test-jwt-secret-0123456789abcdef"
USER = {
    "name": "Ahmed Hassan",
    "mobile": "01012345678",
    "password": "Strong#Pass1",
}
OTHER = {
    "name": "Mona Ali",
    "mobile": "01123456789",
    "password": "Strong#Pass2",
}


class StubAdapter:
    async def inquire(self, request: object) -> InquiryResult:
        return InquiryResult(__import__("decimal").Decimal("350.00"), "E-INQ")

    async def pay(self, request: object) -> PaymentResult:
        return PaymentResult(PaymentOutcome.COMPLETED, "E-1")

    async def query(self, biller_reference: str) -> PaymentResult:
        return PaymentResult(PaymentOutcome.COMPLETED, biller_reference)


class RecordingSender:
    def send(self, recipient: str, body: str) -> None:
        return None


@pytest.fixture
def api(config: Config, monkeypatch: pytest.MonkeyPatch) -> Iterator[SimpleNamespace]:
    monkeypatch.setenv("ADMIN_NAME", ADMIN_NAME)
    monkeypatch.setenv("ADMIN_PASSWORD", ADMIN_PASSWORD)
    monkeypatch.setenv("JWT_SECRET", JWT_SECRET)
    monkeypatch.setenv("TOKEN_EXPIRY_MINUTES", "60")
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as setup:
        seed_admin(setup, config=config)

    runtime = Runtime(
        config=config,
        adapters=BillerAdapterFactory({"electroco": StubAdapter()}),
        senders={"sms": RecordingSender(), "push": RecordingSender()},
    )

    def override_session() -> Iterator[Session]:
        with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_session
    app.dependency_overrides[get_runtime] = lambda: runtime
    try:
        yield SimpleNamespace(client=TestClient(app), factory=factory)
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def _register(api: SimpleNamespace, payload: dict[str, str] | None = None):
    return api.client.post("/auth/register", json=payload or USER)


def _login(api: SimpleNamespace, name: str, password: str):
    return api.client.post("/auth/login", json={"name": name, "password": password})


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _admin_bearer(api: SimpleNamespace) -> dict[str, str]:
    response = _login(api, ADMIN_NAME, ADMIN_PASSWORD)
    assert response.status_code == 200
    return _bearer(response.json()["access_token"])


def _user_bearer(api: SimpleNamespace, payload: dict[str, str] | None = None) -> SimpleNamespace:
    registered = _register(api, payload)
    assert registered.status_code == 201
    logged_in = _login(api, (payload or USER)["name"], (payload or USER)["password"])
    assert logged_in.status_code == 200
    return SimpleNamespace(
        body=registered.json(),
        token=logged_in.json()["access_token"],
        headers=_bearer(logged_in.json()["access_token"]),
    )


def test_register_creates_basic_user_with_hashed_password_and_wallet(api: SimpleNamespace) -> None:
    response = _register(api)

    assert response.status_code == 201
    body = response.json()
    assert body["name"] == USER["name"]
    assert body["mobile"] == USER["mobile"]
    assert body["role"] == "basic"
    assert body["wallet_id"]
    assert "password" not in body
    assert "password_hash" not in body

    with api.factory() as session:
        user = session.get(UserRecord, UUID(body["id"]))
        assert user is not None
        assert user.password_hash != USER["password"]
        assert user.password_hash.startswith("$argon2")
        assert verify_password(user.password_hash, USER["password"])
        wallet = session.scalar(
            select(WalletRecord).where(
                WalletRecord.owner_type == "customer",
                WalletRecord.owner_id == user.id,
            )
        )
        assert wallet is not None


def test_register_rejects_duplicate_name_case_insensitively(api: SimpleNamespace) -> None:
    assert _register(api).status_code == 201

    duplicate = _register(api, {**USER, "name": "ahmed hassan", "mobile": "01234567890"})

    assert duplicate.status_code == 409


def test_register_rejects_duplicate_mobile(api: SimpleNamespace) -> None:
    assert _register(api).status_code == 201

    duplicate = _register(api, {**OTHER, "mobile": USER["mobile"]})

    assert duplicate.status_code == 409


@pytest.mark.parametrize("mobile", ["12345", "0101234567a", "02012345678", "+201012345678"])
def test_register_rejects_invalid_mobile(api: SimpleNamespace, mobile: str) -> None:
    response = _register(api, {**USER, "mobile": mobile})

    assert response.status_code == 422


def test_register_normalizes_mobile_number(api: SimpleNamespace) -> None:
    response = _register(api, {**USER, "mobile": "010 1234 5678"})

    assert response.status_code == 201
    assert response.json()["mobile"] == "01012345678"


def test_register_rejects_weak_password(api: SimpleNamespace) -> None:
    for password in ("short1A", "alllowercase1", "ALLUPPERCASE1", "NoDigitsHere"):
        response = _register(api, {**USER, "name": f"User {password[:4]}", "password": password})
        assert response.status_code == 422, password


def test_register_rejects_missing_fields(api: SimpleNamespace) -> None:
    response = api.client.post("/auth/register", json={"name": "Only Name"})

    assert response.status_code == 422


def test_register_rejects_role_selection(api: SimpleNamespace) -> None:
    response = _register(api, {**USER, "role": "admin"})

    assert response.status_code == 422
    with api.factory() as session:
        assert session.scalar(select(UserRecord).where(UserRecord.role == "admin")) is not None
        assert session.scalar(select(UserRecord).where(UserRecord.name == USER["name"])) is None


def test_register_rejects_admin_name(api: SimpleNamespace) -> None:
    response = _register(api, {**USER, "name": "ADMIN"})

    assert response.status_code == 409


def test_login_returns_jwt_with_user_id_and_role(api: SimpleNamespace) -> None:
    registered = _register(api).json()

    response = _login(api, USER["name"], USER["password"])

    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 3600
    assert body["access_token"]
    assert "password" not in body
    principal = make_principal_token(uuid4(), "basic")
    assert principal.count(".") == 2
    decoded = __import__("jwt").decode(body["access_token"], JWT_SECRET, algorithms=["HS256"])
    assert decoded["sub"] == registered["id"]
    assert decoded["role"] == "basic"
    assert decoded["exp"] > decoded["iat"]


def test_login_accepts_oauth2_form_fields_for_swagger_authorize(
    api: SimpleNamespace,
) -> None:
    registered = _register(api).json()

    response = api.client.post(
        "/auth/login",
        data={"username": USER["name"], "password": USER["password"]},
    )

    assert response.status_code == 200
    token = response.json()["access_token"]
    assert token
    assert (
        api.client.get(
            f"/wallets/{registered['wallet_id']}",
            headers={"Authorization": f"Bearer {token}"},
        ).status_code
        == 200
    )


def test_login_wrong_password_and_unknown_name_return_the_same_401(
    api: SimpleNamespace,
) -> None:
    _register(api)

    wrong = _login(api, USER["name"], "Wrong#Pass9")
    unknown = _login(api, "Nobody Here", "Wrong#Pass9")

    assert wrong.status_code == 401
    assert unknown.status_code == 401
    assert wrong.json() == unknown.json() == {"detail": "Invalid name or password"}


def test_login_locks_out_after_repeated_failures(
    api: SimpleNamespace, config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    lockout_config = Config(
        {
            **config.values,
            "auth": {
                **config.section("auth"),
                "lockout": {"max_attempts": 5, "lock_minutes": 15},
            },
        }
    )
    monkeypatch.setattr(
        "paylink.modules.auth.service.get_config", lambda: lockout_config
    )
    _register(api)
    for _ in range(5):
        assert _login(api, USER["name"], "Wrong#Pass9").status_code == 401

    locked = _login(api, USER["name"], USER["password"])

    assert locked.status_code == 429
    assert "later" in locked.json()["detail"].lower()


def test_login_rejects_expired_tampered_and_missing_tokens(api: SimpleNamespace) -> None:
    user = _user_bearer(api)
    wallet_id = user.body["wallet_id"]
    expired = make_principal_token(UUID(user.body["id"]), "basic", ttl_seconds=-1)
    tampered = user.token[:-1] + ("a" if user.token[-1] != "a" else "b")

    assert api.client.get(f"/wallets/{wallet_id}").status_code == 401
    assert api.client.get(f"/wallets/{wallet_id}", headers=_bearer(expired)).status_code == 401
    assert api.client.get(f"/wallets/{wallet_id}", headers=_bearer(tampered)).status_code == 401
    assert api.client.get("/health").status_code == 200


def test_admin_is_seeded_from_env_and_password_change_updates_hash(
    api: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, config: Config
) -> None:
    with api.factory() as session:
        admin = session.scalar(select(UserRecord).where(UserRecord.name_normalized == ADMIN_NAME))
        assert admin is not None
        assert admin.role == "admin"
        assert admin.password_hash.startswith("$argon2")
        assert verify_password(admin.password_hash, ADMIN_PASSWORD)
        wallet = session.scalar(
            select(WalletRecord).where(
                WalletRecord.owner_type == "customer", WalletRecord.owner_id == admin.id
            )
        )
        assert wallet is not None
        first_id = admin.id

    monkeypatch.setenv("ADMIN_PASSWORD", "NewAdmin#Pass456")
    with api.factory() as session:
        seed_admin(session, config=config)
        admin = session.scalar(select(UserRecord).where(UserRecord.name_normalized == ADMIN_NAME))
        assert admin is not None
        assert admin.id == first_id
        assert verify_password(admin.password_hash, "NewAdmin#Pass456")
        assert not verify_password(admin.password_hash, ADMIN_PASSWORD)


def test_seed_admin_recovers_when_another_worker_inserted_first(
    api: SimpleNamespace, config: Config
) -> None:
    class StaleFirstRead:
        def __init__(self, inner: Session) -> None:
            self.inner = inner
            self.reads = 0

        def scalar(self, *args: object, **kwargs: object) -> object:
            self.reads += 1
            if self.reads == 1:
                return None
            return self.inner.scalar(*args, **kwargs)

        def __getattr__(self, name: str) -> object:
            return getattr(self.inner, name)

    with api.factory() as session:
        wrapped = StaleFirstRead(session)
        admin = seed_admin(wrapped, config=config)  # type: ignore[arg-type]
        assert admin.role == "admin"
        assert wrapped.reads >= 2


@pytest.mark.parametrize("missing", ["ADMIN_NAME", "ADMIN_PASSWORD", "JWT_SECRET"])
def test_app_startup_fails_without_required_env_variables(
    api: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
    missing: str,
) -> None:
    monkeypatch.delenv(missing, raising=False)

    with pytest.raises(StartupConfigError, match=missing):
        bootstrap_startup(session_factory=api.factory)


def test_app_startup_rejects_default_jwt_secret(
    api: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JWT_SECRET", "change-me")

    with pytest.raises(StartupConfigError, match="JWT_SECRET"):
        bootstrap_startup(session_factory=api.factory)


def test_admin_logs_in_and_reaches_admin_endpoints_while_user_gets_403(
    api: SimpleNamespace,
) -> None:
    user = _user_bearer(api)
    admin_login = _login(api, ADMIN_NAME, ADMIN_PASSWORD)
    assert admin_login.status_code == 200
    admin_headers = _bearer(admin_login.json()["access_token"])
    decoded = __import__("jwt").decode(
        admin_login.json()["access_token"], JWT_SECRET, algorithms=["HS256"]
    )
    assert decoded["role"] == "admin"

    assert api.client.get("/admin/config", headers=admin_headers).status_code == 200
    forbidden = api.client.get("/admin/config", headers=user.headers)
    assert forbidden.status_code == 403
    assert api.client.get("/admin/config").status_code == 401
    assert api.client.post("/admin/agents", headers=user.headers).status_code == 403
    assert api.client.post("/admin/agents", headers=admin_headers).status_code == 201


def _create_catalog(api: SimpleNamespace) -> str:
    admin = _admin_bearer(api)
    assert (
        api.client.post(
            "/admin/billers",
            headers=admin,
            json={"name": "ElectroCo", "adapter_key": "electroco"},
        ).status_code
        == 201
    )
    service = api.client.post(
        "/admin/billers/electroco/services",
        headers=admin,
        json={
            "name": "Electricity",
            "minimum_amount": "5.00",
            "maximum_amount": "10000.00",
            "required_inputs": [{"field_name": "meter_number", "data_type": "string"}],
        },
    )
    assert service.status_code == 201
    return service.json()["id"]


def test_user_a_cannot_read_or_spend_from_user_b_wallet(api: SimpleNamespace) -> None:
    alice = _user_bearer(
        api, {"name": "Alice Hassan", "mobile": "01011111111", "password": "Strong#Pass1"}
    )
    bob = _user_bearer(
        api, {"name": "Bob Ali", "mobile": "01022222222", "password": "Strong#Pass2"}
    )
    assert (
        api.client.post(
            f"/wallets/{alice.body['wallet_id']}/top-ups",
            headers=alice.headers,
            json={"amount": "500.00"},
        ).status_code
        == 201
    )

    assert (
        api.client.get(f"/wallets/{bob.body['wallet_id']}", headers=alice.headers).status_code
        == 403
    )
    assert (
        api.client.get(f"/wallets/{alice.body['wallet_id']}", headers=bob.headers).status_code
        == 403
    )
    assert (
        api.client.post(
            f"/wallets/{bob.body['wallet_id']}/top-ups",
            headers=alice.headers,
            json={"amount": "10.00"},
        ).status_code
        == 403
    )
    assert (
        api.client.get(
            f"/wallets/{bob.body['wallet_id']}/ledger", headers=alice.headers
        ).status_code
        == 403
    )


def test_payment_uses_token_user_id_and_blocks_other_customer(api: SimpleNamespace) -> None:
    service_id = _create_catalog(api)
    alice = _user_bearer(
        api, {"name": "Alice Hassan", "mobile": "01011111111", "password": "Strong#Pass1"}
    )
    bob = _user_bearer(
        api, {"name": "Bob Ali", "mobile": "01022222222", "password": "Strong#Pass2"}
    )
    for user in (alice, bob):
        api.client.post(
            f"/wallets/{user.body['wallet_id']}/top-ups",
            headers=user.headers,
            json={"amount": "500.00"},
        )

    forged = api.client.post(
        "/payments",
        headers={**alice.headers, "Idempotency-Key": "forged-1"},
        json={
            "customer_id": bob.body["id"],
            "service_id": service_id,
            "amount": "100.00",
            "customer_inputs": {"meter_number": "12345"},
        },
    )
    assert forged.status_code == 403

    created = api.client.post(
        "/payments",
        headers={**alice.headers, "Idempotency-Key": "own-1"},
        json={
            "service_id": service_id,
            "amount": "100.00",
            "customer_inputs": {"meter_number": "12345"},
        },
    )
    assert created.status_code == 201
    reference = created.json()["reference"]

    assert (
        api.client.get(f"/wallets/{alice.body['wallet_id']}", headers=alice.headers).json()["total"]
        == "397.50"
    )
    assert (
        api.client.get(f"/wallets/{bob.body['wallet_id']}", headers=bob.headers).json()["total"]
        == "500.00"
    )
    assert api.client.get(f"/payments/{reference}", headers=alice.headers).status_code == 200
    assert api.client.get(f"/payments/{reference}", headers=bob.headers).status_code == 403
    assert api.client.get(f"/payments/{reference}/history", headers=bob.headers).status_code == 403
    refund = api.client.post(
        f"/payments/{reference}/refund-requests",
        headers=bob.headers,
        json={"reason": "Not mine"},
    )
    assert refund.status_code == 403


def test_payment_idempotency_and_409_still_work_with_auth(api: SimpleNamespace) -> None:
    service_id = _create_catalog(api)
    user = _user_bearer(api)
    api.client.post(
        f"/wallets/{user.body['wallet_id']}/top-ups",
        headers=user.headers,
        json={"amount": "500.00"},
    )
    headers = {**user.headers, "Idempotency-Key": "retry-auth-1"}
    body = {
        "service_id": service_id,
        "amount": "100.00",
        "customer_inputs": {"meter_number": "12345"},
    }

    first = api.client.post("/payments", headers=headers, json=body)
    second = api.client.post("/payments", headers=headers, json=body)
    conflict = api.client.post("/payments", headers=headers, json={**body, "amount": "150.00"})

    assert first.status_code == 201
    assert second.json()["reference"] == first.json()["reference"]
    assert conflict.status_code == 409
