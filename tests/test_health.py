from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from paylink import main

client = TestClient(main.app)


def test_health_reports_application_is_running() -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readiness_reports_database_is_ready(monkeypatch) -> None:
    monkeypatch.setattr(main, "check_database", lambda: None)

    response = client.get("/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready", "database": "ok"}


def test_readiness_returns_service_unavailable_when_database_fails(monkeypatch) -> None:
    def fail_database_check() -> None:
        raise SQLAlchemyError("database unavailable")

    monkeypatch.setattr(main, "check_database", fail_database_check)

    response = client.get("/ready")

    assert response.status_code == 503
    assert response.json() == {"detail": "Database is unavailable"}


def test_openapi_documents_health_and_biller_catalog_routes() -> None:
    response = client.get("/openapi.json")

    assert response.status_code == 200
    assert set(response.json()["paths"]) == {
        "/health",
        "/ready",
        "/billers",
        "/billers/{adapter_key}",
        "/admin/billers",
        "/admin/billers/{adapter_key}",
        "/admin/billers/{adapter_key}/services",
        "/admin/services/{service_id}",
    }


def test_swagger_ui_is_available() -> None:
    response = client.get("/docs")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "PayLink API" in response.text


def test_unknown_route_returns_not_found() -> None:
    response = client.get("/not-found")

    assert response.status_code == 404
    assert response.json() == {"detail": "Not Found"}
