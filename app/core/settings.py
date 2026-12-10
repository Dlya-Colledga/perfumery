"""Configuration comes from environment variables, never committed secrets."""

from functools import lru_cache
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./elixir.db"
    environment: Literal["development", "test", "production"] = "development"
    secure_cookies: bool = False
    session_hours: int = 168
    session_secret: str = ""  # Production deployment must set this.
    debug: bool = False

    @field_validator("environment", mode="before")
    @classmethod
    def normalize_environment(cls, value: str):
        return {
            "dev": "development",
            "development": "development",
            "test": "test",
            "testing": "test",
            "prod": "production",
            "production": "production",
        }.get(value.casefold(), value)


@lru_cache
def get_settings() -> Settings:
    return Settings()
