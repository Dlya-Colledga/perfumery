"""Configuration comes from environment variables, never committed secrets."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./elixir.db"
    media_root: Path = Path("data/media")
    media_url: str = "/media"
    backup_root: Path = Path("data/backups")
    environment: Literal["development", "test", "production"] = "development"
    secure_cookies: bool = False
    session_hours: int = 168
    session_secret: str = ""  # Production deployment must set this.
    debug: bool = False

    @model_validator(mode="after")
    def validate_storage_roots(self):
        media = self.media_root.resolve()
        backups = self.backup_root.resolve()
        if backups.is_relative_to(media) or media.is_relative_to(backups):
            raise ValueError("MEDIA_ROOT and BACKUP_ROOT must be separate directories")
        database = make_url(self.database_url)
        if database.get_backend_name() == "sqlite" and database.database not in (None, ":memory:"):
            if Path(database.database).resolve().is_relative_to(media):
                raise ValueError("SQLite database must be outside MEDIA_ROOT")
        return self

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
