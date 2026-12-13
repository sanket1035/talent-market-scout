"""Tests for posting deduplication logic."""

from __future__ import annotations

from datetime import datetime, timezone

from app.schemas.jobs import JobPosting
from app.services.deduplication import deduplicate_postings


def test_deduplicate_by_provider_id_and_url() -> None:
    p1 = JobPosting(
        provider="arbeitnow",
        provider_job_id="abc-123",
        title="Data Analyst",
        company="Alpha",
        location="Berlin",
        source_url="https://example.com/jobs/1?utm_source=api",
    )
    p1_dup_id = JobPosting(
        provider="arbeitnow",
        provider_job_id="abc-123",
        title="Data Analyst",
        company="Alpha",
        location="Berlin",
        source_url="https://example.com/jobs/1",
    )
    p2 = JobPosting(
        provider="arbeitnow",
        provider_job_id=None,
        title="Data Analyst",
        company="Beta",
        location="Berlin",
        source_url="https://example.com/jobs/2/",
    )
    p2_dup_url = JobPosting(
        provider="remotive",
        provider_job_id=None,
        title="Data Analyst",
        company="Beta",
        location="Berlin",
        source_url="https://example.com/jobs/2?ref=feed",
    )

    unique, dup_count = deduplicate_postings([p1, p1_dup_id, p2, p2_dup_url])
    assert len(unique) == 2
    assert dup_count == 2


def test_fingerprint_dedup_does_not_collapse_distinct_jobs_with_same_title() -> None:
    dt = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
    p1 = JobPosting(
        provider="arbeitnow",
        title="Software Engineer",
        company="Acme Corp",
        location="Berlin",
        posted_at=dt,
        description="Backend Python services",
    )
    p1_same = JobPosting(
        provider="arbeitnow",
        title="Software Engineer",
        company="Acme Corp",
        location="Berlin",
        posted_at=dt,
        description="Backend Python services",
    )
    p2_diff_company = JobPosting(
        provider="arbeitnow",
        title="Software Engineer",
        company="Other Corp",
        location="Berlin",
        posted_at=dt,
        description="Frontend React app",
    )

    unique, dup_count = deduplicate_postings([p1, p1_same, p2_diff_company])
    assert len(unique) == 2
    assert dup_count == 1
