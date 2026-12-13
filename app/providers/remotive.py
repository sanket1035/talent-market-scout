"""Optional Remotive remote-only job-board provider adapter."""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import requests

from app.providers.base import (
    ProviderInvalidResponseError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from app.schemas.hiring import WorkMode
from app.schemas.jobs import JobPosting, ProviderSearchResult

logger = logging.getLogger("talent_market_scout.providers.remotive")


def _parse_iso_datetime(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


class RemotiveProvider:
    """Optional remote-only provider using https://remotive.com/api/remote-jobs."""

    name = "remotive"
    scope_description = (
        "Remote-only job board (24-hour delayed public API); postings are remote and "
        "should not be treated as local on-site city coverage."
    )

    def __init__(
        self,
        *,
        base_url: str = "https://remotive.com/api/remote-jobs",
        timeout_seconds: int = 15,
        max_retries: int = 1,
        session: Optional[requests.Session] = None,
    ) -> None:
        self.base_url = base_url
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.session = session or requests.Session()

    def search_jobs(
        self,
        query: str,
        location: str,
        *,
        page: int = 1,
        page_size: int = 50,
        work_mode: WorkMode = "any",
    ) -> ProviderSearchResult:
        """Fetch remote postings from Remotive for remote-compatible requests."""
        if work_mode == "onsite":
            return ProviderSearchResult(
                provider=self.name,
                postings=[],
                total_fetched=0,
                pages_fetched=0,
                has_more=False,
                warnings=["Remotive skipped because work_mode is 'onsite' (Remotive is remote-only)."],
                scope_note=self.scope_description,
            )

        safe_limit = max(1, min(page_size, 100))
        params = {"search": query, "limit": safe_limit}

        for attempt in range(self.max_retries + 1):
            try:
                response = self.session.get(
                    self.base_url,
                    params=params,
                    timeout=(min(5.0, float(self.timeout_seconds)), float(self.timeout_seconds)),
                    headers={"Accept": "application/json", "User-Agent": "TalentMarketScout/0.1"},
                )
            except requests.Timeout as exc:
                if attempt < self.max_retries:
                    time.sleep(0.3)
                    continue
                raise ProviderTimeoutError(f"Remotive request timed out after {self.timeout_seconds}s.") from exc
            except requests.RequestException as exc:
                raise ProviderUnavailableError(f"Remotive network error: {type(exc).__name__}") from exc

            if response.status_code == 429:
                raise ProviderRateLimitError("Remotive API rate limit (HTTP 429) exceeded.")
            if response.status_code >= 500:
                raise ProviderUnavailableError(f"Remotive server error (HTTP {response.status_code}).")
            if response.status_code < 200 or response.status_code >= 300:
                raise ProviderUnavailableError(f"Remotive unexpected HTTP status {response.status_code}.")

            try:
                payload = response.json()
            except ValueError as exc:
                raise ProviderInvalidResponseError("Remotive returned invalid JSON.") from exc

            if not isinstance(payload, dict) or "jobs" not in payload or not isinstance(payload["jobs"], list):
                raise ProviderInvalidResponseError("Remotive response JSON missing 'jobs' list.")

            fetched_at = datetime.now(timezone.utc)
            postings: List[JobPosting] = []
            for item in payload["jobs"][:safe_limit]:
                if not isinstance(item, dict):
                    continue
                title = str(item.get("title") or "").strip()
                if not title:
                    continue
                raw_salary = str(item.get("salary") or "").strip()
                tags = [str(t).strip() for t in (item.get("tags") or []) if str(t).strip()]
                cat = str(item.get("category") or "").strip()
                if cat and cat not in tags:
                    tags.append(cat)

                postings.append(
                    JobPosting(
                        provider=self.name,
                        provider_job_id=str(item.get("id")) if item.get("id") is not None else None,
                        title=title,
                        company=str(item.get("company_name") or "").strip() or None,
                        location=str(item.get("candidate_required_location") or "").strip() or "Remote",
                        location_scope="remote",
                        description=str(item.get("description") or ""),
                        tags=tags,
                        posted_at=_parse_iso_datetime(item.get("publication_date")),
                        employment_type=str(item.get("job_type") or "").strip() or None,
                        remote=True,
                        source_url=str(item.get("url") or "").strip() or None,
                        fetched_at=fetched_at,
                        raw_metadata={"raw_salary": raw_salary} if raw_salary else {},
                    )
                )

            logger.info("Remotive search completed | query=%r count=%d", query, len(postings))
            return ProviderSearchResult(
                provider=self.name,
                postings=postings,
                total_fetched=len(postings),
                pages_fetched=1,
                has_more=False,
                warnings=[],
                scope_note=self.scope_description,
            )

        raise ProviderUnavailableError("Remotive request failed.")
