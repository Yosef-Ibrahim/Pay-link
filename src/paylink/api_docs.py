"""Shared OpenAPI metadata, tags, error schema and docs settings."""

from __future__ import annotations

import os
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from paylink.config import Config


class ErrorResponse(BaseModel):
    """Shared error body returned by every failed request."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"detail": "Invalid name or password"}]}
    )

    detail: str = Field(
        description="Human-readable error message.",
        examples=["Invalid name or password"],
    )


ERROR_DESCRIPTIONS: dict[int, str] = {
    400: "Bad request.",
    401: "Missing, invalid or expired token (or invalid login credentials).",
    403: "Authenticated caller is not allowed to use this resource.",
    404: "The requested resource was not found.",
    409: "Conflict with an existing resource or repeated request with different data.",
    422: "Input validation failed.",
    429: "Too many failed attempts. The account or IP is locked for a short time.",
    502: "The biller returned an error or an unreadable response.",
    503: "A required dependency or setting is unavailable.",
    504: "The biller did not answer in time.",
}

TAGS: list[dict[str, str]] = [
    {
        "name": "Auth",
        "description": (
            "Public registration and login. Returns a Bearer JWT used by every protected endpoint."
        ),
    },
    {
        "name": "Wallet & Fees",
        "description": (
            "Customer records, wallets, ledger entries and top-ups. Users see only "
            "their own wallet."
        ),
    },
    {
        "name": "Billers",
        "description": "Active biller catalog, services and internal biller callbacks.",
    },
    {
        "name": "Payments & Fraud",
        "description": (
            "Bill inquiry, payments (with Idempotency-Key), payment status, history "
            "and refund requests."
        ),
    },
    {
        "name": "Notifications & Reconciliation",
        "description": "Settlement reconciliation runs and their differences. Admin only.",
    },
    {
        "name": "Admin",
        "description": (
            "Admin-only operations: customers, agents, biller management, fee/limit "
            "config, refund review and reports. Admin role required."
        ),
    },
    {
        "name": "Health",
        "description": "Public liveness and database readiness probes.",
    },
]


def error_responses(*codes: int) -> dict[int, dict[str, Any]]:
    """Build FastAPI ``responses`` entries that use the shared ErrorResponse schema."""
    return {
        code: {
            "model": ErrorResponse,
            "description": ERROR_DESCRIPTIONS.get(code, "Error response."),
        }
        for code in codes
    }


def docs_enabled(config: Config) -> bool:
    override = os.getenv("PAYLINK_DOCS_ENABLED")
    if override is not None and override.strip():
        return override.strip().lower() in {"1", "true", "yes", "on"}
    return bool(config.value("docs.enabled"))


def docs_settings(config: Config) -> dict[str, Any]:
    section = config.section("docs")
    return {
        "enabled": docs_enabled(config),
        "swagger_url": str(section["swagger_url"]),
        "redoc_url": str(section["redoc_url"]),
        "openapi_url": str(section["openapi_url"]),
        "export_path": str(section["export_path"]),
    }


def use_shared_error_schema(app: Any) -> None:
    """Replace FastAPI's default 422 schema with the shared ErrorResponse schema."""
    base_openapi = app.openapi

    def custom_openapi() -> dict[str, Any]:
        if app.openapi_schema:
            return app.openapi_schema
        schema = base_openapi()
        for operations in schema.get("paths", {}).values():
            for operation in operations.values():
                if not isinstance(operation, dict):
                    continue
                response = operation.get("responses", {}).get("422")
                if not response:
                    continue
                content = response.setdefault("content", {})
                content["application/json"] = {
                    "schema": {"$ref": "#/components/schemas/ErrorResponse"}
                }
                response["description"] = ERROR_DESCRIPTIONS[422]
        app.openapi_schema = schema
        return schema

    app.openapi = custom_openapi


def build_app_kwargs(config: Config) -> dict[str, Any]:
    app_section = config.section("app")
    contact = app_section.get("contact", {})
    settings = docs_settings(config)
    kwargs: dict[str, Any] = {
        "title": str(app_section["title"]),
        "version": str(app_section["version"]),
        "description": str(app_section["description"]),
        "contact": {
            "name": str(contact.get("name", "")),
            "email": str(contact.get("email", "")),
            "url": str(contact.get("url", "")),
        },
        "openapi_tags": TAGS,
    }
    if settings["enabled"]:
        kwargs["docs_url"] = settings["swagger_url"]
        kwargs["redoc_url"] = settings["redoc_url"]
        kwargs["openapi_url"] = settings["openapi_url"]
    else:
        kwargs["docs_url"] = None
        kwargs["redoc_url"] = None
        kwargs["openapi_url"] = None
    return kwargs
