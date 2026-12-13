"""Deterministic market aggregation, >200 batch processing, confidence, and outlook rules."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

from app.schemas.analysis import (
    AggregateAnalysis,
    BatchAnalysisResult,
    EmployerCount,
    MarketSnapshot,
    SkillFrequency,
)
from app.schemas.hiring import HiringRequest
from app.schemas.jobs import JobPosting
from app.schemas.report import ConfidenceLevel, HiringOutlook, HiringOutlookLabel
from app.services.compensation import analyze_compensation

# Central documented confidence thresholds.
HIGH_CONFIDENCE_MIN_POSTINGS = 20
MEDIUM_CONFIDENCE_MIN_POSTINGS = 6


def determine_confidence(
    posting_count: int,
    *,
    has_salary_evidence: bool = True,
    require_salary: bool = False,
    location_coverage_strong: bool = True,
) -> ConfidenceLevel:
    """Assign bounded confidence tag based strictly on evidence volume and quality."""
    if require_salary and not has_salary_evidence:
        return "Low"
    if not location_coverage_strong and posting_count < HIGH_CONFIDENCE_MIN_POSTINGS:
        return "Low"
    if posting_count >= HIGH_CONFIDENCE_MIN_POSTINGS and location_coverage_strong:
        return "High"
    if posting_count >= MEDIUM_CONFIDENCE_MIN_POSTINGS:
        return "Medium"
    return "Low"


def determine_hiring_outlook(
    snapshot: MarketSnapshot,
    top_skills: List[SkillFrequency],
    *,
    requested_seniority: Optional[str] = None,
) -> Tuple[HiringOutlookLabel, str]:
    """Derive one directional hiring outlook strictly from observed demand signals."""
    relevant = snapshot.unique_relevant_count
    employer_count = len(snapshot.top_employers)
    top_skill_share = top_skills[0].percentage if top_skills else 0.0
    seniority_lower = (requested_seniority or "").lower()
    is_senior_plus = any(k in seniority_lower for k in ("senior", "staff", "principal", "lead", "director"))

    if relevant == 0:
        return (
            "Hard to fill",
            "0 location-relevant postings were found in the configured public feed; local supply/demand cannot be verified and targeted sourcing is likely required.",
        )

    if relevant >= 25 or (employer_count >= 8 and top_skill_share >= 40.0) or (is_senior_plus and relevant >= 10):
        return (
            "Competitive",
            f"{relevant} active relevant postings across {employer_count} employers indicate strong competing demand for overlapping skills (job-ad volume reflects demand, not candidate supply).",
        )

    if relevant < 5 and is_senior_plus:
        return (
            "Hard to fill",
            f"Only {relevant} relevant posting(s) observed for a senior profile; niche specialization typically limits active applicant pipelines.",
        )

    if relevant >= 5:
        return (
            "Favourable",
            f"Moderate competing demand ({relevant} relevant postings across {employer_count} employers) suggests manageable ad competition, though candidate supply is not directly measured.",
        )

    return (
        "Competitive",
        f"Limited sample ({relevant} relevant postings) from available public feeds; treat hiring competition as uncertain and verify local job boards.",
    )


def _summarize_batch(batch_index: int, postings: List[JobPosting]) -> BatchAnalysisResult:
    emp_counts: Counter[str] = Counter()
    skill_counts: Counter[str] = Counter()
    salary_count = 0

    for posting in postings:
        if posting.company:
            emp_counts[posting.company] += 1
        # Skills in normalized_skills are already unique per posting.
        for skill in set(posting.normalized_skills):
            skill_counts[skill] += 1
        if posting.salary_min is not None or posting.salary_max is not None or (
            isinstance(posting.raw_metadata, dict) and posting.raw_metadata.get("raw_salary")
        ):
            salary_count += 1

    note = (
        f"Batch {batch_index + 1}: analysed {len(postings)} postings "
        f"across {len(emp_counts)} named employers."
    )
    return BatchAnalysisResult(
        batch_index=batch_index,
        posting_count=len(postings),
        employer_counts=dict(emp_counts),
        skill_counts=dict(skill_counts),
        salary_disclosed_count=salary_count,
        qualitative_note=note,
    )


def analyse_postings(
    relevant_postings: List[JobPosting],
    *,
    raw_postings_count: int,
    duplicate_postings_count: int,
    irrelevant_filtered_count: int,
    request: HiringRequest,
    providers_used: List[str],
    batch_size: int = 200,
    now_utc: Optional[datetime] = None,
) -> AggregateAnalysis:
    """Run deterministic aggregation (batched when >200 postings) and compensation analysis."""
    reference_now = now_utc or datetime.now(timezone.utc)
    cutoff = reference_now - timedelta(days=request.date_range_days)

    batches: List[List[JobPosting]] = []
    if len(relevant_postings) > batch_size:
        for i in range(0, len(relevant_postings), batch_size):
            batches.append(relevant_postings[i : i + batch_size])
    else:
        batches.append(relevant_postings)

    batch_results = [_summarize_batch(idx, chunk) for idx, chunk in enumerate(batches)]

    merged_employers: Counter[str] = Counter()
    merged_skills: Counter[str] = Counter()
    for br in batch_results:
        merged_employers.update(br.employer_counts)
        merged_skills.update(br.skill_counts)

    within_window = 0
    dated_count = 0
    scope_breakdown: Counter[str] = Counter()
    for p in relevant_postings:
        scope_breakdown[p.location_scope] += 1
        if p.posted_at is not None:
            dated_count += 1
            posted_utc = p.posted_at if p.posted_at.tzinfo else p.posted_at.replace(tzinfo=timezone.utc)
            if posted_utc >= cutoff:
                within_window += 1

    if dated_count == 0:
        date_note = "Posting timestamps were unavailable from the source."
    else:
        date_note = (
            f"{within_window} of {dated_count} dated postings fall within the last {request.date_range_days} days."
        )

    top_employers = [
        EmployerCount(company=comp, posting_count=cnt)
        for comp, cnt in merged_employers.most_common(10)
    ]

    unique_count = len(relevant_postings)
    top_skills: List[SkillFrequency] = []
    if unique_count > 0:
        for skill, cnt in merged_skills.most_common(15):
            top_skills.append(
                SkillFrequency(
                    skill=skill,
                    posting_count=cnt,
                    percentage=round((cnt / unique_count) * 100.0, 1),
                )
            )

    compensation = analyze_compensation(
        relevant_postings,
        preferred_currency=request.currency,
    )

    snapshot = MarketSnapshot(
        raw_postings_count=raw_postings_count,
        duplicate_postings_count=duplicate_postings_count,
        irrelevant_filtered_count=irrelevant_filtered_count,
        unique_relevant_count=unique_count,
        within_date_window_count=within_window,
        date_coverage_note=date_note,
        top_employers=top_employers,
        providers_used=sorted(set(providers_used)),
        location_scope_breakdown=dict(scope_breakdown),
    )

    warnings: List[str] = []
    if unique_count == 0:
        warnings.append(
            f"0 postings matched '{request.role}' in '{request.location}'. "
            "Configured public job APIs may have weak or no coverage for this geography."
        )
    elif unique_count < request.target_postings:
        warnings.append(
            f"Retrieved {unique_count} relevant posting(s), below the target of {request.target_postings}."
        )
    if irrelevant_filtered_count > 0:
        warnings.append(
            f"Filtered out {irrelevant_filtered_count} posting(s) whose location/work-mode did not match '{request.location}' ({request.work_mode})."
        )
    warnings.extend(compensation.caveats)

    return AggregateAnalysis(
        snapshot=snapshot,
        compensation=compensation,
        top_skills=top_skills,
        batch_count=len(batch_results),
        total_analysed_in_batches=sum(br.posting_count for br in batch_results),
        batch_notes=[br.qualitative_note for br in batch_results],
        warnings=warnings,
    )
