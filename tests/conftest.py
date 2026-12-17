import os

os.environ.setdefault("DATABASE_URL", "sqlite://")
os.environ.setdefault("PAYLINK_JWT_SECRET", "test-jwt-secret-for-the-unit-tests")
os.environ.setdefault("ELECTROCO_V2_SIGNING_SECRET", "test-electroco-signing-secret")
os.environ.setdefault("ELECTROCO_CALLBACK_SIGNING_SECRET", "test-electroco-callback-secret")
os.environ.setdefault("AQUACO_CALLBACK_SIGNING_SECRET", "test-aquaco-callback-secret")
os.environ.setdefault("TOPUPNET_CALLBACK_SIGNING_SECRET", "test-topupnet-callback-secret")

from collections.abc import Iterator  # noqa: E402
from pathlib import Path  # noqa: E402
from types import SimpleNamespace  # noqa: E402

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

import paylink.models  # noqa: E402,F401  (registers every table on Base.metadata)
from paylink import deps  # noqa: E402
from paylink.config import Config, clear_config_cache, load_config  # noqa: E402
from paylink.database import Base, get_db_session  # noqa: E402
from paylink.main import app  # noqa: E402

ADMIN_TOKEN = "test-admin-token"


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


@pytest.fixture
def console_api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[SimpleNamespace]:
    """The app with a private copy of config/ and an in-memory SQLite database.

    ``client`` talks to the real app, ``factory`` opens sessions on the same
    database, and ``config_dir`` holds the YAML files the routes rewrite.
    """
    source = Path(__file__).resolve().parents[1] / "config"
    target = tmp_path / "config"
    target.mkdir()
    for path in source.glob("*.yaml"):
        (target / path.name).write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setenv("PAYLINK_CONFIG_DIR", str(target))
    monkeypatch.setenv("PAYLINK_ADMIN_TOKEN", ADMIN_TOKEN)
    clear_config_cache()
    deps.reset_runtime()
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_session() -> Iterator[Session]:
        with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_session
    try:
        yield SimpleNamespace(client=TestClient(app), factory=factory, config_dir=target)
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
        clear_config_cache()
        deps.reset_runtime()
