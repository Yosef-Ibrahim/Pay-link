from unittest.mock import Mock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError

from paylink import database


def test_check_database_executes_query_with_configured_engine(monkeypatch) -> None:
    engine = create_engine("sqlite:///:memory:")
    monkeypatch.setattr(database, "engine", engine)

    try:
        database.check_database()
    finally:
        engine.dispose()


def test_check_database_surfaces_connection_errors(monkeypatch) -> None:
    engine = Mock()
    engine.connect.side_effect = SQLAlchemyError("connection failed")
    monkeypatch.setattr(database, "engine", engine)

    with pytest.raises(SQLAlchemyError, match="connection failed"):
        database.check_database()


def test_database_url_is_required(monkeypatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)

    with pytest.raises(RuntimeError, match="DATABASE_URL must be set"):
        database._require_database_url()
