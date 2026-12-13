"""Tests for LangGraph conditional routing, retry cap, and >200 batch processing."""

from __future__ import annotations

from langgraph.checkpoint.memory import MemorySaver

from app.graph import build_scout_graph
from app.schemas.jobs import JobPosting
from tests.conftest import FakeProvider, ScriptedToolChatModel


def test_retry_cap_never_exceeds_two_broadening_retries(sample_settings) -> None:
    provider = FakeProvider(postings_fn=lambda q, loc, p: [])
    graph = build_scout_graph(
        settings=sample_settings,
        llm=ScriptedToolChatModel(),
        providers={"arbeitnow": provider},
        checkpointer=MemorySaver(),
    )
    config = {"configurable": {"thread_id": "thread-retries-1"}}
    result = graph.invoke(
        {"raw_request": {"role": "Data Analyst", "location": "Bangalore", "target_postings": 25}},
        config=config,
    )

    assert result["broadening_retries"] == 2
    brief = result["market_brief"]
    # Initial attempt + 2 broadening retries = 3 attempts total
    assert len(brief.run_notes.search_attempts) == 3
    assert brief.run_notes.search_attempts[0].broadened is False
    assert brief.run_notes.search_attempts[1].broadened is True
    assert brief.run_notes.search_attempts[2].broadened is True
    assert brief.market_snapshot.unique_relevant_count == 0
    assert brief.recommendations.salary_band is None


def test_over_200_postings_triggers_batch_analysis(sample_settings) -> None:
    # Return 100 unique postings per search attempt across initial + 2 broadening retries = 300 unique postings
    def _make_100_per_query(q: str, loc: str, page: int):
        return [
            JobPosting(
                provider="arbeitnow",
                provider_job_id=f"job-{q}-{page}-{i}",
                title="Data Analyst",
                company=f"Company {i % 15}",
                location="Berlin, Germany",
                description="Requires Python, SQL, and PostgreSQL.",
                salary_min=60000 + (i % 5) * 5000,
                salary_max=75000 + (i % 5) * 5000,
                salary_currency="EUR",
                salary_period="annual",
            )
            for i in range(100)
        ]

    provider = FakeProvider(postings_fn=_make_100_per_query)
    graph = build_scout_graph(
        settings=sample_settings,
        llm=ScriptedToolChatModel(),
        providers={"arbeitnow": provider},
        checkpointer=MemorySaver(),
    )
    config = {"configurable": {"thread_id": "thread-batch-300"}}
    result = graph.invoke(
        {"raw_request": {"role": "Data Analyst", "location": "Berlin", "target_postings": 250}},
        config=config,
    )

    analysis = result["analysis"]
    assert analysis.snapshot.unique_relevant_count > 200
    assert analysis.batch_count == 2
    assert analysis.total_analysed_in_batches == analysis.snapshot.unique_relevant_count
    brief = result["market_brief"]
    assert brief.data_quality.batch_count == 2
    assert brief.market_snapshot.unique_relevant_count == analysis.snapshot.unique_relevant_count
    assert brief.top_skills[0].posting_count == analysis.snapshot.unique_relevant_count
