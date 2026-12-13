"""Human-in-the-loop clarification interrupt and answer validation nodes."""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List

from langgraph.types import interrupt

from app.schemas.hiring import ClarificationQuestion, HiringRequest
from app.state import ScoutState

logger = logging.getLogger("talent_market_scout.nodes.clarification")

_VAGUE_ANSWERS = {
    "",
    "any",
    "anything",
    "not sure",
    "unsure",
    "idk",
    "i don't know",
    "dont know",
    "don't know",
    "whatever",
    "na",
    "n/a",
    "none",
    "no preference",
    "flexible",
}

_MAX_CLARIFICATION_ROUNDS = 2
_MAX_TOTAL_QUESTIONS = 3


def _normalize_resume_answers(
    resume_value: Any,
    pending_questions: List[ClarificationQuestion],
) -> Dict[str, str]:
    """Convert resume payload (dict, list, or plain string) into field-keyed answers."""
    answers: Dict[str, str] = {}
    if isinstance(resume_value, dict):
        if "answers" in resume_value and isinstance(resume_value["answers"], dict):
            resume_value = resume_value["answers"]
        for k, v in resume_value.items():
            answers[str(k).strip()] = str(v).strip() if v is not None else ""
        return answers

    if isinstance(resume_value, list):
        for idx, q in enumerate(pending_questions):
            val = resume_value[idx] if idx < len(resume_value) else ""
            answers[q.field] = str(val).strip()
        return answers

    if isinstance(resume_value, str):
        text = resume_value.strip()
        if pending_questions:
            answers[pending_questions[0].field] = text
        else:
            answers["clarification"] = text
        return answers

    return answers


def clarify_request_node(state: ScoutState) -> Dict[str, Any]:
    """Pause execution using LangGraph interrupt() to collect human clarification answers."""
    pending = list(state.get("pending_questions") or [])
    assessment = state.get("clarity_assessment")
    current_round = int(state.get("clarification_rounds") or 0) + 1

    payload = {
        "round": current_round,
        "reason": assessment.reason if assessment else "Additional hiring details are needed.",
        "questions": [q.model_dump() for q in pending],
    }

    # Graph pauses here and returns __interrupt__ until resumed with Command(resume=...).
    resume_value = interrupt(payload)

    new_answers = _normalize_resume_answers(resume_value, pending)
    merged_answers = dict(state.get("answers_received") or {})
    merged_answers.update(new_answers)

    asked = list(state.get("questions_asked") or [])
    for q in pending:
        if q.question not in asked:
            asked.append(q.question)

    logger.info("Clarification resumed | round=%d answers_count=%d", current_round, len(new_answers))
    return {
        "answers_received": merged_answers,
        "questions_asked": asked,
        "clarification_rounds": current_round,
    }


def validate_clarification_node(state: ScoutState) -> Dict[str, Any]:
    """Validate clarification responses, update HiringRequest, or schedule at most one follow-up."""
    request = state["request"]
    assert request is not None

    pending = list(state.get("pending_questions") or [])
    answers = dict(state.get("answers_received") or {})
    asked = list(state.get("questions_asked") or [])
    rounds = int(state.get("clarification_rounds") or 0)
    assumptions = list(state.get("assumptions") or [])

    updated_data = request.model_dump()
    vague_questions: List[ClarificationQuestion] = []

    for q in pending:
        raw_ans = (answers.get(q.field) or answers.get(q.question) or "").strip()
        cleaned_lower = " ".join(raw_ans.lower().split())

        if cleaned_lower in _VAGUE_ANSWERS:
            vague_questions.append(q)
            continue

        if q.field == "discipline":
            role_now = updated_data["role"]
            if raw_ans.lower() not in role_now.lower():
                if role_now.lower() in {"engineer", "developer", "analyst", "manager", "consultant"}:
                    updated_data["role"] = f"{raw_ans} {role_now}".strip()
                else:
                    updated_data["role"] = raw_ans
        elif q.field == "location_detail":
            if "remote" in cleaned_lower and len(cleaned_lower.split()) <= 3:
                updated_data["work_mode"] = "remote"
                if "remote" not in updated_data["location"].lower():
                    updated_data["location"] = f"{updated_data['location']} (Remote)"
            else:
                updated_data["location"] = raw_ans
        elif q.field == "seniority":
            updated_data["seniority"] = raw_ans
        elif q.field == "work_mode":
            if "remote" in cleaned_lower:
                updated_data["work_mode"] = "remote"
            elif "hybrid" in cleaned_lower:
                updated_data["work_mode"] = "hybrid"
            elif "onsite" in cleaned_lower or "on-site" in cleaned_lower:
                updated_data["work_mode"] = "onsite"
            else:
                updated_data["work_mode"] = "any"
        else:
            # Handle combined free-text answer if user supplied one string.
            if len(raw_ans.split()) >= 2:
                assumptions.append(f"User clarification ({q.field}): {raw_ans}")

    # Also inspect any direct free-text keys not matching pending fields.
    if not pending and answers:
        for key, val in answers.items():
            if val and f"{key}: {val}" not in assumptions:
                assumptions.append(f"User provided {key}: {val}")

    remaining_budget = _MAX_TOTAL_QUESTIONS - len(asked)
    can_followup = bool(vague_questions) and rounds < _MAX_CLARIFICATION_ROUNDS and remaining_budget > 0

    if can_followup:
        target_q = vague_questions[0]
        followup = ClarificationQuestion(
            field=target_q.field,
            question=(
                f"To narrow the search accurately, could you specify one concrete choice for "
                f"{target_q.field.replace('_', ' ')}? (e.g., skip or reply 'default' to use broad assumptions)"
            ),
            why_it_matters=target_q.why_it_matters,
        )
        # If user already saw the max follow-up style or replied explicitly, we only ask once.
        logger.info("Clarification validation requesting 1 follow-up for %s", target_q.field)
        return {
            "request": HiringRequest.model_validate(updated_data),
            "pending_questions": [followup],
            "clarification_needed": True,
            "assumptions": assumptions,
        }

    # Record explicit assumptions for any remaining vague answers when budget is spent.
    for vq in vague_questions:
        msg = (
            f"Clarification for '{vq.field}' remained unspecified/vague; "
            f"proceeded with broad interpretation of '{updated_data.get('role')}' in '{updated_data.get('location')}'."
        )
        if msg not in assumptions:
            assumptions.append(msg)

    # Clean whitespace in updated role.
    updated_data["role"] = re.sub(r"\s+", " ", updated_data["role"]).strip()
    updated_request = HiringRequest.model_validate(updated_data)

    return {
        "request": updated_request,
        "pending_questions": [],
        "clarification_needed": False,
        "assumptions": assumptions,
    }
