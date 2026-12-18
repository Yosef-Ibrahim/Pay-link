import os

os.environ.setdefault("DATABASE_URL", "sqlite://")
os.environ.setdefault("ELECTROCO_V2_SIGNING_SECRET", "test-electroco-signing-secret")
os.environ.setdefault("JWT_SECRET", "test-jwt-secret-0123456789abcdef")
os.environ.setdefault("ADMIN_NAME", "admin")
os.environ.setdefault("ADMIN_PASSWORD", "Admin#Pass123")
os.environ.setdefault("TOKEN_EXPIRY_MINUTES", "60")

from collections.abc import Iterator  # noqa: E402

import pytest  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

import paylink.models  # noqa: E402,F401  (registers every table on Base.metadata)
from paylink.config import Config, load_config  # noqa: E402
from paylink.database import Base  # noqa: E402


@pytest.fixture(scope="session")
def config() -> Config:
    return load_config()


@pytest.fixture
def session_factory() -> Iterator[sessionmaker[Session]]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    try:
        yield factory
    finally:
        engine.dispose()


@pytest.fixture
def session(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    with session_factory() as db_session:
        yield db_session
