"""Authentication business rules: register, login, lockout and admin seeding."""

from __future__ import annotations

import os
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from paylink.config import Config, get_config
from paylink.modules.accounts_wallet.models import CustomerRecord
from paylink.modules.accounts_wallet.service import (
    WalletNotFound,
    WalletService,
    create_customer,
)
from paylink.modules.auth.models import LoginAttemptRecord, UserRecord
from paylink.security import (
    StartupConfigError,
    hash_password,
    require_admin_credentials,
    require_jwt_secret,
    verify_dummy_password,
    verify_password,
)

INVALID_CREDENTIALS_MESSAGE = "Invalid name or password"
LOCKED_OUT_MESSAGE = "Too many failed login attempts. Try again later."


class RegistrationConflict(Exception):
    """A name or mobile number is already taken."""


class InvalidCredentials(Exception):
    """Unknown name or wrong password (deliberately not distinguished)."""


class LockedOut(Exception):
    """Too many failed attempts; the identifier is locked for a short time."""


def normalize_name(name: str) -> str:
    return " ".join(name.strip().split()).casefold()


def normalize_mobile(mobile: str) -> str:
    return re.sub(r"[\s-]", "", mobile.strip())


def _now() -> datetime:
    return datetime.now(UTC)


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def validate_name(name: str, config: Config) -> str:
    cleaned = " ".join(name.strip().split())
    minimum = config.integer("auth.name.min_length")
    maximum = config.integer("auth.name.max_length")
    if not minimum <= len(cleaned) <= maximum:
        raise ValueError(f"name must be between {minimum} and {maximum} characters")
    return cleaned


def validate_mobile(mobile: str, config: Config) -> str:
    normalized = normalize_mobile(mobile)
    if not normalized.isdigit():
        raise ValueError("mobile must contain digits only")
    if len(normalized) > config.integer("auth.mobile.max_length"):
        raise ValueError("mobile is too long")
    pattern = str(config.value("auth.mobile.pattern"))
    if re.fullmatch(pattern, normalized) is None:
        raise ValueError("mobile does not match the accepted format")
    return normalized


def validate_password(password: str, config: Config) -> None:
    minimum = config.integer("auth.password.min_length")
    maximum = config.integer("auth.password.max_length")
    if not minimum <= len(password) <= maximum:
        raise ValueError(f"password must be between {minimum} and {maximum} characters")
    rules = (
        ("require_uppercase", any(char.isupper() for char in password), "an uppercase letter"),
        ("require_lowercase", any(char.islower() for char in password), "a lowercase letter"),
        ("require_digit", any(char.isdigit() for char in password), "a digit"),
        (
            "require_symbol",
            any(not char.isalnum() for char in password),
            "a symbol",
        ),
    )
    for key, ok, label in rules:
        if config.value(f"auth.password.{key}") and not ok:
            raise ValueError(f"password must contain {label}")


class AuthService:
    def __init__(
        self,
        session: Session,
        *,
        config: Config | None = None,
        clock: Callable[[], datetime] = _now,
    ) -> None:
        self._session = session
        self._config = config or get_config()
        self._clock = clock

    def register(self, name: str, mobile: str, password: str) -> tuple[UserRecord, UUID]:
        cleaned_name = validate_name(name, self._config)
        normalized_name = normalize_name(cleaned_name)
        admin_name = os.getenv("ADMIN_NAME", "").strip()
        if admin_name and normalized_name == normalize_name(admin_name):
            raise RegistrationConflict("This name is not available")
        normalized_mobile = validate_mobile(mobile, self._config)
        validate_password(password, self._config)

        existing_name = self._session.scalar(
            select(UserRecord.id).where(UserRecord.name_normalized == normalized_name)
        )
        if existing_name is not None:
            raise RegistrationConflict("Name is already registered")
        existing_mobile = self._session.scalar(
            select(UserRecord.id).where(UserRecord.mobile == normalized_mobile)
        )
        if existing_mobile is not None:
            raise RegistrationConflict("Mobile number is already registered")

        user = UserRecord(
            id=uuid4(),
            name=cleaned_name,
            name_normalized=normalized_name,
            mobile=normalized_mobile,
            password_hash=hash_password(password),
            role=str(self._config.value("auth.role")),
        )
        self._session.add(user)
        self._session.flush()
        create_customer(self._session, customer_id=user.id)
        wallet = WalletService(self._session).open_wallet(owner_type="customer", owner_id=user.id)
        self._session.commit()
        return user, wallet.id

    def authenticate(self, name: str, password: str, ip_address: str) -> UserRecord:
        now = self._clock()
        normalized_name = normalize_name(name)
        identifiers = (f"name:{normalized_name}", f"ip:{ip_address}")
        for identifier in identifiers:
            attempt = self._session.get(LoginAttemptRecord, identifier)
            if attempt is not None and attempt.locked_until is not None:
                if _as_utc(attempt.locked_until) > now:
                    raise LockedOut(LOCKED_OUT_MESSAGE)

        user = self._session.scalar(
            select(UserRecord).where(UserRecord.name_normalized == normalized_name)
        )
        if user is None:
            verify_dummy_password(password)
            valid = False
        else:
            valid = verify_password(user.password_hash, password)

        if not valid:
            for identifier in identifiers:
                self._record_failure(identifier, now)
            self._session.commit()
            raise InvalidCredentials(INVALID_CREDENTIALS_MESSAGE)

        for identifier in identifiers:
            attempt = self._session.get(LoginAttemptRecord, identifier)
            if attempt is not None:
                self._session.delete(attempt)
        user.failed_login_attempts = 0
        user.locked_until = None
        self._session.commit()
        return user

    def _record_failure(self, identifier: str, now: datetime) -> None:
        max_attempts = self._config.integer("auth.lockout.max_attempts")
        lock_minutes = self._config.integer("auth.lockout.lock_minutes")
        attempt = self._session.get(LoginAttemptRecord, identifier)
        if attempt is None:
            attempt = LoginAttemptRecord(identifier=identifier, attempts=0)
            self._session.add(attempt)
        attempt.attempts += 1
        attempt.updated_at = now
        if attempt.attempts >= max_attempts:
            attempt.locked_until = now + timedelta(minutes=lock_minutes)
        self._session.flush()


def _seed_admin_once(session: Session, name: str, password: str, config: Config) -> UserRecord:
    normalized_name = normalize_name(name)
    admin_role = str(config.value("auth.admin_role"))
    user = session.scalar(select(UserRecord).where(UserRecord.name_normalized == normalized_name))
    if user is None:
        user = UserRecord(
            id=uuid4(),
            name=name.strip(),
            name_normalized=normalized_name,
            mobile=None,
            password_hash=hash_password(password),
            role=admin_role,
        )
        session.add(user)
        session.flush()
    else:
        user.name = name.strip()
        user.name_normalized = normalized_name
        user.role = admin_role
        if not verify_password(user.password_hash, password):
            user.password_hash = hash_password(password)

    if session.get(CustomerRecord, user.id) is None:
        create_customer(session, customer_id=user.id)
    wallets = WalletService(session)
    try:
        wallets.wallet_for_owner("customer", user.id)
    except WalletNotFound:
        wallets.open_wallet(owner_type="customer", owner_id=user.id)
    session.commit()
    return user


def seed_admin(session: Session, *, config: Config | None = None) -> UserRecord:
    """Create or update the admin account from ADMIN_NAME and ADMIN_PASSWORD.

    Several API workers start together. If another worker inserts the admin first,
    the unique-name violation is caught and the row is re-read and updated.
    """
    loaded = config or get_config()
    name, password = require_admin_credentials()
    attempts = 5
    for attempt in range(attempts):
        try:
            return _seed_admin_once(session, name, password, loaded)
        except IntegrityError:
            session.rollback()
            if attempt == attempts - 1:
                raise
            time.sleep(0.1 * (attempt + 1))
    raise StartupConfigError("Admin account could not be seeded")


def bootstrap_startup(
    *,
    session_factory: sessionmaker[Session] | None = None,
    config: Config | None = None,
) -> None:
    """Validate required environment settings and seed the admin account."""
    loaded = config or get_config()
    require_jwt_secret()
    require_admin_credentials()
    if session_factory is None:
        from paylink.database import SessionLocal

        session_factory = SessionLocal
    with session_factory() as session:
        seed_admin(session, config=loaded)


__all__ = [
    "AuthService",
    "InvalidCredentials",
    "LockedOut",
    "RegistrationConflict",
    "StartupConfigError",
    "bootstrap_startup",
    "normalize_mobile",
    "normalize_name",
    "seed_admin",
    "validate_mobile",
    "validate_name",
    "validate_password",
]
