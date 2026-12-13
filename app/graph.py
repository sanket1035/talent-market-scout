"""LangGraph StateGraph assembly for Talent Market Scout Agent."""

from __future__ import annotations

from functools import partial
from typing import Any, Dict, Optional

from langchain_core.language_models.chat_models import BaseChatModel
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode

from app.config import Settings, get_settings
from app.nodes.analysis import analyse_market_node
from app.nodes.clarification import clarify_request_node, validate_clarification_node
from app.nodes.fetching import fetch_agent_node, normalize_and_deduplicate_node
from app.nodes.intake import assess_clarity_node, intake_request_node
from app.nodes.planning import broaden_search_node, plan_search_node
from app.nodes.reporting import build_structured_brief_node, render_outputs_node
from app.providers.adzuna import AdzunaProvider
from app.providers.arbeitnow import ArbeitnowProvider
from app.providers.base import JobProvider
from app.providers.remotive import RemotiveProvider
from app.services.llm import build_gemini_chat_model
from app.state import ScoutState
from app.tools.job_search import create_job_search_tool

_ALLOWED_CHECKPOINT_MODULES = [
    ("app.schemas.hiring", "HiringRequest"),
    ("app.schemas.hiring", "ClarificationQuestion"),
    ("app.schemas.hiring", "ClarityAssessment"),
    ("app.schemas.hiring", "SearchPlan"),
    ("app.schemas.hiring", "SearchAttemptRecord"),
    ("app.schemas.jobs", "JobPosting"),
    ("app.schemas.analysis", "AggregateAnalysis"),
    ("app.schemas.analysis", "MarketSnapshot"),
    ("app.schemas.analysis", "CompensationSummary"),
    ("app.schemas.analysis", "SkillFrequency"),
    ("app.schemas.analysis", "EmployerCount"),
    ("app.schemas.report", "MarketBrief"),
]


def create_memory_checkpointer() -> MemorySaver:
    """Create an in-memory checkpointer with our Pydantic schemas registered cleanly."""
    serde = JsonPlusSerializer(allowed_msgpack_modules=_ALLOWED_CHECKPOINT_MODULES)
    return MemorySaver(serde=serde)


def build_default_providers(settings: Settings) -> Dict[str, JobProvider]:
    """Instantiate configured live public job-board provider adapters."""
    providers: Dict[str, JobProvider] = {
        "arbeitnow": ArbeitnowProvider(
            base_url=settings.arbeitnow_base_url,
            timeout_seconds=settings.arbeitnow_timeout_seconds,
            max_pages=settings.arbeitnow_max_pages,
        )
    }
    if settings.has_adzuna_credentials:
        providers["adzuna"] = AdzunaProvider(
            app_id=settings.adzuna_app_id,
            app_key=settings.adzuna_app_key,
            timeout_seconds=settings.arbeitnow_timeout_seconds,
        )
    if settings.enable_remotive:
        providers["remotive"] = RemotiveProvider(
            base_url=settings.remotive_base_url,
            timeout_seconds=settings.arbeitnow_timeout_seconds,
        )
    return providers


def route_after_clarity(state: ScoutState) -> str:
    """Conditional edge: clarify ambiguous requests or fast-path to search planning."""
    if state.get("clarification_needed"):
        return "clarify_request"
    return "plan_search"


def route_after_clarification_validation(state: ScoutState) -> str:
    """Conditional edge: ask one follow-up if vague and budget permits, else proceed."""
    if state.get("clarification_needed") and state.get("pending_questions"):
        return "clarify_request"
    return "plan_search"


def route_after_fetch_agent(state: ScoutState, *, max_tool_cycles: int = 6) -> str:
    """Conditional edge: execute tool calls in ToolNode or proceed to normalization."""
    messages = state.get("messages") or []
    last = messages[-1] if messages else None
    cycles = int(state.get("tool_cycles") or 0)
    if last is not None and getattr(last, "tool_calls", None) and cycles <= max_tool_cycles:
        return "tools"
    return "normalize_and_deduplicate"


def route_after_normalize(state: ScoutState, *, max_broadening_retries: int = 2) -> str:
    """Conditional edge: broaden & retry if below target postings (max 2 retries), else analyse."""
    request = state.get("request")
    relevant = state.get("relevant_postings") or []
    retries = int(state.get("broadening_retries") or 0)
    target = request.target_postings if request else 25

    if len(relevant) >= target:
        return "analyse_market"
    if retries < max_broadening_retries:
        return "broaden_search"
    return "analyse_market"


def build_scout_graph(
    *,
    settings: Optional[Settings] = None,
    llm: Optional[BaseChatModel] = None,
    providers: Optional[Dict[str, JobProvider]] = None,
    checkpointer: Optional[BaseCheckpointSaver[Any]] = None,
) -> Any:
    """Compile the Talent Market Scout LangGraph workflow with checkpointer and bound tools."""
    active_settings = settings or get_settings()
    active_llm = llm or build_gemini_chat_model(active_settings)
    active_providers = providers or build_default_providers(active_settings)
    active_checkpointer = checkpointer if checkpointer is not None else create_memory_checkpointer()

    default_provider = "adzuna" if "adzuna" in active_providers else "arbeitnow"
    search_tool = create_job_search_tool(active_providers, default_provider=default_provider)
    llm_with_tools = active_llm.bind_tools([search_tool])
    tool_node = ToolNode([search_tool])

    builder = StateGraph(ScoutState)

    builder.add_node("intake_request", intake_request_node)
    builder.add_node("assess_clarity", partial(assess_clarity_node, llm=active_llm))
    builder.add_node("clarify_request", clarify_request_node)
    builder.add_node("validate_clarification", validate_clarification_node)
    builder.add_node("plan_search", partial(plan_search_node, llm=active_llm))
    builder.add_node(
        "fetch_agent",
        partial(fetch_agent_node, llm_with_tools=llm_with_tools, max_tool_cycles=active_settings.max_tool_cycles),
    )
    builder.add_node("tools", tool_node)
    builder.add_node("normalize_and_deduplicate", normalize_and_deduplicate_node)
    builder.add_node("broaden_search", broaden_search_node)
    builder.add_node(
        "analyse_market",
        partial(analyse_market_node, llm=active_llm, batch_size=active_settings.batch_size),
    )
    builder.add_node("build_structured_brief", partial(build_structured_brief_node, llm=active_llm))
    builder.add_node("render_outputs", render_outputs_node)

    # Edges
    builder.add_edge(START, "intake_request")
    builder.add_edge("intake_request", "assess_clarity")

    builder.add_conditional_edges(
        "assess_clarity",
        route_after_clarity,
        {
            "clarify_request": "clarify_request",
            "plan_search": "plan_search",
        },
    )

    builder.add_edge("clarify_request", "validate_clarification")
    builder.add_conditional_edges(
        "validate_clarification",
        route_after_clarification_validation,
        {
            "clarify_request": "clarify_request",
            "plan_search": "plan_search",
        },
    )

    builder.add_edge("plan_search", "fetch_agent")
    builder.add_conditional_edges(
        "fetch_agent",
        partial(route_after_fetch_agent, max_tool_cycles=active_settings.max_tool_cycles),
        {
            "tools": "tools",
            "normalize_and_deduplicate": "normalize_and_deduplicate",
        },
    )
    builder.add_edge("tools", "fetch_agent")

    builder.add_conditional_edges(
        "normalize_and_deduplicate",
        partial(route_after_normalize, max_broadening_retries=active_settings.max_broadening_retries),
        {
            "broaden_search": "broaden_search",
            "analyse_market": "analyse_market",
        },
    )
    builder.add_edge("broaden_search", "fetch_agent")

    builder.add_edge("analyse_market", "build_structured_brief")
    builder.add_edge("build_structured_brief", "render_outputs")
    builder.add_edge("render_outputs", END)

    return builder.compile(checkpointer=active_checkpointer)
