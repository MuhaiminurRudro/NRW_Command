"""Runtime settings, read from environment variables (no secrets in code)."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.timeutil import parse_utc

DEFAULT_AS_OF = "2025-12-01T18:30:00Z"
KNOWN_FAULTS = {"temporal", "hydraulic", "reports", "impact", "ranker", "db"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(case_sensitive=False, extra="ignore", protected_namespaces=("settings_",))

    data_dir: Path = Path("/data")
    db_path: Path = Path("/var/lib/nrw/nrw.db")
    model_dir: Path = Path("/var/lib/nrw/models")
    as_of: str = DEFAULT_AS_OF
    admin_token: str = ""
    seed_on_start: bool = True
    faults: str = ""
    log_level: str = "INFO"

    @field_validator("as_of")
    @classmethod
    def _valid_as_of(cls, value: str) -> str:
        parse_utc(value)  # raises ValueError on a bad timestamp
        return value

    @field_validator("faults")
    @classmethod
    def _valid_faults(cls, value: str) -> str:
        unknown = {f for f in _split(value) if f not in KNOWN_FAULTS}
        if unknown:
            raise ValueError(f"unknown FAULTS {sorted(unknown)}; allowed {sorted(KNOWN_FAULTS)}")
        return value

    @property
    def fault_set(self) -> set[str]:
        return set(_split(self.faults))

    @property
    def admin_enabled(self) -> bool:
        return bool(self.admin_token)


def _split(value: str) -> list[str]:
    return [part.strip().lower() for part in value.split(",") if part.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
