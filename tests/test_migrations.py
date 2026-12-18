from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import URL

EXPECTED_SCHEMA_TABLES = {
    "agents",
    "audit_records",
    "biller_services",
    "billers",
    "customers",
    "event_deliveries",
    "event_outbox",
    "fee_rules",
    "idempotency_records",
    "ledger_entries",
    "login_attempts",
    "notifications",
    "payment_attempts",
    "payments",
    "reconciliation_items",
    "reconciliation_watches",
    "refund_requests",
    "required_inputs",
    "settlement_runs",
    "users",
    "wallets",
}


def test_phase2_migration_upgrades_and_downgrades_temporary_database(
    tmp_path: Path, monkeypatch
) -> None:
    database_path = tmp_path / "migration-test.sqlite"
    repository_root = Path(__file__).resolve().parents[1]
    config = Config(str(repository_root / "alembic.ini"))
    config.set_main_option("script_location", str(repository_root / "migrations"))
    database_url = URL.create("sqlite", database=str(database_path))
    config.set_main_option(
        "sqlalchemy.url",
        str(database_url).replace("%", "%%"),
    )
    monkeypatch.setenv("DATABASE_URL", str(database_url))

    command.upgrade(config, "head")
    engine = create_engine(URL.create("sqlite", database=str(database_path)))
    try:
        inspector = inspect(engine)
        assert set(inspector.get_table_names()) == EXPECTED_SCHEMA_TABLES | {"alembic_version"}
        assert {
            (foreign_key["constrained_columns"][0], foreign_key["referred_table"])
            for foreign_key in inspector.get_foreign_keys("biller_services")
        } == {("biller_id", "billers")}
        amount_type = {
            column["name"]: column["type"] for column in inspector.get_columns("payments")
        }["amount"]
        assert amount_type.precision == 12
        assert amount_type.scale == 2
        payment_columns = {column["name"] for column in inspector.get_columns("payments")}
        assert {"biller_key", "biller_reference"} <= payment_columns
        assert "blocked_until" in {column["name"] for column in inspector.get_columns("customers")}
        assert "body" in {column["name"] for column in inspector.get_columns("notifications")}
        refund_columns = {column["name"] for column in inspector.get_columns("refund_requests")}
        assert {"requested_by_customer_id", "requested_by_agent_id", "amount"} <= refund_columns
        user_columns = {column["name"] for column in inspector.get_columns("users")}
        assert {"name_normalized", "mobile", "password_hash", "role"} <= user_columns
        with engine.connect() as connection:
            assert (
                connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one()
                == "0007_auth"
            )
            adapter_keys = {
                row[0]
                for row in connection.exec_driver_sql("SELECT adapter_key FROM billers").all()
            }
            assert {"electroco", "aquaco", "topupnet"} <= adapter_keys
            assert (
                connection.exec_driver_sql("SELECT COUNT(*) FROM biller_services").scalar_one() == 3
            )
            assert (
                connection.exec_driver_sql("SELECT COUNT(*) FROM required_inputs").scalar_one() == 3
            )

        command.downgrade(config, "base")
        assert set(inspect(engine).get_table_names()) == {"alembic_version"}
        with engine.connect() as connection:
            assert (
                connection.exec_driver_sql(
                    "SELECT version_num FROM alembic_version"
                ).scalar_one_or_none()
                is None
            )

        command.upgrade(config, "head")
        assert set(inspect(engine).get_table_names()) == EXPECTED_SCHEMA_TABLES | {
            "alembic_version"
        }
        with engine.connect() as connection:
            assert (
                connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one()
                == "0007_auth"
            )
    finally:
        engine.dispose()
