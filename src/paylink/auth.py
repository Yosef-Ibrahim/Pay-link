"""FastAPI authentication dependencies (Bearer JWT, roles)."""

from __future__ import annotations

from uuid import UUID

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer

from paylink.security import (
    Principal,
    TokenError,
    create_access_token,
    decode_access_token,
)

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login", auto_error=False)


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(token: str | None = Depends(oauth2_scheme)) -> Principal:
    """Require a valid Bearer JWT and return the caller."""
    if not token:
        raise _unauthorized("Not authenticated")
    try:
        return decode_access_token(token)
    except TokenError as error:
        raise _unauthorized(str(error)) from None


def require_admin(principal: Principal = Depends(get_current_user)) -> Principal:
    """Require the admin role. A normal user gets 403."""
    if not principal.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin role required",
        )
    return principal


def make_principal_token(
    principal_id: UUID,
    role: str,
    *,
    secret: str | None = None,
    ttl_seconds: int = 3600,
) -> str:
    """Create a signed token (used by tests and internal tooling)."""
    return create_access_token(principal_id, role, ttl_seconds=ttl_seconds, secret=secret)
