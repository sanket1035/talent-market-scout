"""Search planning and bounded broadening nodes."""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage

from app.schemas.hiring import HiringRequest, SearchPlan
from app.state import ScoutState

logger = logging.getLogger("talent_market_scout.nodes.planning")


def _default_title_variants(request: HiringRequest) -> List[str]:
    role = request.role.strip()
    variants = [role]
    lower = role.lower()
    if request.seniority and request.seniority.lower() not in lower:
        variants.append(f"{request.seniority} {role}")

    if "data analyst" in lower:
        variants.extend(["Business Data Analyst", "Analytics Analyst"])
    elif "software engineer" in lower:
        variants.extend(["Software Developer", "Backend Engineer"])
    elif "data engineer" in lower:
        variants.extend(["Analytics Engineer", "ETL Engineer"])
    elif "engineer" in lower and len(role.split()) > 1:
        variants.append(role.replace("Engineer", "Developer") if "Engineer" in role else f"{role} Developer")

    deduped: List[str] = []
    for v in variants:
        if v not in deduped:
            deduped.append(v)
    return deduped[:4]


def _build_fetch_instruction(plan: SearchPlan) -> str:
    terms_str = ", ".join(f'"{t}"' for t in plan.query_terms)
    return (
        f"Execute search attempt #{plan.attempt_number}.\n"
        f"Search terms available for `search_public_jobs`: [{terms_str}].\n"
        f"Target location: '{plan.location}', work_mode: '{plan.work_mode}', "
        f"target_postings: {plan.target_postings}.\n"
        f"Strategy rationale: {plan.rationale}\n"
        "Call `search_public_jobs` with the single best query term first (1 call with page=1, page_size=50) "
        "to conserve API call quotas. Only make a 2nd call if the first call returns an error or 0 postings, "
        "then summarize what was retrieved without inventing any jobs."
    )


def plan_search_node(state: ScoutState, llm: Optional[BaseChatModel] = None) -> Dict[str, Any]:
    """Generate an initial SearchPlan (LLM-assisted with deterministic fallback)."""
    request = state["request"]
    assert request is not None

    plan = SearchPlan(
        query_terms=_default_title_variants(request),
        location=request.location,
        work_mode=request.work_mode,
        target_postings=request.target_postings,
        date_range_days=request.date_range_days,
        rationale=f"Target '{request.role}' and closely related title variants in '{request.location}'.",
        broadening_strategy="If results are sparse, broaden to adjacent role keywords and relax optional work_mode/seniority filters while preserving geographic scope.",
        attempt_number=1,
    )

    if llm is not None:
        try:
            structured_llm = llm.with_structured_output(SearchPlan)
            prompt = (
                "Create a concise SearchPlan for public job-board API retrieval.\n"
                f"Role: {request.role}\n"
                f"Location: {request.location}\n"
                f"Seniority: {request.seniority}\n"
                f"Work mode: {request.work_mode}\n"
                f"Target postings: {request.target_postings}\n"
                f"Date range days: {request.date_range_days}\n"
                "Provide 2-4 realistic job title variants in query_terms, preserve the target location, "
                "and set attempt_number=1."
            )
            llm_plan = structured_llm.invoke(prompt)
            if isinstance(llm_plan, SearchPlan) and llm_plan.query_terms:
                plan = llm_plan.model_copy(
                    update={
                        "location": request.location,
                        "work_mode": request.work_mode,
                        "target_postings": request.target_postings,
                        "date_range_days": request.date_range_days,
                        "attempt_number": 1,
                    }
                )
        except Exception as exc:
            logger.warning("LLM search planning failed (%s); using deterministic SearchPlan.", type(exc).__name__)

    logger.info("SearchPlan ready | attempt=1 terms=%s location=%r", plan.query_terms, plan.location)
    return {
        "search_plan": plan,
        "tool_cycles": 0,
        "messages": [HumanMessage(content=_build_fetch_instruction(plan))],
    }


def broaden_search_node(state: ScoutState) -> Dict[str, Any]:
    """Broaden query terms/filters after insufficient postings (strictly capped at 2 retries)."""
    request = state["request"]
    prev_plan = state.get("search_plan")
    assert request is not None

    next_retry = int(state.get("broadening_retries") or 0) + 1
    attempt_num = min(3, next_retry + 1)
    assumptions = list(state.get("assumptions") or [])

    role = request.role.strip()
    tokens = [t for t in re.findall(r"[a-zA-Z0-9\+\#]+", role) if t]

    if next_retry == 1:
        # Retry 1: broader functional title variants / drop seniority prefix if present.
        broad_terms: List[str] = []
        if len(tokens) >= 2:
            # e.g., "Senior Data Analyst" -> "Data Analyst", "Analyst", "Data"
            no_seniority = " ".join(
                t for t in tokens if t.lower() not in {"junior", "mid", "mid-level", "senior", "lead", "staff", "principal"}
            )
            if no_seniority:
                broad_terms.append(no_seniority)
            broad_terms.append(tokens[-1])
        else:
            broad_terms.append(role)
        if "analyst" in role.lower():
            broad_terms.extend(["Business Intelligence", "Data"])
        elif "engineer" in role.lower():
            broad_terms.extend(["Developer", "Engineer"])
        new_work_mode = "any" if request.work_mode != "any" else request.work_mode
        note = (
            f"Broadening retry 1: expanded title keywords to {broad_terms[:4]} and "
            f"set work_mode={new_work_mode} while preserving target location '{request.location}'."
        )
    else:
        # Retry 2: inspect additional domain keywords while still checking location relevance.
        core_term = tokens[-1] if tokens else role
        broad_terms = [tokens[0], "Analytics" if "analyst" in role.lower() else "Engineering", core_term, role]
        new_work_mode = "any"
        note = (
            f"Broadening retry 2 (final): expanded to broader domain keywords {broad_terms[:3]} "
            f"to maximize coverage without fabricating local matches."
        )

    already_tried = {
        term.lower()
        for att in (state.get("search_attempts") or [])
        for term in att.query_terms
    }

    deduped_terms: List[str] = []
    for term in broad_terms:
        if term and term not in deduped_terms and term.lower() not in already_tried:
            deduped_terms.append(term)
    if not deduped_terms:
        for term in broad_terms:
            if term and term not in deduped_terms:
                deduped_terms.append(term)

    if note not in assumptions:
        assumptions.append(note)

    new_plan = SearchPlan(
        query_terms=deduped_terms[:4],
        location=request.location,
        work_mode=new_work_mode,
        target_postings=request.target_postings,
        date_range_days=request.date_range_days,
        rationale=note,
        broadening_strategy=prev_plan.broadening_strategy if prev_plan else "Controlled query broadening.",
        attempt_number=attempt_num,
    )

    logger.info("Broadening search | retry=%d attempt=%d terms=%s", next_retry, attempt_num, new_plan.query_terms)
    return {
        "broadening_retries": next_retry,
        "search_plan": new_plan,
        "tool_cycles": 0,
        "assumptions": assumptions,
        "messages": [HumanMessage(content=_build_fetch_instruction(new_plan))],
    }
