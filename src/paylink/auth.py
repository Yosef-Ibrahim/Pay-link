"""Shared administrator guard.

Admin routes use an administrator token from the environment. Role-based JWT
access (Q-07) is a later step; this guard keeps every admin route closed.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from uuid import UUID

from fastapi import Header, HTTPException, status


def _secret() -> str | None:
    return os.getenv("PAYLINK_CUSTOMER_TOKEN_SECRET") or None


def _encode(value: dict[str, object]) -> str:
    raw = json.dumps(value, separators=(",", ":"), sort_keys=True).encode()
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _decode(value: str) -> dict[str, object]:
    padded = value + "=" * (-len(value) % 4)
    return json.loads(base64.urlsafe_b64decode(padded.encode()).decode())


def make_principal_token(
    principal_id: UUID,
    role: str,
    *,
    secret: str | None = None,
    ttl_seconds: int = 3600,
) -> str:
    signing_secret = secret or _secret()
    if not signing_secret:
        raise ValueError("PAYLINK_CUSTOMER_TOKEN_SECRET is not configured")
    payload = _encode(
        {
            "sub": str(principal_id),
            "role": role,
            "exp": int(time.time()) + ttl_seconds,
        }
    )
    signature = hmac.new(
        signing_secret.encode(),
        payload.encode(),
        hashlib.sha256,
    ).digest()
    return f"{payload}.{base64.urlsafe_b64encode(signature).rstrip(b'=').decode()}"


def verify_principal_token(
    authorization: str | None,
    *,
    role: str,
) -> UUID | None:
    signing_secret = _secret()
    if not signing_secret:
        return None
    if authorization is None or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing bearer token")
    token = authorization.removeprefix("Bearer ").strip()
    try:
        payload_text, signature_text = token.rsplit(".", 1)
        expected = hmac.new(
            signing_secret.encode(),
            payload_text.encode(),
            hashlib.sha256,
        ).digest()
        supplied = base64.urlsafe_b64decode(signature_text + "=" * (-len(signature_text) % 4))
        if not hmac.compare_digest(expected, supplied):
            raise HTTPException(status_code=401, detail="Invalid bearer token")
        payload = _decode(payload_text)
        if payload.get("role") != role:
            raise HTTPException(status_code=403, detail="Insufficient permissions")
        if int(payload["exp"]) < int(time.time()):
            raise HTTPException(status_code=401, detail="Bearer token has expired")
        return UUID(str(payload["sub"]))
    except HTTPException:
        raise
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        raise HTTPException(status_code=401, detail="Invalid bearer token") from None


def require_customer_principal(
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> UUID | None:
    return verify_principal_token(authorization, role="customer")


def require_agent_principal(
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> UUID | None:
    return verify_principal_token(authorization, role="agent")


def require_admin_token(
    x_admin_token: str | None = Header(default=None),
) -> str:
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
    return "admin"
