"""Authentication and authorization.

Two kinds of caller can reach the API:

* the administrator, who presents ``PAYLINK_ADMIN_TOKEN`` in the
  ``X-Admin-Token`` header and may read and change anything;
* a customer, who registers with a password, logs in, and then presents the
  short-lived access token in ``Authorization: Bearer <token>``. A customer may
  only ever reach their own records.

Passwords are stored as PBKDF2-HMAC-SHA256 digests with a per-customer random
salt (``hashlib.pbkdf2_hmac``, so there is no native build step and no extra
dependency). Access tokens are JWTs signed HS256 with ``PAYLINK_JWT_SECRET``;
the lifetime, the issuer and the password rules live in ``config/auth.yaml``.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

import jwt
from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from paylink.config import ConfigError, get_config
from paylink.database import get_db_session
from paylink.modules.accounts_wallet.models import CustomerRecord

ADMIN_KIND = "admin"
CUSTOMER_KIND = "customer"
PASSWORD_SCHEME = "pbkdf2_sha256"
SALT_BYTES = 16
BEARER = "bearer"
JWT_ALGORITHM = "HS256"


class InvalidToken(Exception):
    """The access token is missing, malformed, signed with another key or expired."""


@dataclass(frozen=True)
class Principal:
    """Who is calling: the administrator, or one signed-in customer."""

    kind: Literal["admin", "customer"]
    customer_id: UUID | None = None

    @property
    def is_admin(self) -> bool:
        return self.kind == ADMIN_KIND


# --------------------------------------------------------------------------- #
# passwords
# --------------------------------------------------------------------------- #


def _auth_config() -> dict[str, object]:
    try:
        config = get_config()
        return {
            "issuer": str(config.value("auth.issuer")),
            "ttl_minutes": config.integer("auth.access_token_ttl_minutes"),
            "iterations": config.integer("auth.pbkdf2_iterations"),
            "minimum_length": config.integer("auth.password_min_length"),
        }
    except ConfigError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication is not configured",
        ) from exc


def hash_password(password: str, *, iterations: int | None = None) -> str:
    """Return ``pbkdf2_sha256$<iterations>$<salt>$<digest>`` for a new password."""
    rounds = iterations if iterations is not None else int(_auth_config()["iterations"])
    salt = secrets.token_bytes(SALT_BYTES)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, rounds)
    return f"{PASSWORD_SCHEME}${rounds}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str | None) -> bool:
    """Constant-time check of a password against a stored digest."""
    if not stored:
        return False
    parts = stored.split("$")
    if len(parts) != 4 or parts[0] != PASSWORD_SCHEME:
        return False
    _, rounds, salt_hex, digest_hex = parts
    try:
        iterations = int(rounds)
        salt = bytes.fromhex(salt_hex)
    except ValueError:
        return False
    if iterations < 1:
        return False
    candidate = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(candidate.hex(), digest_hex)


def check_password_rules(password: str) -> None:
    """Reject a password the configuration does not allow (422)."""
    rules = _auth_config()
    minimum = int(rules["minimum_length"])  # type: ignore[arg-type]
    if len(password) < minimum:
        raise HTTPException(
            status_code=422,
            detail=f"password must be at least {minimum} characters",
        )
    if len(password) > 256:
        raise HTTPException(
            status_code=422,
            detail="password must be at most 256 characters",
        )


# --------------------------------------------------------------------------- #
# access tokens
# --------------------------------------------------------------------------- #


def jwt_secret() -> str:
    secret = os.getenv("PAYLINK_JWT_SECRET")
    if not secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Customer authentication is not configured",
        )
    return secret


def create_access_token(customer_id: UUID) -> tuple[str, int]:
    """Return ``(token, expires_in_seconds)`` for one customer."""
    rules = _auth_config()
    ttl_minutes = int(rules["ttl_minutes"])  # type: ignore[arg-type]
    issued_at = datetime.now(UTC)
    payload = {
        "sub": str(customer_id),
        "iss": str(rules["issuer"]),
        "iat": int(issued_at.timestamp()),
        "exp": int((issued_at + timedelta(minutes=ttl_minutes)).timestamp()),
        "typ": "customer",
    }
    token = jwt.encode(payload, jwt_secret(), algorithm=JWT_ALGORITHM)
    return token, ttl_minutes * 60


def decode_access_token(token: str) -> UUID:
    """Return the customer id in a valid token, or raise ``InvalidToken``."""
    rules = _auth_config()
    try:
        payload = jwt.decode(
            token,
            jwt_secret(),
            algorithms=[JWT_ALGORITHM],
            issuer=str(rules["issuer"]),
            options={"require": ["exp", "sub", "iss"]},
        )
    except jwt.PyJWTError as exc:
        raise InvalidToken("The access token is invalid or has expired") from exc
    if payload.get("typ") != "customer":
        raise InvalidToken("The access token is not a customer token")
    try:
        return UUID(str(payload["sub"]))
    except (KeyError, ValueError) as exc:
        raise InvalidToken("The access token does not identify a customer") from exc


# --------------------------------------------------------------------------- #
# dependencies
# --------------------------------------------------------------------------- #


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def _admin_token_matches(supplied: str | None) -> bool:
    expected = os.getenv("PAYLINK_ADMIN_TOKEN")
    if not expected or supplied is None:
        return False
    return secrets.compare_digest(supplied, expected)


def require_admin_token(
    x_admin_token: str | None = Header(default=None),
) -> str:
    """Administrator guard for the admin routes and the operations console."""
    expected_token = os.getenv("PAYLINK_ADMIN_TOKEN")
    if not expected_token:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Catalog administration is not configured",
        )
    if x_admin_token is None or not secrets.compare_digest(x_admin_token, expected_token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid administrator credentials",
        )
    return ADMIN_KIND


def current_principal(
    x_admin_token: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    session: Session = Depends(get_db_session),
) -> Principal:
    """Resolve the caller: the administrator, or the customer behind the bearer token."""
    if x_admin_token is not None:
        if _admin_token_matches(x_admin_token):
            return Principal(kind=ADMIN_KIND)
        raise _unauthorized("Invalid administrator credentials")
    if authorization:
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != BEARER or not token.strip():
            raise _unauthorized("Send the access token as: Authorization: Bearer <access token>")
        try:
            customer_id = decode_access_token(token.strip())
        except InvalidToken as error:
            raise _unauthorized(str(error)) from error
        customer = session.get(CustomerRecord, customer_id)
        if customer is None:
            raise _unauthorized("The customer in this token no longer exists")
        return Principal(kind=CUSTOMER_KIND, customer_id=customer.id)
    raise _unauthorized(
        "Authentication is required: send a customer access token or the admin token"
    )


def get_current_customer(
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_db_session),
) -> CustomerRecord:
    """The signed-in customer itself. The administrator is refused here."""
    if principal.customer_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This route answers the signed-in customer, not the administrator",
        )
    customer = session.get(CustomerRecord, principal.customer_id)
    if customer is None:
        raise _unauthorized("The customer in this token no longer exists")
    return customer


def authorize_customer(principal: Principal, customer_id: UUID) -> None:
    """Refuse a customer that reaches for somebody else's records (403)."""
    if principal.is_admin:
        return
    if principal.customer_id == customer_id:
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="A customer may only reach their own records",
    )
