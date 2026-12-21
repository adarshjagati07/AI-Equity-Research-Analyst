"""Typed settings, read from environment variables or a local .env file."""

from functools import lru_cache
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # .env is shared with Docker Compose, so names this class doesn't know are ignored.
    # Pydantic prints rejected input by default, which could put a password in the logs.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    app_env: Literal["local", "ci", "production"] = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    # Optional here so /health runs without a database; get_engine() fails clearly without it.
    database_url: SecretStr | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()
