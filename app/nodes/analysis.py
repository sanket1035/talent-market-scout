"""Market analysis node supporting >200-posting batch processing."""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from langchain_core.language_models.chat_models import BaseChatModel

from app.services.analysis import analyse_postings
from app.services.llm import extract_response_text
from app.state import ScoutState

logger = logging.getLogger("talent_market_scout.nodes.analysis")


def analyse_market_node(
    state: ScoutState,
    llm: Optional[BaseChatModel] = None,
    *,
    batch_size: int = 200,
) -> Dict[str, Any]:
    """Compute deterministic market statistics (batched when >200 postings)."""
    request = state["request"]
    assert request is not None

    relevant = list(state.get("relevant_postings") or [])
    raw_count = len(state.get("raw_postings") or [])
    dup_count = int(state.get("duplicate_count") or 0)
    irrelevant_count = int(state.get("irrelevant_filtered_count") or 0)
    providers_used = list(state.get("providers_used") or ["arbeitnow"])

    analysis = analyse_postings(
        relevant,
        raw_postings_count=raw_count,
        duplicate_postings_count=dup_count,
        irrelevant_filtered_count=irrelevant_count,
        request=request,
        providers_used=providers_used,
        batch_size=batch_size,
    )

    # Carry forward provider warnings without duplicating.
    merged_warnings = list(analysis.warnings)
    for w in state.get("provider_warnings") or []:
        if w and w not in merged_warnings:
            merged_warnings.append(w)

    batch_notes = list(analysis.batch_notes)
    if llm is not None and analysis.batch_count > 1:
        try:
            resp = llm.invoke(
                "Summarize the key cross-batch observation in 1 concise sentence without changing any numbers:\n"
                + "\n".join(batch_notes)
            )
            text = extract_response_text(resp.content)
            if text:
                batch_notes.append(f"Merged batch synthesis: {text}")
        except Exception as exc:
            logger.warning("LLM batch synthesis skipped (%s).", type(exc).__name__)

    updated_analysis = analysis.model_copy(
        update={
            "warnings": merged_warnings,
            "batch_notes": batch_notes,
        }
    )

    logger.info(
        "Analysis complete | relevant=%d batches=%d disclosed_salary=%d",
        updated_analysis.snapshot.unique_relevant_count,
        updated_analysis.batch_count,
        updated_analysis.compensation.disclosed_count,
    )
    return {"analysis": updated_analysis}
