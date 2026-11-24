from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import URL


def test_baseline_migration_upgrades_and_downgrades_temporary_database(
    tmp_path: Path, monkeypatch
) -> None:
    database_path = tmp_path / "migration-test.sqlite"
    repository_root = Path(__file__).resolve().parents[1]
    config = Config(str(repository_root / "alembic.ini"))
    config.set_main_option("script_location", str(repository_root / "migrations"))
    config.set_main_option(
        "sqlalchemy.url",
        str(URL.create("sqlite", database=str(database_path))).replace("%", "%%"),
    )
    monkeypatch.delenv("DATABASE_URL", raising=False)

    command.upgrade(config, "head")
    engine = create_engine(URL.create("sqlite", database=str(database_path)))
    try:
        inspector = inspect(engine)
        assert "alembic_version" in inspector.get_table_names()
        with engine.connect() as connection:
            assert (
                connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one()
                == "0001_phase1"
            )

        command.downgrade(config, "base")
        with engine.connect() as connection:
            assert (
                connection.exec_driver_sql(
                    "SELECT version_num FROM alembic_version"
                ).scalar_one_or_none()
                is None
            )

        command.upgrade(config, "head")
        with engine.connect() as connection:
            assert (
                connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one()
                == "0001_phase1"
            )
    finally:
        engine.dispose()
