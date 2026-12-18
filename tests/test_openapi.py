"""OpenAPI contract tests: validity, security, tags, responses and examples."""

import json

import jsonschema
import pytest
from fastapi.testclient import TestClient
from openapi_spec_validator import validate

from paylink import api_docs
from paylink.config import Config
from paylink.main import app

PUBLIC_PATHS = {
    ("post", "/auth/register"),
    ("post", "/auth/login"),
    ("get", "/health"),
    ("get", "/ready"),
    ("post", "/billers/{biller_key}/callbacks"),
}


@pytest.fixture(scope="module")
def spec() -> dict:
    response = TestClient(app).get("/openapi.json")
    assert response.status_code == 200
    return response.json()


def _operations(spec: dict):
    for path, methods in spec["paths"].items():
        for method, operation in methods.items():
            if method in {"get", "post", "put", "patch", "delete"}:
                yield method, path, operation


def test_generated_openapi_is_valid(spec: dict) -> None:
    validate(spec)


def test_exported_openapi_file_is_valid() -> None:
    with open("docs/openapi.json", encoding="utf-8") as handle:
        exported = json.load(handle)
    validate(exported)
    assert exported["info"]["title"] == "PayLink API"
    assert exported["info"]["contact"]["email"] == "paylink@example.com"


def test_app_metadata_comes_from_config(spec: dict) -> None:
    info = spec["info"]
    assert info["title"] == "PayLink API"
    assert info["version"]
    assert "Idempotency-Key" in info["description"]
    assert "Bearer" in info["description"]
    assert info["contact"]["name"]
    assert info["contact"]["email"]
    assert info["contact"]["url"]


def test_tags_have_descriptions_and_expected_order(spec: dict) -> None:
    expected = [
        "Auth",
        "Wallet & Fees",
        "Billers",
        "Payments & Fraud",
        "Notifications & Reconciliation",
        "Admin",
        "Health",
    ]
    tags = [tag["name"] for tag in spec["tags"]]
    assert tags[: len(expected)] == expected
    assert all(tag.get("description") for tag in spec["tags"])


def test_every_operation_has_tag_summary_description_and_unique_operation_id(
    spec: dict,
) -> None:
    operation_ids = []
    for _, _, operation in _operations(spec):
        assert operation.get("tags")
        assert operation.get("summary")
        assert operation.get("description")
        assert operation.get("operationId")
        operation_ids.append(operation["operationId"])
    assert len(operation_ids) == len(set(operation_ids))


def test_protected_endpoints_declare_security_and_public_ones_do_not(spec: dict) -> None:
    schemes = spec["components"]["securitySchemes"]
    assert any("oauth2" in name.lower() or "bearer" in name.lower() for name in schemes)
    for method, path, operation in _operations(spec):
        if (method, path) in PUBLIC_PATHS:
            assert not operation.get("security"), f"{method} {path} must be public"
        else:
            assert operation.get("security"), f"{method} {path} must be protected"
            assert "401" in operation["responses"]


def test_error_responses_use_the_shared_error_schema(spec: dict) -> None:
    assert "ErrorResponse" in spec["components"]["schemas"]
    for method, path, operation in _operations(spec):
        responses = operation["responses"]
        if (method, path) in PUBLIC_PATHS and path not in {"/auth/login", "/auth/register"}:
            assert "401" not in responses
        for code in ("401", "403", "404", "409", "422"):
            if code in responses:
                content = responses[code].get("content", {})
                schema = content.get("application/json", {}).get("schema", {})
                assert schema.get("$ref") == "#/components/schemas/ErrorResponse", (
                    f"{method} {path} {code}"
                )


def test_required_error_codes_are_documented(spec: dict) -> None:
    login = spec["paths"]["/auth/login"]["post"]["responses"]
    assert {"200", "401", "422", "429"} <= set(login)
    register = spec["paths"]["/auth/register"]["post"]["responses"]
    assert {"201", "409", "422"} <= set(register)
    payment = spec["paths"]["/payments"]["post"]["responses"]
    assert {"201", "401", "403", "404", "409", "422"} <= set(payment)
    inquiry = spec["paths"]["/inquiries"]["post"]["responses"]
    assert "502" in inquiry


def test_no_schema_exposes_password_hashes_or_password_in_responses(spec: dict) -> None:
    for name, schema in spec["components"]["schemas"].items():
        properties = schema.get("properties", {})
        assert "password_hash" not in properties, name
        if name not in {"RegisterRequest", "LoginRequest"}:
            assert "password" not in properties, name


def test_request_models_document_constraints_examples_and_idempotency_header(
    spec: dict,
) -> None:
    register = spec["components"]["schemas"]["RegisterRequest"]
    assert register["properties"]["password"]["minLength"] >= 8
    assert register["properties"]["mobile"]["pattern"].startswith("^01")
    assert register["examples"]

    payment_params = spec["paths"]["/payments"]["post"]["parameters"]
    idempotency = next(param for param in payment_params if param["name"] == "Idempotency-Key")
    assert idempotency["in"] == "header"
    assert idempotency["description"]
    assert idempotency.get("examples") or idempotency["schema"].get("examples")


def _resolve_example(instance: dict, schema_name: str, schemas: dict) -> None:
    document = {
        "$ref": f"#/$defs/{schema_name}",
        "$defs": {
            name: json.loads(json.dumps(schema).replace("#/components/schemas/", "#/$defs/"))
            for name, schema in schemas.items()
        },
    }
    jsonschema.validate(instance=instance, schema=document)


def test_schema_examples_validate_against_their_models(spec: dict) -> None:
    schemas = spec["components"]["schemas"]
    checked = 0
    for name, schema in schemas.items():
        for example in schema.get("examples", []):
            _resolve_example(example, name, schemas)
            checked += 1
        for property_schema in schema.get("properties", {}).values():
            for example in property_schema.get("examples", []):
                jsonschema.validate(example, property_schema)
                checked += 1
    assert checked > 20


def test_docs_can_be_disabled_by_env(monkeypatch: pytest.MonkeyPatch, config: Config) -> None:
    assert api_docs.docs_enabled(config) is True
    monkeypatch.setenv("PAYLINK_DOCS_ENABLED", "false")
    assert api_docs.docs_enabled(config) is False


def test_docs_urls_come_from_config(config: Config) -> None:
    settings = api_docs.docs_settings(config)
    assert settings["swagger_url"] == "/docs"
    assert settings["redoc_url"] == "/redoc"
    assert settings["openapi_url"] == "/openapi.json"
    assert settings["export_path"] == "docs/openapi.json"


def test_internal_callback_is_clearly_marked(spec: dict) -> None:
    callback = spec["paths"]["/billers/{biller_key}/callbacks"]["post"]
    text = f"{callback['summary']} {callback['description']}".lower()
    assert "internal" in text
