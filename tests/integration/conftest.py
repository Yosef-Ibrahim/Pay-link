import os
from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.engine import URL, make_url
from sqlalchemy.engine.base import Engine


@pytest.fixture(scope="session")
def postgres_test_url() -> URL:
    test_database_url = os.getenv("TEST_DATABASE_URL")
    if not test_database_url:
        pytest.skip("Set TEST_DATABASE_URL to run PostgreSQL integration tests.")

    url = make_url(test_database_url)
    if url.drivername != "postgresql+psycopg":
        pytest.fail("TEST_DATABASE_URL must use the postgresql+psycopg driver.")
    if url.database != "paylink_test":
        pytest.fail("Integration tests may only target the dedicated paylink_test database.")
    if url.host not in {"localhost", "127.0.0.1", "::1"}:
        pytest.fail("Integration tests may only connect to a local PostgreSQL host.")
    if os.getenv("DATABASE_URL") != test_database_url:
        pytest.fail("DATABASE_URL must exactly match TEST_DATABASE_URL for integration tests.")

    return url


@pytest.fixture(scope="session")
def postgres_engine(postgres_test_url: URL) -> Iterator[Engine]:
    engine = create_engine(
        postgres_test_url,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 2},
    )
    try:
        yield engine
    finally:
        engine.dispose()
