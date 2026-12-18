"""Password hashing, JWT tokens and environment startup checks."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from paylink.config import get_config

DEFAULT_JWT_SECRETS = {
    "",
    "secret",
    "changeme",
    "change-me",
    "default",
    "dev-secret",
    "jwt-secret",
    "local-dev-jwt-secret-change-me",
}
MIN_JWT_SECRET_LENGTH = 16
JWT_ALGORITHM = "HS256"

_HASHER = PasswordHasher()
_DUMMY_HASH = _HASHER.hash("paylink-dummy-password-for-timing")


class StartupConfigError(RuntimeError):
    """Required startup settings are missing or unsafe."""


class TokenError(Exception):
    """The access token is missing data, invalid, expired or tampered with."""


@dataclass(frozen=True)
class Principal:
    """Authenticated caller decoded from an access token."""

    id: UUID
    role: str

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


def require_jwt_secret() -> str:
    secret = os.getenv("JWT_SECRET", "").strip()
    if not secret or secret.lower() in DEFAULT_JWT_SECRETS or len(secret) < MIN_JWT_SECRET_LENGTH:
        raise StartupConfigError(
            "JWT_SECRET must be set to a strong non-default value of at least "
            f"{MIN_JWT_SECRET_LENGTH} characters"
        )
    return secret


def require_admin_credentials() -> tuple[str, str]:
    name = os.getenv("ADMIN_NAME", "").strip()
    password = os.getenv("ADMIN_PASSWORD", "")
    if not name:
        raise StartupConfigError("ADMIN_NAME must be set before starting PayLink")
    if not password:
        raise StartupConfigError("ADMIN_PASSWORD must be set before starting PayLink")
    return name, password


def hash_password(password: str) -> str:
    """Hash a password with Argon2id and a random per-password salt."""
    return _HASHER.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """Check a password in constant time against an Argon2 hash."""
    try:
        return _HASHER.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError, VerificationError):
        return False


def verify_dummy_password(password: str) -> None:
    """Spend the same hashing work when the account name does not exist."""
    verify_password(_DUMMY_HASH, password)


def token_ttl_seconds() -> int:
    raw = os.getenv("TOKEN_EXPIRY_MINUTES")
    if raw is not None and raw.strip():
        try:
            minutes = int(raw)
        except ValueError as exc:
            raise StartupConfigError("TOKEN_EXPIRY_MINUTES must be an integer") from exc
    else:
        minutes = get_config().integer("auth.token_ttl_minutes")
    if minutes <= 0:
        raise StartupConfigError("Token expiry must be positive")
    return minutes * 60


def create_access_token(
    user_id: UUID,
    role: str,
    *,
    ttl_seconds: int | None = None,
    secret: str | None = None,
) -> str:
    signing_secret = secret or require_jwt_secret()
    lifetime = token_ttl_seconds() if ttl_seconds is None else ttl_seconds
    now = int(datetime.now(UTC).timestamp())
    payload = {
        "sub": str(user_id),
        "role": role,
        "iat": now,
        "exp": now + lifetime,
        "iss": "paylink",
    }
    return jwt.encode(payload, signing_secret, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str, *, secret: str | None = None) -> Principal:
    signing_secret = secret or require_jwt_secret()
    try:
        payload = jwt.decode(
            token,
            signing_secret,
            algorithms=[JWT_ALGORITHM],
            options={"require": ["sub", "role", "exp"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise TokenError("Token has expired") from exc
    except jwt.InvalidTokenError as exc:
        raise TokenError("Invalid token") from exc
    try:
        user_id = UUID(str(payload["sub"]))
        role = str(payload["role"])
    except (ValueError, KeyError, TypeError) as exc:
        raise TokenError("Invalid token") from exc
    if not role:
        raise TokenError("Invalid token")
    return Principal(id=user_id, role=role)
