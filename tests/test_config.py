"""Tests for configuration validation and secret redaction."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.config import ConfigurationError, load_settings
from app.logging_config import redact_secrets


def test_missing_google_api_key_raises_clear_error(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    empty_env = tmp_path / ".env"
    empty_env.write_text("", encoding="utf-8")
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.setenv("GOOGLE_MODEL", "gemini-3.5-flash-lite")

    with pytest.raises(ConfigurationError, match="GOOGLE_API_KEY"):
        load_settings(require_google_api_key=True, dotenv_path=str(empty_env))


def test_placeholder_google_api_key_rejected(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    empty_env = tmp_path / ".env"
    empty_env.write_text("", encoding="utf-8")
    monkeypatch.setenv("GOOGLE_API_KEY", "your_gemini_api_key_here")

    with pytest.raises(ConfigurationError, match="GOOGLE_API_KEY"):
        load_settings(require_google_api_key=True, dotenv_path=str(empty_env))


def test_settings_and_logs_never_expose_api_keys(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    secret_val = "AIzaSyTestSecretKeyValue1234567890"
    empty_env = tmp_path / ".env"
    empty_env.write_text("", encoding="utf-8")
    monkeypatch.setenv("GOOGLE_API_KEY", secret_val)
    monkeypatch.setenv("GOOGLE_MODEL", "gemini-3.5-flash-lite")

    settings = load_settings(require_google_api_key=True, dotenv_path=str(empty_env))
    assert secret_val not in str(settings)
    assert secret_val not in repr(settings)
    assert "***REDACTED***" in str(settings)

    redacted = redact_secrets(f"Request failed with key={secret_val}")
    assert secret_val not in redacted
    assert "***REDACTED***" in redacted


def test_gitignore_excludes_env_and_pdfs() -> None:
    gitignore = Path("e:/talent-market-scout/.gitignore").read_text(encoding="utf-8")
    lines = {line.strip() for line in gitignore.splitlines() if line.strip()}
    assert ".env" in lines
    assert "*.pdf" in lines
