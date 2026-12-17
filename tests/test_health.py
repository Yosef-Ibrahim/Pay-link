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


def test_openapi_documents_every_route() -> None:
    response = client.get("/openapi.json")

    assert response.status_code == 200
    paths = response.json()["paths"]
    assert set(paths) == {
        "/health",
        "/ready",
        "/billers",
        "/billers/{adapter_key}",
        "/billers/{biller_key}/callbacks",
        "/admin/billers",
        "/admin/billers/{adapter_key}",
        "/admin/billers/{adapter_key}/services",
        "/admin/services/{service_id}",
        "/admin/customers/{customer_id}/block",
        "/admin/agents",
        "/admin/agents/{agent_id}",
        "/admin/config",
        "/admin/config/fees",
        "/admin/config/limits",
        "/auth/login",
        "/auth/me",
        "/customers",
        "/customers/{customer_id}",
        "/customers/{customer_id}/verification",
        "/wallets",
        "/wallets/{wallet_id}",
        "/wallets/{wallet_id}/top-ups",
        "/wallets/{wallet_id}/ledger",
        "/wallets/{wallet_id}/funding-sources",
        "/funding-sources",
        "/funding-sources/{source_id}",
        "/funding-sources/{source_id}/ledger",
        "/inquiries",
        "/payments",
        "/payments/{reference}",
        "/payments/{reference}/history",
        "/payments/{reference}/refund-requests",
        "/admin/refund-requests/{request_id}/review",
        "/admin/reports/daily",
        # Read-only routes behind the operations dashboard (frontend/).
        "/admin/payments",
        "/admin/wallets",
        "/admin/funding-sources",
        "/admin/funding/reconciliation",
        "/admin/billers",
        "/admin/database/tables",
        "/admin/database/tables/{table_name}",
        "/admin/notifications",
        "/admin/notifications/{notification_id}",
        "/admin/notifications/templates",
        "/admin/notifications/templates/{key}",
        "/admin/config/runtime",
        "/admin/reconciliation/runs",
        "/admin/reconciliation/runs/{run_id}",
        # Customers screen and the CSV import of companies.
        "/admin/customers",
        "/admin/customers/{customer_id}",
        "/admin/customers/{customer_id}/verification",
        "/admin/customers/{customer_id}/wallets",
        "/admin/billers/import",
        "/admin/billers/adapters",
        "/admin/billers/import/preview",
        "/admin/billers/export.csv",
    }
    operations = sum(len(operations) for operations in paths.values())
    assert operations >= 30


def test_swagger_ui_is_available() -> None:
    response = client.get("/docs")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "PayLink API" in response.text


def test_unknown_route_returns_not_found() -> None:
    response = client.get("/not-found")

    assert response.status_code == 404
    assert response.json() == {"detail": "Not Found"}
