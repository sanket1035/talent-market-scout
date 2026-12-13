"""Intake validation and request clarity assessment nodes."""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional

from langchain_core.language_models.chat_models import BaseChatModel

from app.schemas.hiring import ClarificationQuestion, ClarityAssessment, HiringRequest
from app.state import ScoutState

logger = logging.getLogger("talent_market_scout.nodes.intake")

_GENERIC_ROLES = {
    "engineer",
    "developer",
    "programmer",
    "analyst",
    "manager",
    "consultant",
    "specialist",
    "associate",
    "designer",
    "architect",
    "lead",
    "director",
    "intern",
    "coordinator",
    "technician",
    "administrator",
    "officer",
}

_BROAD_LOCATIONS = {
    "texas",
    "california",
    "florida",
    "illinois",
    "ohio",
    "usa",
    "us",
    "united states",
    "india",
    "germany",
    "deutschland",
    "uk",
    "united kingdom",
    "canada",
    "australia",
    "europe",
    "asia",
    "apac",
    "emea",
    "latam",
    "north america",
}


def _deterministic_clarity_check(request: HiringRequest) -> ClarityAssessment:
    """Assess whether role and location are specific enough to run a targeted search."""
    role_tokens = [t for t in re.findall(r"[a-z0-9\+\#]+", request.role.lower()) if t]
    loc_clean = " ".join(request.location.strip().lower().split())

    questions: List[ClarificationQuestion] = []
    reasons: List[str] = []

    is_generic_role = len(role_tokens) == 1 and role_tokens[0] in _GENERIC_ROLES
    if not is_generic_role and len(role_tokens) <= 2:
        # Catch e.g. "Senior Engineer" or "Junior Analyst" without a functional domain.
        non_level_tokens = [
            t for t in role_tokens if t not in {"junior", "mid", "mid-level", "senior", "lead", "staff", "principal"}
        ]
        if len(non_level_tokens) == 1 and non_level_tokens[0] in _GENERIC_ROLES:
            is_generic_role = True

    if is_generic_role:
        reasons.append(f"role '{request.role}' spans multiple unrelated disciplines")
        questions.append(
            ClarificationQuestion(
                field="discipline",
                question=f"Which specific discipline or specialization do you mean for '{request.role}' (e.g., Software, Data, DevOps, Mechanical, Civil)?",
                why_it_matters="Different engineering/analyst specializations compete in completely separate talent pools and skill sets.",
            )
        )

    is_broad_location = loc_clean in _BROAD_LOCATIONS and request.work_mode != "remote"
    if is_broad_location:
        reasons.append(f"location '{request.location}' covers a broad state/country without a target metro or remote preference")
        questions.append(
            ClarificationQuestion(
                field="location_detail",
                question=f"Should we target a specific city/metro in {request.location} (e.g., Austin, Dallas, Houston) or include remote roles across {request.location}?",
                why_it_matters="Hiring competition and compensation benchmarks vary substantially between metro hubs and statewide/remote searches.",
            )
        )

    if (is_generic_role or is_broad_location) and not request.seniority and len(questions) < 3:
        reasons.append("seniority is unspecified")
        questions.append(
            ClarificationQuestion(
                field="seniority",
                question="What seniority level are you targeting (e.g., junior, mid-level, senior)?",
                why_it_matters="Seniority determines title variants, required skill depth, and realistic salary expectations.",
            )
        )

    if questions:
        return ClarityAssessment(
            is_clear=False,
            reason="; ".join(reasons).capitalize() + ".",
            questions=questions[:3],
        )

    return ClarityAssessment(
        is_clear=True,
        reason=f"Role '{request.role}' and location '{request.location}' are sufficiently specific to plan a market search.",
        questions=[],
    )


def intake_request_node(state: ScoutState) -> Dict[str, Any]:
    """Validate incoming hiring request payload and initialize workflow state."""
    raw = state.get("raw_request") or {}
    request = HiringRequest.model_validate(raw)
    logger.info("Intake validated | role=%r location=%r work_mode=%s", request.role, request.location, request.work_mode)
    return {
        "request": request,
        "clarification_needed": False,
        "questions_asked": [],
        "pending_questions": [],
        "answers_received": {},
        "clarification_rounds": 0,
        "assumptions": [],
        "tool_cycles": 0,
        "processed_tool_call_ids": [],
        "search_attempts": [],
        "broadening_retries": 0,
        "raw_postings": [],
        "relevant_postings": [],
        "duplicate_count": 0,
        "irrelevant_filtered_count": 0,
        "providers_used": [],
        "provider_warnings": [],
        "error": None,
    }


def assess_clarity_node(state: ScoutState, llm: Optional[BaseChatModel] = None) -> Dict[str, Any]:
    """Decide whether human clarification is needed before planning the job search."""
    request = state["request"]
    assert request is not None

    assessment = _deterministic_clarity_check(request)

    # When deterministic check identifies ambiguity, optionally refine question wording with Gemini
    # while keeping clear requests strictly fast-path (no unnecessary pause).
    if not assessment.is_clear and llm is not None:
        try:
            structured_llm = llm.with_structured_output(ClarityAssessment)
            prompt = (
                "You are a Joveo recruitment market analyst. The hiring request below is ambiguous.\n"
                f"Request: role={request.role!r}, location={request.location!r}, "
                f"seniority={request.seniority!r}, work_mode={request.work_mode!r}.\n"
                f"Detected gaps: {assessment.reason}\n"
                "Return is_clear=False and 1 to 3 concise, focused clarification questions "
                "using fields from ['discipline', 'location_detail', 'seniority', 'work_mode']."
            )
            llm_assessment = structured_llm.invoke(prompt)
            if isinstance(llm_assessment, ClarityAssessment) and not llm_assessment.is_clear and llm_assessment.questions:
                assessment = ClarityAssessment(
                    is_clear=False,
                    reason=llm_assessment.reason,
                    questions=llm_assessment.questions[:3],
                )
        except Exception as exc:
            logger.warning("LLM clarity refinement skipped (%s); using deterministic questions.", type(exc).__name__)

    logger.info("Clarity assessment | is_clear=%s questions=%d", assessment.is_clear, len(assessment.questions))
    return {
        "clarity_assessment": assessment,
        "clarification_needed": not assessment.is_clear,
        "pending_questions": assessment.questions if not assessment.is_clear else [],
    }
