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
