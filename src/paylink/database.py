import os

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg://paylink:paylink@localhost:5432/paylink",
)
engine = create_engine(DATABASE_URL, pool_pre_ping=True)


class Base(DeclarativeBase):
    pass


def check_database() -> None:
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
