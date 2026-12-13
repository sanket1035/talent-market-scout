"""Arbeitnow public job-board API provider adapter."""

from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import requests

from app.providers.base import (
    ProviderInvalidResponseError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from app.schemas.hiring import WorkMode
from app.schemas.jobs import JobPosting, ProviderSearchResult

logger = logging.getLogger("talent_market_scout.providers.arbeitnow")

_STOPWORDS = {
    "a",
    "an",
    "and",
    "at",
    "for",
    "in",
    "of",
    "on",
    "or",
    "the",
    "to",
    "with",
    "m/w/d",
    "f/m/d",
    "w/m/d",
    "h/f",
}


def _tokenize_query(query: str) -> List[str]:
    tokens = re.findall(r"[a-z0-9\+\#\.]+", query.lower())
    return [t for t in tokens if t not in _STOPWORDS and len(t) > 1]


def _matches_query(item: Dict[str, Any], query: str) -> bool:
    """Match query phrase or all significant tokens across title, tags, and description."""
    q_clean = " ".join(query.strip().lower().split())
    if not q_clean:
        return True

    title = str(item.get("title") or "").lower()
    tags = " ".join(str(t) for t in (item.get("tags") or [])).lower()
    desc = str(item.get("description") or "").lower()
    combined_header = f"{title} {tags}"

    if q_clean in combined_header:
        return True

    tokens = _tokenize_query(q_clean)
    if not tokens:
        return True

    # Require all significant tokens to appear in title+tags, or at least the main token in title+tags
    # and all tokens in title+tags+description.
    full_text = f"{combined_header} {desc}"
    if all(tok in combined_header for tok in tokens):
        return True
    if any(tok in combined_header for tok in tokens) and all(tok in full_text for tok in tokens):
        return True
    return False


def _parse_created_at(value: Any) -> Optional[datetime]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        if value <= 0:
            return None
        try:
            return datetime.fromtimestamp(float(value), tz=timezone.utc)
        except (OSError, OverflowError, ValueError):
            return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.isdigit():
            return _parse_created_at(int(text))
        try:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            return None
    return None


class ArbeitnowProvider:
    """Adapter for https://www.arbeitnow.com/api/job-board-api."""

    name = "arbeitnow"
    scope_description = (
        "Public job board API covering primarily European (especially Germany/DACH) "
        "and select remote roles; not comprehensive for non-European local markets."
    )

    def __init__(
        self,
        *,
        base_url: str = "https://www.arbeitnow.com/api/job-board-api",
        timeout_seconds: int = 15,
        max_pages: int = 3,
        max_retries: int = 2,
        session: Optional[requests.Session] = None,
        cache_ttl_seconds: int = 300,
    ) -> None:
        self.base_url = base_url
        self.timeout_seconds = timeout_seconds
        self.max_pages = max_pages
        self.max_retries = max_retries
        self.session = session or requests.Session()
        self.cache_ttl_seconds = cache_ttl_seconds
        self._page_cache: Dict[int, Tuple[float, Dict[str, Any]]] = {}

    def clear_cache(self) -> None:
        """Clear cached API page responses."""
        self._page_cache.clear()

    def _fetch_page(self, page: int) -> Dict[str, Any]:
        now = time.monotonic()
        cached = self._page_cache.get(page)
        if cached and (now - cached[0]) < self.cache_ttl_seconds:
            return cached[1]

        last_exc: Optional[Exception] = None
        for attempt in range(self.max_retries + 1):
            try:
                response = self.session.get(
                    self.base_url,
                    params={"page": page},
                    timeout=(min(5.0, float(self.timeout_seconds)), float(self.timeout_seconds)),
                    headers={"Accept": "application/json", "User-Agent": "TalentMarketScout/0.1"},
                )
            except requests.Timeout as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    time.sleep(0.3 * (attempt + 1))
                    continue
                raise ProviderTimeoutError(
                    f"Arbeitnow request timed out after {self.timeout_seconds}s on page {page}."
                ) from exc
            except requests.RequestException as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    time.sleep(0.3 * (attempt + 1))
                    continue
                raise ProviderUnavailableError(f"Arbeitnow network error: {type(exc).__name__}") from exc

            status = response.status_code
            if status == 429:
                retry_after_raw = response.headers.get("Retry-After")
                wait_seconds = 0.5 * (attempt + 1)
                if retry_after_raw:
                    try:
                        wait_seconds = min(5.0, max(0.1, float(retry_after_raw)))
                    except ValueError:
                        pass
                if attempt < self.max_retries:
                    time.sleep(wait_seconds)
                    continue
                raise ProviderRateLimitError("Arbeitnow API rate limit (HTTP 429) exceeded.")

            if status >= 500:
                if attempt < self.max_retries:
                    time.sleep(0.3 * (attempt + 1))
                    continue
                raise ProviderUnavailableError(f"Arbeitnow server error (HTTP {status}).")

            if status < 200 or status >= 300:
                raise ProviderUnavailableError(f"Arbeitnow unexpected HTTP status {status}.")

            try:
                payload = response.json()
            except ValueError as exc:
                raise ProviderInvalidResponseError("Arbeitnow returned invalid JSON.") from exc

            if not isinstance(payload, dict) or "data" not in payload or not isinstance(payload["data"], list):
                raise ProviderInvalidResponseError(
                    "Arbeitnow response JSON missing expected 'data' list."
                )

            self._page_cache[page] = (time.monotonic(), payload)
            return payload

        raise ProviderUnavailableError(f"Arbeitnow request failed: {last_exc}")

    def _map_record(self, item: Dict[str, Any], fetched_at: datetime) -> Optional[JobPosting]:
        if not isinstance(item, dict):
            return None

        title = str(item.get("title") or "").strip()
        if not title:
            return None

        slug = str(item.get("slug") or "").strip() or None
        company = str(item.get("company_name") or "").strip() or None
        location = str(item.get("location") or "").strip() or None
        description = str(item.get("description") or "")
        url = str(item.get("url") or "").strip() or None

        raw_tags = item.get("tags")
        tags = [str(t).strip() for t in raw_tags if str(t).strip()] if isinstance(raw_tags, list) else []

        raw_job_types = item.get("job_types")
        employment_type: Optional[str] = None
        if isinstance(raw_job_types, list):
            cleaned_types = [str(jt).strip() for jt in raw_job_types if str(jt).strip()]
            if cleaned_types:
                employment_type = ", ".join(cleaned_types)

        remote_val = item.get("remote")
        remote = bool(remote_val) if isinstance(remote_val, bool) else None
        posted_at = _parse_created_at(item.get("created_at"))

        return JobPosting(
            provider=self.name,
            provider_job_id=slug,
            title=title,
            company=company,
            location=location,
            description=description,
            tags=tags,
            salary_min=None,
            salary_max=None,
            salary_currency=None,
            salary_period="unknown",
            posted_at=posted_at,
            employment_type=employment_type,
            remote=remote,
            source_url=url,
            fetched_at=fetched_at,
            raw_metadata={
                "slug": slug,
                "job_types": raw_job_types if isinstance(raw_job_types, list) else [],
            },
        )

    def search_jobs(
        self,
        query: str,
        location: str,
        *,
        page: int = 1,
        page_size: int = 100,
        work_mode: WorkMode = "any",
    ) -> ProviderSearchResult:
        """Fetch bounded pages from Arbeitnow and return query-matched postings."""
        safe_page = max(1, min(page, self.max_pages))
        safe_limit = max(1, min(page_size, 300))

        pages_fetched = 0
        has_more = False
        matched_postings: List[JobPosting] = []
        raw_inspected = 0
        fetched_at = datetime.now(timezone.utc)

        current_page = safe_page
        while pages_fetched < self.max_pages and current_page <= self.max_pages:
            payload = self._fetch_page(current_page)
            pages_fetched += 1
            items = payload.get("data", [])
            raw_inspected += len(items)

            links = payload.get("links") if isinstance(payload.get("links"), dict) else {}
            has_next_page = bool(links.get("next")) and len(items) > 0

            for item in items:
                if not isinstance(item, dict):
                    continue
                if not _matches_query(item, query):
                    continue
                if work_mode == "remote" and item.get("remote") is False:
                    loc_text = str(item.get("location") or "").lower()
                    if "remote" not in loc_text and "homeoffice" not in loc_text:
                        continue
                if work_mode == "onsite" and item.get("remote") is True:
                    continue
                posting = self._map_record(item, fetched_at)
                if posting is not None:
                    matched_postings.append(posting)
                    if len(matched_postings) >= safe_limit:
                        break

            has_more = has_next_page and current_page < self.max_pages
            if len(matched_postings) >= safe_limit or not has_next_page:
                break
            current_page += 1

        warnings: List[str] = []
        if raw_inspected == 0:
            warnings.append("Arbeitnow returned 0 postings on the requested page(s).")
        elif not matched_postings:
            warnings.append(
                f"Arbeitnow inspected {raw_inspected} posting(s) across {pages_fetched} page(s), "
                f"but 0 matched query '{query}'."
            )

        logger.info(
            "Arbeitnow search completed | query=%r location=%r pages=%d inspected=%d matched=%d",
            query,
            location,
            pages_fetched,
            raw_inspected,
            len(matched_postings),
        )

        return ProviderSearchResult(
            provider=self.name,
            postings=matched_postings,
            total_fetched=len(matched_postings),
            pages_fetched=pages_fetched,
            has_more=has_more,
            warnings=warnings,
            scope_note=self.scope_description,
        )
