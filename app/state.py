"""Typed LangGraph state definition for Talent Market Scout."""

from __future__ import annotations

from typing import Annotated, Any, Dict, List, Optional, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages

from app.schemas.analysis import AggregateAnalysis
from app.schemas.hiring import (
    ClarificationQuestion,
    ClarityAssessment,
    HiringRequest,
    SearchAttemptRecord,
    SearchPlan,
)
from app.schemas.jobs import JobPosting
from app.schemas.report import MarketBrief


class ScoutState(TypedDict, total=False):
    """Explicit typed state shared across all LangGraph nodes."""

    # Initial input and validated hiring request
    raw_request: Dict[str, Any]
    request: Optional[HiringRequest]
    thread_id: str

    # Clarification / Human-in-the-loop state
    clarity_assessment: Optional[ClarityAssessment]
    clarification_needed: bool
    questions_asked: List[str]
    pending_questions: List[ClarificationQuestion]
    answers_received: Dict[str, str]
    clarification_rounds: int
    assumptions: List[str]

    # Search planning and bounded tool-calling loop
    search_plan: Optional[SearchPlan]
    messages: Annotated[List[BaseMessage], add_messages]
    tool_cycles: int
    processed_tool_call_ids: List[str]
    search_attempts: List[SearchAttemptRecord]
    broadening_retries: int

    # Normalized & deduplicated posting datasets
    raw_postings: List[JobPosting]
    relevant_postings: List[JobPosting]
    duplicate_count: int
    irrelevant_filtered_count: int
    providers_used: List[str]
    provider_warnings: List[str]

    # Analysis & structured output
    analysis: Optional[AggregateAnalysis]
    market_brief: Optional[MarketBrief]
    json_report: Optional[str]
    markdown_report: Optional[str]
    error: Optional[str]
