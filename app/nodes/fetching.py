"""Tool-calling fetch agent and normalization/deduplication nodes."""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, List

from langchain_core.messages import AIMessage, SystemMessage, ToolMessage

from app.schemas.hiring import SearchAttemptRecord
from app.schemas.jobs import JobPosting
from app.services.deduplication import deduplicate_postings
from app.services.normalization import normalize_job_posting
from app.state import ScoutState

logger = logging.getLogger("talent_market_scout.nodes.fetching")

_FETCH_SYSTEM_PROMPT = (
    "You are a Joveo job-data retrieval agent. "
    "Use ONLY the bound `search_public_jobs` tool to fetch real postings from permitted public job APIs. "
    "Make 1 focused `search_public_jobs` call per attempt (using the default configured provider first; "
    "if it returns an error such as quota/rate-limit, you may fall back once to `provider='arbeitnow'`). "
    "Never invent job postings. Once you have received tool results for the current attempt, "
    "reply briefly with a summary of what was fetched and do not make redundant calls."
)


def fetch_agent_node(
    state: ScoutState,
    llm_with_tools: Any,
    *,
    max_tool_cycles: int = 6,
) -> Dict[str, Any]:
    """Invoke Gemini with bound job-search tools within a strict cycle cap."""
    cycles = int(state.get("tool_cycles") or 0)
    if cycles >= max_tool_cycles:
        logger.warning("Reached max_tool_cycles (%d); halting further tool calls.", max_tool_cycles)
        return {
            "messages": [
                AIMessage(content="Maximum tool execution cycles reached for this attempt; proceeding to normalization.")
            ]
        }

    messages = list(state.get("messages") or [])
    # Keep only messages from the latest HumanMessage onward so prior attempts' large
    # ToolMessage payloads do not bloat token usage or trigger free-tier TPM rate limits.
    latest_human_idx = 0
    for idx in range(len(messages) - 1, -1, -1):
        if messages[idx].type == "human":
            latest_human_idx = idx
            break
    scoped_messages = messages[latest_human_idx:]
    prompt_messages = [SystemMessage(content=_FETCH_SYSTEM_PROMPT), *scoped_messages]

    try:
        response = llm_with_tools.invoke(prompt_messages)
    except Exception as exc:
        logger.warning("Fetch agent LLM invocation failed (%s)", type(exc).__name__)
        return {
            "provider_warnings": list(state.get("provider_warnings") or []) + [
                f"Tool-calling agent encountered an error ({type(exc).__name__}); proceeding with collected data."
            ],
            "messages": [AIMessage(content=f"Fetch stopped due to LLM error: {type(exc).__name__}")],
        }

    has_tool_calls = bool(getattr(response, "tool_calls", None))
    next_cycles = cycles + 1 if has_tool_calls else cycles
    logger.info("Fetch agent response | has_tool_calls=%s tool_cycles=%d", has_tool_calls, next_cycles)

    return {
        "messages": [response],
        "tool_cycles": next_cycles,
    }


def normalize_and_deduplicate_node(state: ScoutState) -> Dict[str, Any]:
    """Extract ToolMessage payloads, normalize fields/skills/location, and deduplicate postings."""
    request = state["request"]
    plan = state.get("search_plan")
    assert request is not None

    processed_ids = set(state.get("processed_tool_call_ids") or [])
    all_raw_postings: List[JobPosting] = list(state.get("raw_postings") or [])
    attempts: List[SearchAttemptRecord] = list(state.get("search_attempts") or [])
    providers_used = set(state.get("providers_used") or [])
    warnings = list(state.get("provider_warnings") or [])

    new_processed: List[str] = list(processed_ids)
    attempt_queries: List[str] = []
    attempt_raw_count = 0
    attempt_errors: List[str] = []
    attempt_provider = "arbeitnow"

    for msg in state.get("messages") or []:
        if not isinstance(msg, ToolMessage):
            continue
        tc_id = getattr(msg, "tool_call_id", None) or str(id(msg))
        if tc_id in processed_ids:
            continue
        new_processed.append(tc_id)

        try:
            payload = json.loads(msg.content) if isinstance(msg.content, str) else msg.content
        except (ValueError, TypeError):
            attempt_errors.append("Tool returned unparseable JSON payload.")
            continue

        if not isinstance(payload, dict):
            attempt_errors.append("Tool payload was not a JSON object.")
            continue

        provider_name = str(payload.get("provider") or "arbeitnow")
        attempt_provider = provider_name
        providers_used.add(provider_name)
        q_str = str(payload.get("query") or "")
        if q_str and q_str not in attempt_queries:
            attempt_queries.append(q_str)

        if payload.get("status") != "ok":
            err_msg = str(payload.get("message") or payload.get("error_type") or "Provider error")
            attempt_errors.append(err_msg)
            if err_msg not in warnings:
                warnings.append(err_msg)
            continue

        for warn in payload.get("warnings") or []:
            if warn and str(warn) not in warnings:
                warnings.append(str(warn))
        scope_note = payload.get("scope_note")
        if scope_note and str(scope_note) not in warnings:
            warnings.append(str(scope_note))

        for raw_item in payload.get("postings") or []:
            try:
                posting = JobPosting.model_validate(raw_item)
                all_raw_postings.append(posting)
                attempt_raw_count += 1
            except Exception:
                continue

    # Normalize all raw postings against the current request location and work_mode.
    effective_work_mode = plan.work_mode if plan else request.work_mode
    normalized_all = [
        normalize_job_posting(p, request.location, effective_work_mode)
        for p in all_raw_postings
    ]

    unique_all, duplicate_count = deduplicate_postings(normalized_all)
    relevant_postings = [p for p in unique_all if p.location_match]
    irrelevant_count = len(unique_all) - len(relevant_postings)

    attempt_num = plan.attempt_number if plan else (len(attempts) + 1)
    broadening_retries = int(state.get("broadening_retries") or 0)
    attempts.append(
        SearchAttemptRecord(
            attempt_number=attempt_num,
            provider=attempt_provider,
            query_terms=attempt_queries or (plan.query_terms if plan else [request.role]),
            location=plan.location if plan else request.location,
            broadened=broadening_retries > 0,
            broadening_note=plan.rationale if (plan and broadening_retries > 0) else None,
            raw_fetched=attempt_raw_count,
            relevant_found=len(relevant_postings),
            error="; ".join(attempt_errors) if attempt_errors else None,
        )
    )

    logger.info(
        "Normalize & dedup | attempt=%d raw=%d dup=%d unique_all=%d relevant=%d",
        attempt_num,
        len(all_raw_postings),
        duplicate_count,
        len(unique_all),
        len(relevant_postings),
    )

    return {
        "processed_tool_call_ids": new_processed,
        "raw_postings": all_raw_postings,
        "relevant_postings": relevant_postings,
        "duplicate_count": duplicate_count,
        "irrelevant_filtered_count": irrelevant_count,
        "search_attempts": attempts,
        "providers_used": sorted(providers_used),
        "provider_warnings": warnings,
    }
