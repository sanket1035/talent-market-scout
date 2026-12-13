"""Optional future Adzuna provider adapter stub."""

from __future__ import annotations

from typing import Optional

from app.providers.base import ProviderNotConfiguredError
from app.schemas.hiring import WorkMode
from app.schemas.jobs import ProviderSearchResult


class AdzunaProvider:
    """Adapter boundary for future Adzuna API integration (not required to run)."""

    name = "adzuna"
    scope_description = (
        "Adzuna country-level job search API (requires ADZUNA_APP_ID and ADZUNA_APP_KEY; "
        "optional future integration)."
    )

    def __init__(self, app_id: Optional[str] = None, app_key: Optional[str] = None) -> None:
        self.app_id = (app_id or "").strip() or None
        self.app_key = (app_key or "").strip() or None

    def is_configured(self) -> bool:
        return bool(self.app_id and self.app_key)

    def search_jobs(
        self,
        query: str,
        location: str,
        *,
        page: int = 1,
        page_size: int = 50,
        work_mode: WorkMode = "any",
    ) -> ProviderSearchResult:
        """Raise ProviderNotConfiguredError unless credentials are supplied."""
        if not self.is_configured():
            raise ProviderNotConfiguredError(
                "Adzuna provider is not configured (missing ADZUNA_APP_ID / ADZUNA_APP_KEY). "
                "Using configured live providers instead."
            )
        raise ProviderNotConfiguredError(
            "Adzuna live adapter is reserved as a future integration boundary in this assessment."
        )
