"""Shared administrator guard.

Admin routes use an administrator token from the environment. Role-based JWT
access (Q-07) is a later step; this guard keeps every admin route closed.
"""

from __future__ import annotations

import os
import secrets

from fastapi import Header, HTTPException, status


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
