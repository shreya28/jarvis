"""Central configuration. Every setting comes from the environment (or the repo-root .env)."""

from __future__ import annotations

import os
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


def _find_env_file() -> Path | None:
    """The repo-root .env when running from a checkout; None inside a container (env vars only)."""
    override = os.environ.get("JARVIS_ENV_FILE")
    if override:
        return Path(override)
    for parent in Path(__file__).resolve().parents:
        if (parent / ".env.example").is_file() and (parent / "apps").is_dir():
            return parent / ".env"
    return None


ENV_FILE = _find_env_file()

__version__ = "0.1.0"


class Environment(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    env: Environment = Field(default=Environment.DEVELOPMENT, alias="JARVIS_ENV")
    log_level: str = Field(default="INFO", alias="JARVIS_LOG_LEVEL")
    log_json: bool = Field(default=True, alias="JARVIS_LOG_JSON")
    cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=list, alias="JARVIS_CORS_ORIGINS")
    enable_docs: bool | None = Field(default=None, alias="JARVIS_ENABLE_DOCS")

    secret_key: SecretStr = Field(alias="JARVIS_SECRET_KEY")
    allow_registration: bool = Field(default=False, alias="JARVIS_ALLOW_REGISTRATION")
    access_token_ttl_minutes: int = Field(default=15, ge=1, le=60, alias="JARVIS_ACCESS_TOKEN_TTL_MINUTES")
    refresh_token_ttl_days: int = Field(default=30, ge=1, le=90, alias="JARVIS_REFRESH_TOKEN_TTL_DAYS")

    database_url: SecretStr = Field(alias="JARVIS_DATABASE_URL")
    test_database_url: SecretStr | None = Field(default=None, alias="JARVIS_TEST_DATABASE_URL")
    redis_url: SecretStr = Field(alias="JARVIS_REDIS_URL")

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [o.strip() for o in value.split(",") if o.strip()]
        return value

    @model_validator(mode="after")
    def _guard(self) -> Settings:
        key = self.secret_key.get_secret_value()
        if len(key) < 32:
            raise ValueError("JARVIS_SECRET_KEY must be at least 32 characters")
        if self.env is Environment.PRODUCTION:
            if "*" in self.cors_origins:
                raise ValueError("Wildcard CORS origin is not allowed in production")
            if self.enable_docs:
                raise ValueError("API docs must be disabled in production")
        return self

    @property
    def docs_enabled(self) -> bool:
        if self.enable_docs is not None:
            return self.enable_docs
        return self.env is not Environment.PRODUCTION

    @property
    def is_production(self) -> bool:
        return self.env is Environment.PRODUCTION

    @property
    def effective_database_url(self) -> str:
        """The test environment always uses the separate test database."""
        if self.env is Environment.TEST:
            if self.test_database_url is None:
                raise ValueError("JARVIS_TEST_DATABASE_URL is required when JARVIS_ENV=test")
            return self.test_database_url.get_secret_value()
        return self.database_url.get_secret_value()


@lru_cache
def get_settings() -> Settings:
    return Settings()
