"""Provider-independent schemas for normalized job postings."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


SalaryPeriod = Literal["hourly", "monthly", "annual", "unknown"]
LocationScope = Literal["local", "remote", "hybrid", "unknown"]


class JobPosting(BaseModel):
    """Normalized job posting mapped from a public job API provider."""

    provider: str = Field(..., min_length=1)
    provider_job_id: Optional[str] = None
    title: str = Field(..., min_length=1)
    normalized_title: Optional[str] = None
    company: Optional[str] = None
    location: Optional[str] = None
    normalized_location: Optional[str] = None
    location_scope: LocationScope = "unknown"
    location_match: bool = False
    location_match_reason: Optional[str] = None
    description: str = ""
    tags: List[str] = Field(default_factory=list)
    normalized_skills: List[str] = Field(default_factory=list)
    salary_min: Optional[float] = Field(default=None, ge=0)
    salary_max: Optional[float] = Field(default=None, ge=0)
    salary_currency: Optional[str] = None
    salary_period: SalaryPeriod = "unknown"
    posted_at: Optional[datetime] = None
    employment_type: Optional[str] = None
    remote: Optional[bool] = None
    source_url: Optional[str] = None
    fetched_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    raw_metadata: Dict[str, Any] = Field(default_factory=dict)


class ProviderSearchResult(BaseModel):
    """Standard return payload from any job provider adapter."""

    provider: str
    postings: List[JobPosting] = Field(default_factory=list)
    total_fetched: int = Field(default=0, ge=0)
    pages_fetched: int = Field(default=0, ge=0)
    has_more: bool = False
    warnings: List[str] = Field(default_factory=list)
    scope_note: Optional[str] = None
