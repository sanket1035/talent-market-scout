"""Tests for MarketBrief Pydantic validation and JSON/Markdown consistency."""

from __future__ import annotations

import json

import pytest
from langgraph.checkpoint.memory import MemorySaver
from pydantic import ValidationError

from app.graph import build_scout_graph
from app.schemas.analysis import CompensationSummary, MarketSnapshot, SkillFrequency
from app.schemas.report import (
    DataQuality,
    HiringOutlook,
    HiringRecommendations,
    MarketBrief,
    MarketInsight,
    RunNotes,
)
from tests.conftest import FakeProvider, ScriptedToolChatModel


def test_market_brief_rejects_invalid_labels_and_fabricated_salary() -> None:
    snap = MarketSnapshot(raw_postings_count=5, unique_relevant_count=5)
    comp = CompensationSummary(disclosed_count=0, disclosed_percentage=0.0)

    # Invalid confidence label
    with pytest.raises(ValidationError):
        MarketInsight(finding="Test finding", confidence="VeryHigh", posting_count=5, evidence_basis="Sample")  # type: ignore[arg-type]

    # Invalid hiring outlook label
    with pytest.raises(ValidationError):
        HiringOutlook(label="Impossible", reason="Invalid label")  # type: ignore[arg-type]

    # Salary band disallowed when disclosed_count == 0
    with pytest.raises(ValidationError, match="salary_band must be None"):
        MarketBrief(
            role="Data Analyst",
            location="Bangalore",
            scope="Test scope",
            summary="Summary with enough characters to validate.",
            market_snapshot=snap,
            compensation=comp,
            insights=[MarketInsight(finding="Valid finding", confidence="Low", posting_count=5, evidence_basis="Sample evidence")],
            recommendations=HiringRecommendations(
                suggested_title="Data Analyst",
                salary_band="INR 10L - 15L",
                skills_to_emphasize=["SQL"],
            ),
            hiring_outlook=HiringOutlook(label="Competitive", reason="Reason text."),
            run_notes=RunNotes(raw_postings_count=5, unique_postings_count=5),
            data_quality=DataQuality(coverage_summary="5 postings"),
        )


def test_json_and_markdown_agree_on_numbers_and_limitations(sample_settings) -> None:
    provider = FakeProvider(
        postings_fn=lambda q, loc, p: [
            {
                "provider": "arbeitnow",
                "provider_job_id": f"b-{i}",
                "title": "Data Analyst",
                "company": "Berlin Data GmbH",
                "location": "Berlin, Germany",
                "description": "Python SQL Tableau",
                "salary_min": 65000,
                "salary_max": 85000,
                "salary_currency": "EUR",
                "salary_period": "annual",
            }
            for i in range(4)
        ]
    )
    graph = build_scout_graph(
        settings=sample_settings,
        llm=ScriptedToolChatModel(),
        providers={"arbeitnow": provider},
        checkpointer=MemorySaver(),
    )
    result = graph.invoke(
        {"raw_request": {"role": "Data Analyst", "location": "Berlin", "target_postings": 4}},
        config={"configurable": {"thread_id": "thread-report-1"}},
    )

    parsed = json.loads(result["json_report"])
    md = result["markdown_report"]

    assert parsed["market_snapshot"]["unique_relevant_count"] == 4
    assert "Unique relevant postings:** 4" in md
    assert f"Median:** EUR 75,000" in md
    assert parsed["hiring_outlook"]["label"] in md
    assert all("confidence" in ins and "posting_count" in ins for ins in parsed["insights"])
    assert len(parsed["run_notes"]["limitations"]) > 0
