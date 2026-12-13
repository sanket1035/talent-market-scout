"""Final Pydantic schemas for the Talent Market Brief."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, model_validator

from app.schemas.analysis import CompensationSummary, MarketSnapshot, SkillFrequency
from app.schemas.hiring import SearchAttemptRecord


ConfidenceLevel = Literal["High", "Medium", "Low"]
HiringOutlookLabel = Literal["Favourable", "Competitive", "Hard to fill"]


class MarketInsight(BaseModel):
    """Evidence-backed market insight with bounded confidence and posting count."""

    finding: str = Field(..., min_length=5)
    confidence: ConfidenceLevel
    posting_count: int = Field(..., ge=0)
    evidence_basis: str = Field(..., min_length=5)


class HiringRecommendations(BaseModel):
    """Actionable recruiting recommendations derived strictly from observed evidence."""

    suggested_title: str = Field(..., min_length=1)
    salary_band: Optional[str] = Field(
        default=None,
        description="Recommended salary band ONLY when sufficient consistent salary evidence exists.",
    )
    skills_to_emphasize: List[str] = Field(default_factory=list)
    caveats: List[str] = Field(default_factory=list)


class HiringOutlook(BaseModel):
    """Single directional hiring outlook with a concise one-line rationale."""

    label: HiringOutlookLabel
    reason: str = Field(..., min_length=5)


class RunNotes(BaseModel):
    """Full execution audit trail for transparency and reproducibility."""

    questions_asked: List[str] = Field(default_factory=list)
    answers_received: Dict[str, str] = Field(default_factory=dict)
    raw_postings_count: int = Field(default=0, ge=0)
    unique_postings_count: int = Field(default=0, ge=0)
    search_attempts: List[SearchAttemptRecord] = Field(default_factory=list)
    providers_used: List[str] = Field(default_factory=list)
    assumptions: List[str] = Field(default_factory=list)
    limitations: List[str] = Field(default_factory=list)


class DataQuality(BaseModel):
    """Data-quality diagnostics and batch traceability."""

    coverage_summary: str
    warnings: List[str] = Field(default_factory=list)
    batch_count: int = Field(default=1, ge=1)
    total_analysed_in_batches: int = Field(default=0, ge=0)


class MarketBrief(BaseModel):
    """Validated final market brief consumed by JSON and Markdown renderers."""

    role: str = Field(..., min_length=1)
    location: str = Field(..., min_length=1)
    scope: str = Field(..., min_length=1)
    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    summary: str = Field(..., min_length=10)
    market_snapshot: MarketSnapshot
    compensation: CompensationSummary
    top_skills: List[SkillFrequency] = Field(default_factory=list)
    insights: List[MarketInsight] = Field(..., min_length=1)
    recommendations: HiringRecommendations
    hiring_outlook: HiringOutlook
    run_notes: RunNotes
    data_quality: DataQuality

    @model_validator(mode="after")
    def _validate_consistency(self) -> "MarketBrief":
        if self.run_notes.raw_postings_count != self.market_snapshot.raw_postings_count:
            raise ValueError("run_notes.raw_postings_count must match market_snapshot.raw_postings_count")
        if self.run_notes.unique_postings_count != self.market_snapshot.unique_relevant_count:
            raise ValueError("run_notes.unique_postings_count must match market_snapshot.unique_relevant_count")
        if self.compensation.disclosed_count == 0 and self.recommendations.salary_band is not None:
            raise ValueError("recommendations.salary_band must be None when no salary data is disclosed")
        return self
