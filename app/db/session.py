"""The database engine, created on first use so that importing the app needs no database."""

from functools import lru_cache

from sqlalchemy import Engine, create_engine

from app.core.config import get_settings


@lru_cache
def get_engine() -> Engine:
    url = get_settings().database_url
    if url is None:
        raise RuntimeError("DATABASE_URL is not set; see .env.example")
    # Neon suspends when idle, which leaves dead connections in the pool.
    return create_engine(url.get_secret_value(), pool_pre_ping=True)
