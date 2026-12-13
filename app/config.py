"""Application configuration and secret-safe settings management."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Optional

from dotenv import load_dotenv


class ConfigurationError(ValueError):
    """Raised when required application configuration is missing or invalid."""


def _parse_bool(value: Optional[str], default: bool = False) -> bool:
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_int(value: Optional[str], default: int, name: str, min_val: int = 1, max_val: int = 1000) -> int:
    if value is None or value.strip() == "":
        return default
    try:
        parsed = int(value.strip())
    except ValueError as exc:
        raise ConfigurationError(f"Environment variable {name} must be an integer.") from exc
    if parsed < min_val or parsed > max_val:
        raise ConfigurationError(f"Environment variable {name} must be between {min_val} and {max_val}.")
    return parsed


@dataclass(frozen=True)
class Settings:
    """Validated runtime settings with secret-redacting representation."""

    google_api_key: str = field(repr=False)
    google_model: str = "gemini-3.5-flash-lite"
    app_env: str = "development"
    log_level: str = "INFO"
    enable_remotive: bool = False
    arbeitnow_base_url: str = "https://www.arbeitnow.com/api/job-board-api"
    arbeitnow_timeout_seconds: int = 15
    arbeitnow_max_pages: int = 3
    remotive_base_url: str = "https://remotive.com/api/remote-jobs"
    adzuna_app_id: Optional[str] = field(default=None, repr=False)
    adzuna_app_key: Optional[str] = field(default=None, repr=False)
    max_broadening_retries: int = 2
    max_tool_cycles: int = 6
    batch_size: int = 200

    def __str__(self) -> str:
        return (
            f"Settings(google_model={self.google_model!r}, app_env={self.app_env!r}, "
            f"log_level={self.log_level!r}, enable_remotive={self.enable_remotive}, "
            f"google_api_key='***REDACTED***')"
        )

    @property
    def has_adzuna_credentials(self) -> bool:
        return bool(self.adzuna_app_id and self.adzuna_app_key)


def load_settings(*, require_google_api_key: bool = True, dotenv_path: Optional[str] = None) -> Settings:
    """Load and validate application settings from environment variables."""
    load_dotenv(dotenv_path=dotenv_path, override=False)

    api_key = (os.getenv("GOOGLE_API_KEY") or "").strip()
    if require_google_api_key and (not api_key or api_key.startswith("your_")):
        raise ConfigurationError(
            "GOOGLE_API_KEY is missing or uses a placeholder value. "
            "Set a valid Gemini API key in .env or environment variables."
        )

    model = (os.getenv("GOOGLE_MODEL") or "gemini-3.5-flash-lite").strip()
    if not model or model.startswith("your_"):
        raise ConfigurationError(
            "GOOGLE_MODEL is missing or uses a placeholder value. "
            "Set a valid Gemini model name (e.g. gemini-3.5-flash-lite)."
        )

    app_env = (os.getenv("APP_ENV") or "development").strip()
    log_level = (os.getenv("LOG_LEVEL") or "INFO").strip().upper()
    valid_levels = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
    if log_level not in valid_levels:
        raise ConfigurationError(f"LOG_LEVEL must be one of {sorted(valid_levels)}.")

    return Settings(
        google_api_key=api_key,
        google_model=model,
        app_env=app_env,
        log_level=log_level,
        enable_remotive=_parse_bool(os.getenv("ENABLE_REMOTIVE"), default=False),
        arbeitnow_timeout_seconds=_parse_int(
            os.getenv("ARBEITNOW_TIMEOUT_SECONDS"), default=15, name="ARBEITNOW_TIMEOUT_SECONDS", min_val=1, max_val=120
        ),
        arbeitnow_max_pages=_parse_int(
            os.getenv("ARBEITNOW_MAX_PAGES"), default=3, name="ARBEITNOW_MAX_PAGES", min_val=1, max_val=20
        ),
        adzuna_app_id=(os.getenv("ADZUNA_APP_ID") or "").strip() or None,
        adzuna_app_key=(os.getenv("ADZUNA_APP_KEY") or "").strip() or None,
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached validated settings."""
    return load_settings(require_google_api_key=True)
