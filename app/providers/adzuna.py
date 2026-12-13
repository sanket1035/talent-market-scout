"""Adzuna public Jobs API v1 provider adapter."""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import requests

from app.providers.base import (
    ProviderInvalidResponseError,
    ProviderNotConfiguredError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from app.schemas.hiring import WorkMode
from app.schemas.jobs import JobPosting, ProviderSearchResult

logger = logging.getLogger("talent_market_scout.providers.adzuna")

_COUNTRY_CURRENCIES: Dict[str, str] = {
    "in": "INR",
    "us": "USD",
    "gb": "GBP",
    "de": "EUR",
    "fr": "EUR",
    "nl": "EUR",
    "at": "EUR",
    "ca": "CAD",
    "au": "AUD",
    "sg": "SGD",
    "za": "ZAR",
}

_LOCATION_TO_COUNTRY: Dict[str, str] = {
    "india": "in",
    "bangalore": "in",
    "bengaluru": "in",
    "mumbai": "in",
    "delhi": "in",
    "hyderabad": "in",
    "pune": "in",
    "chennai": "in",
    "noida": "in",
    "gurugram": "in",
    "usa": "us",
    "us": "us",
    "united states": "us",
    "texas": "us",
    "austin": "us",
    "dallas": "us",
    "houston": "us",
    "california": "us",
    "san francisco": "us",
    "new york": "us",
    "seattle": "us",
    "boston": "us",
    "chicago": "us",
    "uk": "gb",
    "united kingdom": "gb",
    "london": "gb",
    "manchester": "gb",
    "germany": "de",
    "deutschland": "de",
    "berlin": "de",
    "munich": "de",
    "münchen": "de",
    "frankfurt": "de",
    "hamburg": "de",
    "france": "fr",
    "paris": "fr",
    "netherlands": "nl",
    "amsterdam": "nl",
    "canada": "ca",
    "toronto": "ca",
    "vancouver": "ca",
    "australia": "au",
    "sydney": "au",
    "melbourne": "au",
    "singapore": "sg",
}


def infer_adzuna_country(location: str) -> Tuple[str, bool]:
    """Infer Adzuna 2-letter country code from location text. Returns (country_code, exact_match)."""
    loc_lower = " ".join((location or "").strip().lower().split())
    if not loc_lower:
        return "us", False
    for keyword, code in _LOCATION_TO_COUNTRY.items():
        if keyword in loc_lower:
            return code, True
    return "us", False


def _parse_iso_datetime(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


class AdzunaProvider:
    """Live adapter for Adzuna Jobs API v1 (optional until credentials are configured)."""

    name = "adzuna"
    scope_description = (
        "Adzuna country-level job search API covering India, US, UK, Germany, and other "
        "supported national markets with structured compensation fields where disclosed."
    )

    def __init__(
        self,
        app_id: Optional[str] = None,
        app_key: Optional[str] = None,
        *,
        base_url: str = "https://api.adzuna.com/v1/api/jobs",
        timeout_seconds: int = 15,
        max_retries: int = 1,
        session: Optional[requests.Session] = None,
        cache_ttl_seconds: int = 600,
    ) -> None:
        self.app_id = (app_id or "").strip() or None
        self.app_key = (app_key or "").strip() or None
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.session = session or requests.Session()
        self.cache_ttl_seconds = cache_ttl_seconds
        self._cache: Dict[Tuple[str, str, str, int, int], Tuple[float, Dict[str, Any]]] = {}

    def is_configured(self) -> bool:
        return bool(self.app_id and self.app_key)

    def clear_cache(self) -> None:
        self._cache.clear()

    def search_jobs(
        self,
        query: str,
        location: str,
        *,
        page: int = 1,
        page_size: int = 50,
        work_mode: WorkMode = "any",
    ) -> ProviderSearchResult:
        """Query Adzuna API v1 with caching to protect test/API call quotas."""
        if not self.is_configured():
            raise ProviderNotConfiguredError(
                "Adzuna provider is not configured (missing ADZUNA_APP_ID / ADZUNA_APP_KEY). "
                "Using configured public providers instead."
            )

        country, inferred = infer_adzuna_country(location)
        currency = _COUNTRY_CURRENCIES.get(country, "USD")
        safe_page = max(1, page)
        safe_size = max(1, min(page_size, 50))
        where_clean = " ".join(location.strip().split())
        what_clean = " ".join(query.strip().split())
        if work_mode == "remote" and "remote" not in what_clean.lower():
            what_clean = f"{what_clean} remote".strip()

        cache_key = (country, what_clean.lower(), where_clean.lower(), safe_page, safe_size)
        now = time.monotonic()
        cached = self._cache.get(cache_key)
        if cached and (now - cached[0]) < self.cache_ttl_seconds:
            payload = cached[1]
        else:
            payload = self._fetch_payload(country, safe_page, safe_size, what_clean, where_clean)
            self._cache[cache_key] = (time.monotonic(), payload)

        raw_results = payload.get("results", [])
        fetched_at = datetime.now(timezone.utc)
        postings: List[JobPosting] = []
        predicted_count = 0

        for item in raw_results:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            if not title:
                continue

            company_obj = item.get("company") if isinstance(item.get("company"), dict) else {}
            company = str(company_obj.get("display_name") or "").strip() or None

            loc_obj = item.get("location") if isinstance(item.get("location"), dict) else {}
            loc_name = str(loc_obj.get("display_name") or "").strip() or None

            cat_obj = item.get("category") if isinstance(item.get("category"), dict) else {}
            cat_label = str(cat_obj.get("label") or "").strip()
            tags = [cat_label] if cat_label else []

            s_min_raw = item.get("salary_min")
            s_max_raw = item.get("salary_max")
            s_min = float(s_min_raw) if isinstance(s_min_raw, (int, float)) and s_min_raw > 0 else None
            s_max = float(s_max_raw) if isinstance(s_max_raw, (int, float)) and s_max_raw > 0 else None
            if s_min is not None and s_max is not None and s_max < s_min:
                s_min, s_max = None, None
            is_predicted = str(item.get("salary_is_predicted") or "0") == "1"
            if is_predicted and (s_min is not None or s_max is not None):
                predicted_count += 1

            emp_parts = [
                str(item.get("contract_time") or "").replace("_", " ").strip(),
                str(item.get("contract_type") or "").replace("_", " ").strip(),
            ]
            employment_type = ", ".join(p.title() for p in emp_parts if p) or None

            desc = str(item.get("description") or "")
            is_remote = True if ("remote" in title.lower() or "remote" in (loc_name or "").lower()) else None

            postings.append(
                JobPosting(
                    provider=self.name,
                    provider_job_id=str(item.get("id")) if item.get("id") is not None else None,
                    title=title,
                    company=company,
                    location=loc_name,
                    description=desc,
                    tags=tags,
                    salary_min=s_min,
                    salary_max=s_max,
                    salary_currency=currency if (s_min is not None or s_max is not None) else None,
                    salary_period="annual" if (s_min is not None or s_max is not None) else "unknown",
                    posted_at=_parse_iso_datetime(item.get("created")),
                    employment_type=employment_type,
                    remote=is_remote,
                    source_url=str(item.get("redirect_url") or "").strip() or None,
                    fetched_at=fetched_at,
                    raw_metadata={
                        "country": country,
                        "salary_is_predicted": is_predicted,
                    },
                )
            )

        warnings: List[str] = []
        if not inferred:
            warnings.append(
                f"Could not infer exact Adzuna country code for '{location}'; defaulted to '{country}'."
            )
        if predicted_count > 0:
            warnings.append(
                f"{predicted_count} Adzuna posting(s) include Adzuna-estimated salary figures (salary_is_predicted=1)."
            )
        if not postings:
            warnings.append(f"Adzuna returned 0 postings for '{what_clean}' in '{where_clean}' ({country}).")

        total_count = payload.get("count")
        has_more = isinstance(total_count, int) and total_count > (safe_page * safe_size)

        logger.info(
            "Adzuna search completed | country=%s query=%r where=%r returned=%d",
            country,
            what_clean,
            where_clean,
            len(postings),
        )

        return ProviderSearchResult(
            provider=self.name,
            postings=postings,
            total_fetched=len(postings),
            pages_fetched=1,
            has_more=has_more,
            warnings=warnings,
            scope_note=f"Adzuna Jobs API v1 (country='{country}', currency='{currency}').",
        )

    def _fetch_payload(
        self,
        country: str,
        page: int,
        page_size: int,
        what: str,
        where: str,
    ) -> Dict[str, Any]:
        url = f"{self.base_url}/{country}/search/{page}"
        params: Dict[str, Any] = {
            "app_id": self.app_id,
            "app_key": self.app_key,
            "what": what,
            "results_per_page": page_size,
        }
        # Avoid sending country name redundantly as `where` if location is purely the country name.
        if where and where.lower() not in {"india", "usa", "us", "united states", "uk", "united kingdom", "germany"}:
            params["where"] = where

        for attempt in range(self.max_retries + 1):
            try:
                response = self.session.get(
                    url,
                    params=params,
                    timeout=(min(5.0, float(self.timeout_seconds)), float(self.timeout_seconds)),
                    headers={"Accept": "application/json", "User-Agent": "TalentMarketScout/0.1"},
                )
            except requests.Timeout as exc:
                if attempt < self.max_retries:
                    time.sleep(0.3)
                    continue
                raise ProviderTimeoutError(f"Adzuna request timed out after {self.timeout_seconds}s.") from exc
            except requests.RequestException as exc:
                raise ProviderUnavailableError(f"Adzuna network error: {type(exc).__name__}") from exc

            status = response.status_code
            if status in {401, 403}:
                raise ProviderNotConfiguredError("Adzuna rejected credentials (HTTP 401/403).")
            if status == 429:
                raise ProviderRateLimitError("Adzuna API rate limit or test call quota (HTTP 429) exceeded.")
            if status >= 500:
                if attempt < self.max_retries:
                    time.sleep(0.3)
                    continue
                raise ProviderUnavailableError(f"Adzuna server error (HTTP {status}).")
            if status < 200 or status >= 300:
                raise ProviderUnavailableError(f"Adzuna unexpected HTTP status {status}.")

            try:
                payload = response.json()
            except ValueError as exc:
                raise ProviderInvalidResponseError("Adzuna returned invalid JSON.") from exc

            if not isinstance(payload, dict) or "results" not in payload or not isinstance(payload["results"], list):
                raise ProviderInvalidResponseError("Adzuna response JSON missing expected 'results' list.")

            return payload

        raise ProviderUnavailableError("Adzuna request failed.")
