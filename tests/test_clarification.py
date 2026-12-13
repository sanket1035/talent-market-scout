"""Tests for LangGraph HITL clarification, interrupt(), and same-thread Command(resume=...)."""

from __future__ import annotations

from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from app.graph import build_scout_graph
from app.schemas.jobs import JobPosting
from tests.conftest import FakeProvider, ScriptedToolChatModel


def test_clear_request_skips_interrupt(sample_settings) -> None:
    provider = FakeProvider(
        postings_fn=lambda q, loc, p: [
            JobPosting(
                provider="arbeitnow",
                provider_job_id=f"blr-{i}",
                title="Data Analyst",
                company=f"Company {i}",
                location="Bangalore, India",
                description="SQL Python Tableau",
            )
            for i in range(30)
        ]
    )
    graph = build_scout_graph(
        settings=sample_settings,
        llm=ScriptedToolChatModel(),
        providers={"arbeitnow": provider},
        checkpointer=MemorySaver(),
    )
    config = {"configurable": {"thread_id": "thread-clear-1"}}
    result = graph.invoke(
        {"raw_request": {"role": "Data Analyst", "location": "Bangalore", "seniority": "mid-level"}},
        config=config,
    )

    assert "__interrupt__" not in result
    brief = result["market_brief"]
    assert brief.run_notes.questions_asked == []
    assert brief.market_snapshot.unique_relevant_count == 30


def test_ambiguous_request_triggers_interrupt_and_resumes_same_thread(sample_settings) -> None:
    provider = FakeProvider(
        postings_fn=lambda q, loc, p: [
            JobPosting(
                provider="arbeitnow",
                provider_job_id=f"tx-{i}",
                title="Senior Software Engineer",
                company=f"Texas Tech {i}",
                location="Austin, Texas",
                description="Python AWS Docker PostgreSQL",
            )
            for i in range(25)
        ]
    )
    graph = build_scout_graph(
        settings=sample_settings,
        llm=ScriptedToolChatModel(),
        providers={"arbeitnow": provider},
        checkpointer=MemorySaver(),
    )
    thread_id = "thread-ambiguous-1"
    config = {"configurable": {"thread_id": thread_id}}

    paused = graph.invoke(
        {"raw_request": {"role": "Engineer", "location": "Texas"}},
        config=config,
    )

    assert "__interrupt__" in paused
    interrupt_val = paused["__interrupt__"][0].value
    assert 1 <= len(interrupt_val["questions"]) <= 3

    resumed = graph.invoke(
        Command(
            resume={
                "discipline": "Software",
                "location_detail": "Austin, Texas",
                "seniority": "Senior",
            }
        ),
        config=config,
    )

    assert "__interrupt__" not in resumed
    assert resumed["request"].role == "Software Engineer"
    assert resumed["request"].location == "Austin, Texas"
    assert resumed["request"].seniority == "Senior"
    brief = resumed["market_brief"]
    assert len(brief.run_notes.questions_asked) >= 2
    assert brief.run_notes.answers_received["discipline"] == "Software"


def test_vague_clarification_answer_handled_gracefully(sample_settings) -> None:
    provider = FakeProvider(postings_fn=lambda q, loc, p: [])
    graph = build_scout_graph(
        settings=sample_settings,
        llm=ScriptedToolChatModel(),
        providers={"arbeitnow": provider},
        checkpointer=MemorySaver(),
    )
    config = {"configurable": {"thread_id": "thread-vague-1"}}

    paused1 = graph.invoke({"raw_request": {"role": "Engineer", "location": "Texas"}}, config=config)
    assert "__interrupt__" in paused1

    # Supply vague answers on round 1 -> triggers 1 focused follow-up within 3-question budget
    paused2 = graph.invoke(
        Command(resume={"discipline": "any", "location_detail": "Austin, Texas", "seniority": "mid-level"}),
        config=config,
    )
    if "__interrupt__" in paused2:
        final = graph.invoke(Command(resume={"discipline": "not sure"}), config=config)
    else:
        final = paused2

    assert "__interrupt__" not in final
    brief = final["market_brief"]
    assert any("vague" in a.lower() or "unspecified" in a.lower() for a in brief.run_notes.assumptions)
