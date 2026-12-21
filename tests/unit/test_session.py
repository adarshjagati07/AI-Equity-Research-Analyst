from collections.abc import Iterator

import pytest

from app.core.config import Settings
from app.db import session


@pytest.fixture(autouse=True)
def fresh_engine() -> Iterator[None]:
    session.get_engine.cache_clear()
    yield
    session.get_engine.cache_clear()


def _use_url(monkeypatch: pytest.MonkeyPatch, url: str | None) -> None:
    monkeypatch.setattr(session, "get_settings", lambda: Settings(_env_file=None, database_url=url))


def test_missing_url_fails_only_when_the_engine_is_used(monkeypatch: pytest.MonkeyPatch) -> None:
    _use_url(monkeypatch, None)

    with pytest.raises(RuntimeError, match="DATABASE_URL is not set"):
        session.get_engine()


def test_engine_uses_psycopg_3_and_does_not_connect(monkeypatch: pytest.MonkeyPatch) -> None:
    _use_url(monkeypatch, "postgresql://user:hunter2@no-such-host/db")

    engine = session.get_engine()

    assert engine.driver == "psycopg"
    assert "hunter2" not in repr(engine)
