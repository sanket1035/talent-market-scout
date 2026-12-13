"""Deduplication service for normalized job postings."""

from __future__ import annotations

import hashlib
from typing import List, Tuple
from urllib.parse import urlparse, urlunparse

from app.schemas.jobs import JobPosting


def canonicalize_url(url: Optional[str]) -> Optional[str]:
    """Normalize URL by stripping query parameters, fragments, and trailing slashes."""
    if not url:
        return None
    raw = url.strip()
    if not raw:
        return None
    parsed = urlparse(raw)
    if not parsed.scheme or not parsed.netloc:
        return raw.rstrip("/").lower()
    clean_path = parsed.path.rstrip("/") or "/"
    return urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), clean_path, "", "", ""))


def _posting_dedup_key(posting: JobPosting) -> str:
    """Compute hierarchical deduplication key without over-collapsing distinct jobs."""
    if posting.provider_job_id and posting.provider_job_id.strip():
        return f"id:{posting.provider.lower()}:{posting.provider_job_id.strip().lower()}"

    canon_url = canonicalize_url(posting.source_url)
    if canon_url:
        return f"url:{canon_url}"

    norm_title = (posting.normalized_title or posting.title).strip().lower()
    norm_company = (posting.company or "").strip().lower()
    norm_loc = (posting.normalized_location or posting.location or "").strip().lower()
    posted_day = posting.posted_at.strftime("%Y-%m-%d") if posting.posted_at else ""
    desc_sig = hashlib.sha256((posting.description or "")[:200].encode("utf-8")).hexdigest()[:12]
    if posted_day:
        return f"fp:{norm_title}|{norm_company}|{norm_loc}|{posted_day}"
    return f"fp:{norm_title}|{norm_company}|{norm_loc}|{desc_sig}"


def deduplicate_postings(postings: List[JobPosting]) -> Tuple[List[JobPosting], int]:
    """Remove duplicate postings while preserving first-seen order.

    Returns:
        (unique_postings, duplicate_count)
    """
    seen_keys: set[str] = set()
    unique: List[JobPosting] = []
    duplicates = 0

    for posting in postings:
        key = _posting_dedup_key(posting)
        if key in seen_keys:
            duplicates += 1
            continue
        seen_keys.add(key)
        unique.append(posting)

    return unique, duplicates


# Re-export typing Optional cleanly
from typing import Optional  # noqa: E402
