"""Schemas for hiring intake, clarification, and search planning."""

from __future__ import annotations

from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator


WorkMode = Literal["remote", "hybrid", "onsite", "any"]


class HiringRequest(BaseModel):
    """Normalized hiring intake request provided by a Joveo CSM or employer."""

    role: str = Field(..., min_length=1, description="Target job role or title.")
    location: str = Field(..., min_length=1, description="Target city, region, country, or remote scope.")
    seniority: Optional[str] = Field(default=None, description="Optional seniority level, e.g., junior, mid-level, senior.")
    work_mode: WorkMode = Field(default="any", description="Preferred work mode filter.")
    employment_type: Optional[str] = Field(default=None, description="Optional employment type, e.g., Full Time, Contract.")
    currency: Optional[str] = Field(default=None, description="Preferred reporting currency code, e.g., USD, EUR, INR.")
    target_postings: int = Field(default=25, ge=1, le=500, description="Desired minimum relevant postings.")
    date_range_days: int = Field(default=30, ge=1, le=365, description="Preferred recency window in days.")

    @field_validator("role", "location")
    @classmethod
    def _strip_non_empty(cls, value: str) -> str:
        cleaned = " ".join(value.strip().split())
        if not cleaned:
            raise ValueError("Field must not be empty or whitespace.")
        return cleaned

    @field_validator("seniority", "employment_type", "currency")
    @classmethod
    def _clean_optional(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = " ".join(value.strip().split())
        return cleaned or None


class ClarificationQuestion(BaseModel):
    """Focused question asked when the hiring request is ambiguous."""

    field: str = Field(..., min_length=1, description="Field or aspect being clarified.")
    question: str = Field(..., min_length=5, description="Concise question for the user.")
    why_it_matters: str = Field(..., min_length=5, description="How the answer improves market targeting.")


class ClarityAssessment(BaseModel):
    """Structured outcome of assessing whether clarification is needed."""

    is_clear: bool = Field(..., description="True when the request is specific enough to search directly.")
    reason: str = Field(..., description="Why the request is clear or ambiguous.")
    questions: List[ClarificationQuestion] = Field(
        default_factory=list,
        max_length=3,
        description="1-3 targeted questions when clarification is required.",
    )


class ClarificationAnswerSet(BaseModel):
    """Answers collected from the user during interrupt/resume."""

    answers: Dict[str, str] = Field(default_factory=dict)


class ClarificationValidation(BaseModel):
    """Validation result after reviewing user clarification answers."""

    sufficient: bool = Field(..., description="Whether answers provide enough signal to proceed.")
    needs_followup: bool = Field(default=False, description="True only if answers are empty/vague and budget remains.")
    followup_questions: List[ClarificationQuestion] = Field(default_factory=list, max_length=2)
    resolved_updates: Dict[str, str] = Field(default_factory=dict)
    assumptions: List[str] = Field(default_factory=list)


class SearchPlan(BaseModel):
    """Structured search strategy produced before calling job-search tools."""

    query_terms: List[str] = Field(..., min_length=1, max_length=6, description="Primary title and keyword variants.")
    location: str = Field(..., min_length=1, description="Target search location.")
    work_mode: WorkMode = Field(default="any")
    target_postings: int = Field(default=25, ge=1, le=500)
    date_range_days: int = Field(default=30, ge=1, le=365)
    rationale: str = Field(..., min_length=5)
    broadening_strategy: str = Field(..., min_length=5)
    attempt_number: int = Field(default=1, ge=1, le=3)


class SearchAttemptRecord(BaseModel):
    """Traceable log of each search attempt and broadening step."""

    attempt_number: int = Field(..., ge=1, le=3)
    provider: str
    query_terms: List[str]
    location: str
    broadened: bool = False
    broadening_note: Optional[str] = None
    raw_fetched: int = Field(default=0, ge=0)
    relevant_found: int = Field(default=0, ge=0)
    error: Optional[str] = None
