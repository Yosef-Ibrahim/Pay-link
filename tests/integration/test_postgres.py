from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import URL

from paylink import database, main

client = TestClient(main.app)

EXPECTED_SCHEMA_TABLES = {
    "agents",
    "audit_records",
    "biller_services",
    "billers",
    "customers",
    "event_deliveries",
    "event_outbox",
    "fee_rules",
    "funding_sources",
    "funding_transactions",
    "idempotency_records",
    "ledger_entries",
    "notifications",
    "payment_attempts",
    "payments",
    "reconciliation_items",
    "reconciliation_watches",
    "refund_requests",
    "required_inputs",
    "settlement_runs",
    "wallets",
}


def _alembic_config() -> Config:
    repository_root = Path(__file__).resolve().parents[2]
    config = Config(str(repository_root / "alembic.ini"))
    config.set_main_option("script_location", str(repository_root / "migrations"))
    return config


def _head_revision() -> str:
    """The head the migrations actually declare, so a new revision cannot strand this test."""
    head = ScriptDirectory.from_config(_alembic_config()).get_current_head()
    assert head is not None
    return head


def test_postgres_connection_executes_query_and_closes_connection(postgres_engine) -> None:
    with postgres_engine.connect() as connection:
        database_name, server_version = connection.execute(
            text("SELECT current_database(), version()")
        ).one()

    assert database_name == "paylink_test"
    assert "PostgreSQL" in server_version
    assert postgres_engine.pool.checkedout() == 0


def test_alembic_upgrade_history_and_current_on_postgres(postgres_engine) -> None:
    config = _alembic_config()
    command.upgrade(config, "head")
    command.history(config)
    command.current(config)

    with postgres_engine.connect() as connection:
        assert (
            connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == _head_revision()
        )


def test_alembic_downgrade_and_reupgrade_on_disposable_postgres(postgres_engine) -> None:
    config = _alembic_config()
    command.upgrade(config, "head")

    assert set(inspect(postgres_engine).get_table_names()) == EXPECTED_SCHEMA_TABLES | {
        "alembic_version"
    }

    command.downgrade(config, "base")
    with postgres_engine.connect() as connection:
        assert (
            connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one_or_none()
            is None
        )

    command.upgrade(config, "head")
    with postgres_engine.connect() as connection:
        assert (
            connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == _head_revision()
        )


def test_readiness_uses_configured_postgres_and_returns_healthy(postgres_test_url) -> None:
    assert database.engine.url == postgres_test_url

    assert client.get("/health").status_code == 200
    response = client.get("/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready", "database": "ok"}


@pytest.mark.parametrize(
    "failure_case",
    ["invalid_user", "invalid_hostname", "unavailable_port"],
)
def test_readiness_reports_connection_failures_and_recovers(
    failure_case: str, postgres_test_url: URL, postgres_engine, monkeypatch
) -> None:
    if failure_case == "invalid_user":
        failure_url = postgres_test_url.set(username=f"invalid_{uuid4().hex}")
    elif failure_case == "invalid_hostname":
        failure_url = postgres_test_url.set(host="paylink-postgres.invalid")
    else:
        failure_url = postgres_test_url.set(host="127.0.0.1", port=1)

    failed_engine = create_engine(
        failure_url,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 2},
    )

    try:
        monkeypatch.setattr(database, "engine", failed_engine)
        failed_response = client.get("/ready")

        assert failed_response.status_code == 503
        assert failed_response.json() == {"detail": "Database is unavailable"}
        assert "password" not in failed_response.text.lower()
        assert "paylink-postgres.invalid" not in failed_response.text

        monkeypatch.setattr(database, "engine", postgres_engine)
        recovered_response = client.get("/ready")

        assert recovered_response.status_code == 200
        assert recovered_response.json() == {"status": "ready", "database": "ok"}
    finally:
        failed_engine.dispose()
