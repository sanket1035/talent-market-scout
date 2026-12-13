"""Secret-safe structured logging configuration."""

from __future__ import annotations

import logging
import os
import re
from typing import Iterable


_KEY_PATTERNS = (
    re.compile(r"AIza[0-9A-Za-z\-_]{20,}"),
    re.compile(r"AQ\.[0-9A-Za-z\-_]{16,}"),
    re.compile(r"(?i)(api[_-]?key|token|secret|password)\s*[:=]\s*['\"]?([A-Za-z0-9\-_\.]{8,})['\"]?"),
)


def redact_secrets(text: str, extra_secrets: Iterable[str] = ()) -> str:
    """Redact API keys and known secret values from arbitrary text."""
    if not text:
        return text
    masked = text
    for secret in extra_secrets:
        if secret and len(secret) >= 6:
            masked = masked.replace(secret, "***REDACTED***")
    for env_name in ("GOOGLE_API_KEY", "ADZUNA_APP_ID", "ADZUNA_APP_KEY"):
        val = (os.getenv(env_name) or "").strip()
        if val and len(val) >= 6:
            masked = masked.replace(val, "***REDACTED***")
    for pattern in _KEY_PATTERNS:
        if pattern.groups >= 2:
            masked = pattern.sub(lambda m: f"{m.group(1)}=***REDACTED***", masked)
        else:
            masked = pattern.sub("***REDACTED***", masked)
    return masked


class SecretRedactingFilter(logging.Filter):
    """Logging filter that strips sensitive tokens before records are emitted."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_secrets(record.msg)
        if record.args:
            if isinstance(record.args, tuple):
                record.args = tuple(
                    redact_secrets(a) if isinstance(a, str) else a for a in record.args
                )
            elif isinstance(record.args, dict):
                record.args = {
                    k: redact_secrets(v) if isinstance(v, str) else v
                    for k, v in record.args.items()
                }
        return True


def configure_logging(level: str = "INFO") -> logging.Logger:
    """Configure application-wide safe logging."""
    logger = logging.getLogger("talent_market_scout")
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    if not logger.handlers:
        handler = logging.StreamHandler()
        formatter = logging.Formatter(
            fmt="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%SZ",
        )
        handler.setFormatter(formatter)
        handler.addFilter(SecretRedactingFilter())
        logger.addHandler(handler)
    logger.propagate = False
    return logger
