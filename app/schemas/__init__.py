"""Pydantic data models for Talent Market Scout."""

from app.schemas.analysis import (
    AggregateAnalysis,
    BatchAnalysisResult,
    CompensationSummary,
    EmployerCount,
    MarketSnapshot,
    SkillFrequency,
)
from app.schemas.hiring import (
    ClarificationAnswerSet,
    ClarificationQuestion,
    ClarificationValidation,
    ClarityAssessment,
    HiringRequest,
    SearchAttemptRecord,
    SearchPlan,
    WorkMode,
)
from app.schemas.jobs import JobPosting, LocationScope, ProviderSearchResult, SalaryPeriod
from app.schemas.report import (
    ConfidenceLevel,
    DataQuality,
    HiringOutlook,
    HiringOutlookLabel,
    HiringRecommendations,
    MarketBrief,
    MarketInsight,
    RunNotes,
)

__all__ = [
    "AggregateAnalysis",
    "BatchAnalysisResult",
    "ClarificationAnswerSet",
    "ClarificationQuestion",
    "ClarificationValidation",
    "ClarityAssessment",
    "CompensationSummary",
    "ConfidenceLevel",
    "DataQuality",
    "EmployerCount",
    "HiringOutlook",
    "HiringOutlookLabel",
    "HiringRecommendations",
    "HiringRequest",
    "JobPosting",
    "LocationScope",
    "MarketBrief",
    "MarketInsight",
    "MarketSnapshot",
    "ProviderSearchResult",
    "RunNotes",
    "SalaryPeriod",
    "SearchAttemptRecord",
    "SearchPlan",
    "SkillFrequency",
    "WorkMode",
]
