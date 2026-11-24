import os

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase


def _require_database_url() -> str:
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise RuntimeError("DATABASE_URL must be set before starting PayLink.")
    return database_url


DATABASE_URL = _require_database_url()
engine = create_engine(DATABASE_URL, pool_pre_ping=True)


class Base(DeclarativeBase):
    pass


def check_database() -> None:
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
