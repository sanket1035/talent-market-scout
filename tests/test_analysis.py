"""Tests for market aggregation, >200 batch merging, confidence bounds, and CLI runner."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from langgraph.checkpoint.memory import MemorySaver

from app.main import run_scout_session
from app.schemas.hiring import HiringRequest
from app.schemas.jobs import JobPosting
from app.services.analysis import analyse_postings, determine_confidence, determine_hiring_outlook
from app.services.normalization import normalize_job_posting
from tests.conftest import FakeProvider, ScriptedToolChatModel
from app.graph import build_scout_graph


def test_analyse_postings_splits_over_200_into_batches_without_double_counting() -> None:
    req = HiringRequest(role="Data Analyst", location="Berlin", target_postings=250)
    raw = [
        normalize_job_posting(
            JobPosting(
                provider="arbeitnow",
                provider_job_id=f"p-{i}",
                title="Data Analyst",
                company=f"Employer {i % 10}",
                location="Berlin, Germany",
                description="SQL Python SQL PostgreSQL",
                posted_at=datetime.now(timezone.utc),
            ),
            target_location="Berlin",
        )
        for i in range(250)
    ]

    analysis = analyse_postings(
        raw,
        raw_postings_count=250,
        duplicate_postings_count=0,
        irrelevant_filtered_count=0,
        request=req,
        providers_used=["arbeitnow"],
        batch_size=200,
    )

    assert analysis.batch_count == 2
    assert analysis.total_analysed_in_batches == 250
    assert analysis.snapshot.unique_relevant_count == 250
    sql_entry = next(s for s in analysis.top_skills if s.skill == "SQL")
    assert sql_entry.posting_count == 250
    assert sql_entry.percentage == 100.0


def test_confidence_and_hiring_outlook_bounds() -> None:
    assert determine_confidence(25, location_coverage_strong=True) == "High"
    assert determine_confidence(8, location_coverage_strong=True) == "Medium"
    assert determine_confidence(2, location_coverage_strong=False) == "Low"
    assert determine_confidence(25, has_salary_evidence=False, require_salary=True) == "Low"

    req = HiringRequest(role="Data Analyst", location="Berlin")
    empty_analysis = analyse_postings(
        [],
        raw_postings_count=10,
        duplicate_postings_count=0,
        irrelevant_filtered_count=10,
        request=req,
        providers_used=["arbeitnow"],
    )
    label, reason = determine_hiring_outlook(empty_analysis.snapshot, empty_analysis.top_skills)
    assert label == "Hard to fill"
    assert "0" in reason


def test_cli_run_scout_session_writes_expected_artifacts(sample_settings, tmp_path: Path) -> None:
    provider = FakeProvider(
        postings_fn=lambda q, loc, p: [
            JobPosting(
                provider="arbeitnow",
                provider_job_id=f"tx-{i}",
                title="Software Engineer",
                company=f"Austin Corp {i}",
                location="Austin, Texas",
                description="Python PostgreSQL Docker",
            )
            for i in range(5)
        ]
    )
    graph = build_scout_graph(
        settings=sample_settings,
        llm=ScriptedToolChatModel(),
        providers={"arbeitnow": provider},
        checkpointer=MemorySaver(),
    )

    out_dir = tmp_path / "sample_out"
    run_scout_session(
        {"role": "Engineer", "location": "Texas"},
        output_dir=out_dir,
        preset_answers={"discipline": "Software", "location_detail": "Austin, Texas", "seniority": "mid-level"},
        non_interactive=True,
        graph=graph,
    )

    assert (out_dir / "request.json").exists()
    assert (out_dir / "questions_and_answers.json").exists()
    assert (out_dir / "market_brief.json").exists()
    assert (out_dir / "market_brief.md").exists()
