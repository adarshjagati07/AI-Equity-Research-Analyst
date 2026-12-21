"""Tests use temporary databases on the DATABASE_URL server, never the database it names."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session

from app.db.session import get_engine


@contextmanager
def temporary_database() -> Iterator[Engine]:
    # CREATE DATABASE cannot run inside a transaction.
    server = get_engine().execution_options(isolation_level="AUTOCOMMIT")
    name = f"test_{uuid4().hex}"
    with server.connect() as connection:
        connection.execute(text(f"CREATE DATABASE {name}"))
    engine = create_engine(server.url.set(database=name))
    try:
        yield engine
    finally:
        engine.dispose()
        with server.connect() as connection:
            connection.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))


def alembic_config(engine: Engine) -> Config:
    config = Config(Path(__file__).parents[2] / "alembic.ini")
    config.attributes["engine"] = engine
    return config


@pytest.fixture(scope="session")
def migrated() -> Iterator[Engine]:
    with temporary_database() as engine:
        command.upgrade(alembic_config(engine), "head")
        yield engine


@pytest.fixture
def session(migrated: Engine) -> Iterator[Session]:
    """Rolled back after each test, so tests cannot see each other's rows."""
    with Session(migrated) as session:
        yield session
