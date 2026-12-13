"""Schemas for deterministic and batch-merged market analysis."""

from __future__ import annotations

from typing import Dict, List, Optional

from pydantic import BaseModel, Field


class EmployerCount(BaseModel):
    """Hiring employer frequency entry."""

    company: str
    posting_count: int = Field(..., ge=1)


class SkillFrequency(BaseModel):
    """Skill demand count and share across unique relevant postings."""

    skill: str
    posting_count: int = Field(..., ge=1)
    percentage: float = Field(..., ge=0.0, le=100.0)


class CompensationSummary(BaseModel):
    """Deterministic salary statistics in a single consistent currency and period."""

    currency: Optional[str] = None
    period: Optional[str] = None
    min_salary: Optional[float] = Field(default=None, ge=0)
    max_salary: Optional[float] = Field(default=None, ge=0)
    median_salary: Optional[float] = Field(default=None, ge=0)
    p25_salary: Optional[float] = Field(default=None, ge=0)
    p75_salary: Optional[float] = Field(default=None, ge=0)
    disclosed_count: int = Field(default=0, ge=0)
    disclosed_percentage: float = Field(default=0.0, ge=0.0, le=100.0)
    excluded_mixed_count: int = Field(default=0, ge=0)
    caveats: List[str] = Field(default_factory=list)


class MarketSnapshot(BaseModel):
    """Volume, recency, and employer concentration metrics."""

    raw_postings_count: int = Field(default=0, ge=0)
    duplicate_postings_count: int = Field(default=0, ge=0)
    irrelevant_filtered_count: int = Field(default=0, ge=0)
    unique_relevant_count: int = Field(default=0, ge=0)
    within_date_window_count: int = Field(default=0, ge=0)
    date_coverage_note: str = ""
    top_employers: List[EmployerCount] = Field(default_factory=list)
    providers_used: List[str] = Field(default_factory=list)
    location_scope_breakdown: Dict[str, int] = Field(default_factory=dict)


class BatchAnalysisResult(BaseModel):
    """Intermediate analysis summary for a batch of up to 200 postings."""

    batch_index: int = Field(..., ge=0)
    posting_count: int = Field(..., ge=0, le=200)
    employer_counts: Dict[str, int] = Field(default_factory=dict)
    skill_counts: Dict[str, int] = Field(default_factory=dict)
    salary_disclosed_count: int = Field(default=0, ge=0)
    qualitative_note: str = ""


class AggregateAnalysis(BaseModel):
    """Complete deterministic + merged market analysis prior to final report generation."""

    snapshot: MarketSnapshot
    compensation: CompensationSummary
    top_skills: List[SkillFrequency] = Field(default_factory=list)
    batch_count: int = Field(default=1, ge=1)
    total_analysed_in_batches: int = Field(default=0, ge=0)
    batch_notes: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
