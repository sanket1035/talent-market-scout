"""Tests for HTML cleaning, skill canonicalization, and location relevance."""

from __future__ import annotations

from app.schemas.jobs import JobPosting
from app.services.normalization import (
    clean_html,
    evaluate_location_relevance,
    extract_and_normalize_skills,
    normalize_job_posting,
    normalize_title,
)


def test_clean_html_and_normalize_title() -> None:
    raw = "<p>We use <strong>Python &amp; SQL</strong></p><br><div>Great   team!</div>"
    assert clean_html(raw) == "We use Python & SQL Great team!"
    assert normalize_title("Senior Data Analyst (m/w/d)") == "Senior Data Analyst"
    assert normalize_title("Cloud Engineer (f/m/d)") == "Cloud Engineer"


def test_skill_variants_canonicalized_and_counted_once_per_posting() -> None:
    skills = extract_and_normalize_skills(
        title="PostgreSQL & Node Engineer",
        tags=["Postgres", "Postgre SQL", "ReactJS", "AWS"],
        description=(
            "Must know Postgres, PostgreSQL, Node.js, Node, React, "
            "Amazon Web Services, Google Cloud Platform, and Machine Learning."
        ),
    )
    assert skills.count("PostgreSQL") == 1
    assert skills.count("Node.js") == 1
    assert skills.count("React") == 1
    assert skills.count("AWS") == 1
    assert skills.count("Google Cloud") == 1
    assert skills.count("Machine Learning") == 1


def test_location_relevance_avoids_description_false_positives() -> None:
    # Bavaria Cloud mentions Bangalore in description, but job is in Munich.
    munich_job = JobPosting(
        provider="arbeitnow",
        provider_job_id="munich-1",
        title="Data Analyst",
        company="Bavaria Cloud",
        location="Munich",
        description="Collaborate with our partner office in Bangalore.",
        remote=False,
    )
    scope, match, _ = evaluate_location_relevance(munich_job, "Bangalore", "any")
    assert scope == "local"
    assert match is False

    # Bengaluru alias matches Bangalore request.
    blr_job = JobPosting(
        provider="arbeitnow",
        provider_job_id="blr-1",
        title="Data Analyst",
        location="Bengaluru, Karnataka, India",
        remote=False,
    )
    normalized = normalize_job_posting(blr_job, "Bangalore", "any")
    assert normalized.location_match is True
    assert normalized.location_scope == "local"


def test_remote_scope_behavior() -> None:
    global_remote = JobPosting(
        provider="remotive",
        provider_job_id="rem-1",
        title="Data Analyst",
        location="Worldwide",
        remote=True,
    )
    # Local city request should NOT blindly treat global remote as a local city match when work_mode='any'
    scope_any, match_any, _ = evaluate_location_relevance(global_remote, "Bangalore", "any")
    assert scope_any == "remote"
    assert match_any is False

    # Explicit remote work_mode matches global remote
    scope_rem, match_rem, _ = evaluate_location_relevance(global_remote, "Bangalore", "remote")
    assert scope_rem == "remote"
    assert match_rem is True
