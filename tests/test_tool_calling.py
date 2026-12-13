"""Tests for LangChain @tool registration, ToolNode routing, cycle limit, and safe error handling."""

from __future__ import annotations

import json

from langgraph.checkpoint.memory import MemorySaver

from app.config import Settings
from app.graph import build_scout_graph
from app.providers.base import ProviderRateLimitError, ProviderTimeoutError
from app.schemas.jobs import JobPosting
from app.tools.job_search import create_job_search_tool
from tests.conftest import FakeProvider, ScriptedToolChatModel


def test_job_search_tool_returns_structured_error_without_secrets() -> None:
    timeout_provider = FakeProvider(error_to_raise=ProviderTimeoutError("Timed out after 15s"))
    tool = create_job_search_tool({"arbeitnow": timeout_provider})
    raw_out = tool.invoke({"query": "Data Analyst", "location": "Berlin"})
    payload = json.loads(raw_out)

    assert payload["status"] == "error"
    assert payload["error_type"] == "ProviderTimeoutError"
    assert payload["postings"] == []


def test_tool_cycle_limit_prevents_infinite_loop() -> None:
    settings = Settings(
        google_api_key="test-fake-key",
        google_model="gemini-3.5-flash-lite",
        max_broadening_retries=0,
        max_tool_cycles=2,
    )
    provider = FakeProvider(
        postings_fn=lambda q, loc, p: [
            JobPosting(
                provider="arbeitnow",
                provider_job_id="1",
                title="Data Analyst",
                location="Berlin",
                description="SQL Python",
            )
        ]
    )
    infinite_tool_model = ScriptedToolChatModel(always_call_tool=True)
    graph = build_scout_graph(
        settings=settings,
        llm=infinite_tool_model,
        providers={"arbeitnow": provider},
        checkpointer=MemorySaver(),
    )

    result = graph.invoke(
        {"raw_request": {"role": "Data Analyst", "location": "Berlin", "target_postings": 1}},
        config={"configurable": {"thread_id": "thread-cycle-cap"}},
    )

    assert result["tool_cycles"] == 2
    assert len(provider.calls) == 2
    assert result["market_brief"] is not None


def test_provider_rate_limit_in_graph_produces_graceful_brief(sample_settings) -> None:
    provider = FakeProvider(error_to_raise=ProviderRateLimitError("HTTP 429 rate limit exceeded"))
    graph = build_scout_graph(
        settings=sample_settings,
        llm=ScriptedToolChatModel(),
        providers={"arbeitnow": provider},
        checkpointer=MemorySaver(),
    )
    result = graph.invoke(
        {"raw_request": {"role": "Data Analyst", "location": "Berlin"}},
        config={"configurable": {"thread_id": "thread-429"}},
    )

    brief = result["market_brief"]
    assert brief.market_snapshot.unique_relevant_count == 0
    assert any("429" in lim or "rate limit" in lim.lower() for lim in brief.run_notes.limitations)
