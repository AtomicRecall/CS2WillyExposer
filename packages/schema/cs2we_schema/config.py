"""Central configuration, loaded from environment / .env.

Every service imports settings from here so there is one source of truth for
the database URL, Faceit key, and data directory.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Faceit
    faceit_api_key: str = ""

    # Database (SQLAlchemy URL, psycopg v3 driver)
    database_url: str = "postgresql+psycopg://cs2we:cs2we@localhost:5432/cs2we"

    # Storage for raw demos + parsed artifacts
    data_dir: Path = Path("./data")

    # Web / bot wiring
    web_base_url: str = "http://localhost:3000"
    discord_bot_token: str = ""

    @property
    def demos_dir(self) -> Path:
        return self.data_dir / "demos"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
