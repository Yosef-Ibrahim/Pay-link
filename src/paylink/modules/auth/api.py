"""Public authentication endpoints: register and login."""

from __future__ import annotations

import re
from urllib.parse import parse_qs
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from paylink.api_docs import error_responses
from paylink.config import get_config
from paylink.database import get_db_session
from paylink.modules.auth.models import UserRecord
from paylink.modules.auth.service import (
    INVALID_CREDENTIALS_MESSAGE,
    AuthService,
    InvalidCredentials,
    LockedOut,
    RegistrationConflict,
)
from paylink.security import create_access_token, token_ttl_seconds

router = APIRouter(prefix="/auth", tags=["Auth"])

_AUTH = get_config().section("auth")
_MOBILE = _AUTH["mobile"]
_PASSWORD = _AUTH["password"]
_NAME = _AUTH["name"]

REGISTER_EXAMPLE = {
    "name": "Ahmed Hassan",
    "mobile": "01012345678",
    "password": "Strong#Pass1",
}
LOGIN_EXAMPLE = {"name": "Ahmed Hassan", "password": "Strong#Pass1"}


class RegisterRequest(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"examples": [REGISTER_EXAMPLE]},
    )

    name: str = Field(
        min_length=int(_NAME["min_length"]),
        max_length=int(_NAME["max_length"]),
        description="Unique account name used to log in. Comparison is case-insensitive.",
        examples=["Ahmed Hassan"],
    )
    mobile: str = Field(
        max_length=int(_MOBILE["max_length"]),
        pattern=str(_MOBILE["pattern"]),
        description=(
            "Egyptian mobile number. Spaces and dashes are removed, then the "
            "configured pattern is checked. Stored in normalized digit form."
        ),
        examples=["01012345678"],
    )
    password: str = Field(
        min_length=int(_PASSWORD["min_length"]),
        max_length=int(_PASSWORD["max_length"]),
        description=(
            "Account password. Must meet the configured length and complexity "
            "rules. Never stored or logged in plain text."
        ),
        examples=["Strong#Pass1"],
    )

    @field_validator("mobile", mode="before")
    @classmethod
    def normalize_mobile_input(cls, value: object) -> object:
        if isinstance(value, str):
            return re.sub(r"[\s-]", "", value.strip())
        return value


class LoginRequest(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [LOGIN_EXAMPLE]})

    name: str = Field(
        max_length=int(_NAME["max_length"]),
        description="Registered account name (case-insensitive).",
        examples=["Ahmed Hassan"],
    )
    password: str = Field(
        max_length=int(_PASSWORD["max_length"]),
        description="Account password.",
        examples=["Strong#Pass1"],
    )


class UserPublic(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "examples": [
                {
                    "id": "0b6f1a52-6f2a-4d3b-8f7e-1a2b3c4d5e6f",
                    "name": "Ahmed Hassan",
                    "mobile": "01012345678",
                    "role": "basic",
                }
            ]
        },
    )

    id: UUID = Field(description="User identifier. Also used as the wallet owner id.")
    name: str = Field(description="Display name.", examples=["Ahmed Hassan"])
    mobile: str | None = Field(
        default=None,
        description="Normalized mobile number. Null for the seeded admin account.",
        examples=["01012345678"],
    )
    role: str = Field(description="Account role: basic (user) or admin.", examples=["basic"])


class RegisterResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "id": "0b6f1a52-6f2a-4d3b-8f7e-1a2b3c4d5e6f",
                    "name": "Ahmed Hassan",
                    "mobile": "01012345678",
                    "role": "basic",
                    "wallet_id": "7c1d2e3f-4a5b-6c7d-8e9f-0a1b2c3d4e5f",
                }
            ]
        }
    )

    id: UUID = Field(description="New user identifier.")
    name: str = Field(description="Display name.", examples=["Ahmed Hassan"])
    mobile: str = Field(description="Normalized mobile number.", examples=["01012345678"])
    role: str = Field(description="Always the configured basic role.", examples=["basic"])
    wallet_id: UUID = Field(description="Wallet opened automatically for the new user.")


class TokenResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.payload.signature",
                    "token_type": "bearer",
                    "expires_in": 3600,
                    "user": {
                        "id": "0b6f1a52-6f2a-4d3b-8f7e-1a2b3c4d5e6f",
                        "name": "Ahmed Hassan",
                        "mobile": "01012345678",
                        "role": "basic",
                    },
                }
            ]
        }
    )

    access_token: str = Field(description="Signed JWT access token.")
    token_type: str = Field(
        default="bearer", description="Token type for the Authorization header."
    )
    expires_in: int = Field(description="Token lifetime in seconds.", examples=[3600])
    user: UserPublic = Field(description="Public account data of the logged-in user.")


def _login_schema() -> dict[str, object]:
    return {
        "requestBody": {
            "required": True,
            "description": (
                "JSON body for API clients. Swagger UI's Authorize dialog sends "
                "form fields username (the account name) and password."
            ),
            "content": {
                "application/json": {
                    "schema": LoginRequest.model_json_schema(
                        ref_template="#/components/schemas/{model}"
                    ),
                    "example": LOGIN_EXAMPLE,
                },
                "application/x-www-form-urlencoded": {
                    "schema": {
                        "type": "object",
                        "required": ["username", "password"],
                        "properties": {
                            "username": {
                                "type": "string",
                                "description": "Account name used for login.",
                                "example": "Ahmed Hassan",
                            },
                            "password": {
                                "type": "string",
                                "description": "Account password.",
                                "example": "Strong#Pass1",
                            },
                        },
                    }
                },
            },
        }
    }


@router.post(
    "/register",
    response_model=RegisterResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new user",
    description=(
        "Public endpoint. Creates a new account with the basic role and opens its "
        "wallet automatically. Name and mobile must be unique. The client cannot "
        "choose a role. Passwords are stored as salted Argon2 hashes."
    ),
    operation_id="auth_register",
    responses=error_responses(409, 422),
)
def register_user(
    request: RegisterRequest,
    session: Session = Depends(get_db_session),
) -> RegisterResponse:
    try:
        user, wallet_id = AuthService(session).register(
            request.name, request.mobile, request.password
        )
    except RegistrationConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return RegisterResponse(
        id=user.id,
        name=user.name,
        mobile=user.mobile or "",
        role=user.role,
        wallet_id=wallet_id,
    )


async def _read_login_payload(request: Request) -> tuple[str, str]:
    content_type = request.headers.get("content-type", "")
    if content_type.startswith("application/json"):
        try:
            payload = await request.json()
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Invalid JSON body") from exc
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="Invalid JSON body")
        name = payload.get("name")
        password = payload.get("password")
    elif content_type.startswith("application/x-www-form-urlencoded"):
        encoded = (await request.body()).decode("utf-8", errors="replace")
        fields = parse_qs(encoded, keep_blank_values=True)
        name = (fields.get("username") or fields.get("name") or [None])[0]
        password = (fields.get("password") or [None])[0]
    else:
        raise HTTPException(status_code=422, detail="Unsupported login content type")
    if not isinstance(name, str) or not name.strip() or not isinstance(password, str):
        raise HTTPException(status_code=422, detail="name and password are required")
    if len(name) > int(_NAME["max_length"]) or len(password) > int(_PASSWORD["max_length"]):
        raise HTTPException(status_code=422, detail="name or password is too long")
    return name, password


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Log in and get an access token",
    description=(
        "Public endpoint. Accepts JSON {name, password} or OAuth2 form fields "
        "username and password (Swagger Authorize dialog). On success returns a "
        "Bearer JWT with user id and role. Unknown name and wrong password return "
        "the same generic 401 message. Repeated failures lock the name and IP "
        "temporarily and return 429. Admin accounts use this same endpoint."
    ),
    operation_id="auth_login",
    responses=error_responses(401, 422, 429),
    openapi_extra=_login_schema(),
)
async def login_user(request: Request, session: Session = Depends(get_db_session)) -> TokenResponse:
    name, password = await _read_login_payload(request)
    client_ip = request.client.host if request.client else "unknown"
    try:
        user = AuthService(session).authenticate(name, password, client_ip)
    except LockedOut as error:
        raise HTTPException(status_code=429, detail=str(error)) from error
    except InvalidCredentials as error:
        raise HTTPException(status_code=401, detail=INVALID_CREDENTIALS_MESSAGE) from error
    token = create_access_token(user.id, user.role)
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        expires_in=token_ttl_seconds(),
        user=UserPublic.model_validate(user),
    )


__all__ = ["router", "UserRecord"]
