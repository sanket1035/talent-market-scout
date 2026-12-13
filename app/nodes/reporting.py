"""Structured MarketBrief generation and deterministic JSON/Markdown rendering."""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from langchain_core.language_models.chat_models import BaseChatModel
from pydantic import BaseModel, Field

from app.schemas.analysis import AggregateAnalysis
from app.schemas.hiring import HiringRequest
from app.schemas.report import (
    DataQuality,
    HiringOutlook,
    HiringRecommendations,
    MarketBrief,
    MarketInsight,
    RunNotes,
)
from app.services.analysis import determine_confidence, determine_hiring_outlook
from app.state import ScoutState

logger = logging.getLogger("talent_market_scout.nodes.reporting")


class _LLMReportNarrative(BaseModel):
    """Constrained LLM narrative payload; numeric facts stay strictly in Python."""

    summary: str = Field(..., min_length=20)
    suggested_title: str = Field(..., min_length=2)
    skills_to_emphasize: List[str] = Field(default_factory=list, max_length=8)
    insight_findings: List[str] = Field(default_factory=list, min_length=1, max_length=5)


def _format_currency_amount(amount: float, currency: str) -> str:
    if currency in {"USD", "CAD", "AUD"}:
        return f"{currency} {amount:,.0f}"
    if currency == "EUR":
        return f"EUR {amount:,.0f}"
    if currency == "GBP":
        return f"GBP {amount:,.0f}"
    if currency == "INR":
        return f"INR {amount:,.0f}"
    return f"{currency} {amount:,.0f}"


def _build_deterministic_insights(
    request: HiringRequest,
    analysis: AggregateAnalysis,
) -> List[MarketInsight]:
    snap = analysis.snapshot
    comp = analysis.compensation
    relevant = snap.unique_relevant_count
    location_strong = relevant >= 5

    insights: List[MarketInsight] = []

    # 1. Demand & employer concentration insight
    if relevant == 0:
        insights.append(
            MarketInsight(
                finding=(
                    f"No location-relevant postings were returned for '{request.role}' in '{request.location}' "
                    f"from {', '.join(snap.providers_used) or 'configured providers'}."
                ),
                confidence="Low",
                posting_count=0,
                evidence_basis=(
                    f"{snap.raw_postings_count} raw posting(s) retrieved across {snap.providers_used or ['provider']}, "
                    f"with {snap.irrelevant_filtered_count} excluded for non-matching geography."
                ),
            )
        )
    else:
        top_emp_str = (
            ", ".join(f"{e.company} ({e.posting_count})" for e in snap.top_employers[:3])
            if snap.top_employers
            else "various employers"
        )
        insights.append(
            MarketInsight(
                finding=(
                    f"Observed {relevant} unique relevant posting(s) for '{request.role}' in '{request.location}', "
                    f"led by {top_emp_str}."
                ),
                confidence=determine_confidence(relevant, location_coverage_strong=location_strong),
                posting_count=relevant,
                evidence_basis=(
                    f"Deduplicated from {snap.raw_postings_count} raw posting(s) "
                    f"({snap.duplicate_postings_count} duplicates removed). {snap.date_coverage_note}"
                ),
            )
        )

    # 2. Skills insight
    if analysis.top_skills:
        top3 = analysis.top_skills[:3]
        skill_text = ", ".join(f"{s.skill} ({s.posting_count}/{relevant}, {s.percentage}%)" for s in top3)
        insights.append(
            MarketInsight(
                finding=f"Most frequently requested skills are {skill_text}.",
                confidence=determine_confidence(top3[0].posting_count, location_coverage_strong=location_strong),
                posting_count=top3[0].posting_count,
                evidence_basis="Skill frequencies count each canonicalized skill at most once per unique relevant posting.",
            )
        )
    else:
        insights.append(
            MarketInsight(
                finding="Insufficient relevant postings to establish recurring skill demand patterns.",
                confidence="Low",
                posting_count=relevant,
                evidence_basis="0 canonical skill matches extracted from relevant postings.",
            )
        )

    # 3. Compensation insight
    if comp.disclosed_count > 0 and comp.median_salary is not None and comp.currency and comp.period:
        med_fmt = _format_currency_amount(comp.median_salary, comp.currency)
        p25_fmt = _format_currency_amount(comp.p25_salary or comp.median_salary, comp.currency)
        p75_fmt = _format_currency_amount(comp.p75_salary or comp.median_salary, comp.currency)
        insights.append(
            MarketInsight(
                finding=(
                    f"Pay is disclosed in {comp.disclosed_count} of {relevant} posting(s) "
                    f"({comp.disclosed_percentage}%), with median {med_fmt} ({comp.period}) "
                    f"and interquartile range {p25_fmt}–{p75_fmt}."
                ),
                confidence=determine_confidence(
                    comp.disclosed_count,
                    has_salary_evidence=True,
                    require_salary=True,
                    location_coverage_strong=location_strong,
                ),
                posting_count=comp.disclosed_count,
                evidence_basis=f"Computed deterministically from {comp.disclosed_count} {comp.currency}/{comp.period} disclosure(s).",
            )
        )
    else:
        insights.append(
            MarketInsight(
                finding="Salary benchmarks cannot be established because 0% of relevant postings disclosed usable pay data.",
                confidence="Low",
                posting_count=0,
                evidence_basis="No consistent currency + pay-period disclosures present in retrieved postings.",
            )
        )

    return insights


def _build_deterministic_summary(request: HiringRequest, analysis: AggregateAnalysis) -> str:
    snap = analysis.snapshot
    comp = analysis.compensation
    relevant = snap.unique_relevant_count

    if relevant == 0:
        return (
            f"Public job-board retrieval for '{request.role}' in '{request.location}' returned "
            f"{snap.raw_postings_count} raw posting(s) but 0 location-relevant matches. "
            f"The active provider ({', '.join(snap.providers_used) or 'Arbeitnow'}) has limited coverage in this geography, "
            "so local market volume and pay cannot be verified without a region-specific board."
        )

    top_skills_str = ", ".join(s.skill for s in analysis.top_skills[:3]) if analysis.top_skills else "core role skills"
    if comp.disclosed_count > 0 and comp.median_salary is not None and comp.currency and comp.period:
        pay_sentence = (
            f"Salary was disclosed in {comp.disclosed_percentage}% of postings, with a median of "
            f"{_format_currency_amount(comp.median_salary, comp.currency)} ({comp.period})."
        )
    else:
        pay_sentence = "Salary data was not disclosed in the retrieved postings, so no numeric pay band is recommended."

    return (
        f"Analysis of {relevant} unique relevant posting(s) for '{request.role}' in '{request.location}' "
        f"(from {snap.raw_postings_count} raw records) shows active demand centered on {top_skills_str}. "
        f"{pay_sentence}"
    )


def _derive_salary_band(analysis: AggregateAnalysis) -> Optional[str]:
    """Recommend a numeric salary band ONLY when consistent salary evidence supports it."""
    comp = analysis.compensation
    if comp.disclosed_count < 3 or comp.disclosed_percentage < 20.0:
        return None
    if comp.p25_salary is None or comp.p75_salary is None or not comp.currency or not comp.period:
        return None
    low = _format_currency_amount(comp.p25_salary, comp.currency)
    high = _format_currency_amount(comp.p75_salary, comp.currency)
    return f"{low} – {high} ({comp.period}, middle 50% of disclosed postings)"


def build_structured_brief_node(state: ScoutState, llm: Optional[BaseChatModel] = None) -> Dict[str, Any]:
    """Construct and validate the final MarketBrief Pydantic object."""
    request = state["request"]
    analysis = state["analysis"]
    assert request is not None and analysis is not None

    snap = analysis.snapshot
    comp = analysis.compensation
    relevant = snap.unique_relevant_count

    outlook_label, outlook_reason = determine_hiring_outlook(
        snap,
        analysis.top_skills,
        requested_seniority=request.seniority,
    )

    summary = _build_deterministic_summary(request, analysis)
    insights = _build_deterministic_insights(request, analysis)
    suggested_title = f"{request.seniority.title()} {request.role}" if (
        request.seniority and request.seniority.lower() not in request.role.lower()
    ) else request.role
    skills_to_emphasize = [s.skill for s in analysis.top_skills[:5]]

    # Use Gemini to polish narrative summary/title/insights when relevant data exists,
    # without ever overriding deterministic numbers, confidence levels, or salary bands.
    if llm is not None and relevant > 0:
        try:
            structured_llm = llm.with_structured_output(_LLMReportNarrative)
            prompt = (
                "You are a Joveo Talent Market Scout analyst writing a concise executive brief.\n"
                "Rules: Write 2-3 crisp sentences in `summary` referencing ONLY the exact verified facts below. "
                "For `suggested_title`, output ONLY a clean job posting title (e.g. 'Mid-Level Software Engineer') "
                "with NO location name and NO words like 'Brief' or 'Report'. "
                "Do NOT invent salary numbers, posting counts, or candidate supply statistics.\n"
                f"Role: {request.role} | Location: {request.location} | Seniority: {request.seniority}\n"
                f"Raw postings: {snap.raw_postings_count} | Unique relevant: {relevant}\n"
                f"Top employers: {[e.model_dump() for e in snap.top_employers[:5]]}\n"
                f"Top skills: {[s.model_dump() for s in analysis.top_skills[:6]]}\n"
                f"Compensation: {comp.model_dump()}\n"
                f"Hiring outlook: {outlook_label} — {outlook_reason}\n"
                f"Warnings: {analysis.warnings}\n"
            )
            narrative = structured_llm.invoke(prompt)
            if isinstance(narrative, _LLMReportNarrative):
                summary = narrative.summary.strip()
                cand_title = narrative.suggested_title.strip()
                if cand_title and not any(
                    bad in cand_title.lower() for bad in ("brief", "report", "market", request.location.lower())
                ):
                    suggested_title = cand_title
                if narrative.skills_to_emphasize:
                    valid_known = [s.skill for s in analysis.top_skills]
                    filtered = [s for s in narrative.skills_to_emphasize if s in valid_known]
                    if filtered:
                        skills_to_emphasize = filtered[:5]
        except Exception as exc:
            logger.warning("LLM report narrative skipped (%s); using deterministic brief.", type(exc).__name__)

    salary_band = _derive_salary_band(analysis)
    rec_caveats: List[str] = []
    if salary_band is None:
        rec_caveats.append(
            "Insufficient salary evidence in retrieved postings; benchmark compensation using employer pay bands or regional survey data."
        )
    rec_caveats.append("Job-posting volume measures employer advertising demand, not candidate supply.")
    if relevant < request.target_postings:
        rec_caveats.append(
            f"Sample size ({relevant}) is below the target of {request.target_postings}; validate locally before finalizing req strategy."
        )

    limitations = list(analysis.warnings)
    limitations.append("Job postings reflect employer demand, not active candidate supply or applicant conversion rates.")
    limitations.append("In-memory LangGraph checkpointer persists thread state only within the current process lifetime.")
    deduped_limitations: List[str] = []
    for item in limitations:
        if item and item not in deduped_limitations:
            deduped_limitations.append(item)

    scope_desc = (
        f"Role: {request.role} | Location: {request.location} | Work mode: {request.work_mode} | "
        f"Window: {request.date_range_days}d | Providers: {', '.join(snap.providers_used) or 'none'}"
    )

    coverage_summary = (
        f"{relevant} unique relevant posting(s) analysed across {analysis.batch_count} batch(es) "
        f"(from {snap.raw_postings_count} raw records; {snap.duplicate_postings_count} duplicates, "
        f"{snap.irrelevant_filtered_count} out-of-scope filtered)."
    )

    brief = MarketBrief(
        role=request.role,
        location=request.location,
        scope=scope_desc,
        summary=summary,
        market_snapshot=snap,
        compensation=comp,
        top_skills=analysis.top_skills,
        insights=insights,
        recommendations=HiringRecommendations(
            suggested_title=suggested_title,
            salary_band=salary_band,
            skills_to_emphasize=skills_to_emphasize,
            caveats=rec_caveats,
        ),
        hiring_outlook=HiringOutlook(label=outlook_label, reason=outlook_reason),
        run_notes=RunNotes(
            questions_asked=list(state.get("questions_asked") or []),
            answers_received=dict(state.get("answers_received") or {}),
            raw_postings_count=snap.raw_postings_count,
            unique_postings_count=relevant,
            search_attempts=list(state.get("search_attempts") or []),
            providers_used=snap.providers_used,
            assumptions=list(state.get("assumptions") or []),
            limitations=deduped_limitations,
        ),
        data_quality=DataQuality(
            coverage_summary=coverage_summary,
            warnings=analysis.warnings,
            batch_count=analysis.batch_count,
            total_analysed_in_batches=analysis.total_analysed_in_batches,
        ),
    )

    return {"market_brief": brief}


def render_markdown_brief(brief: MarketBrief) -> str:
    """Deterministically render a validated MarketBrief into Markdown matching JSON numbers 1:1."""
    snap = brief.market_snapshot
    comp = brief.compensation
    lines: List[str] = [
        f"# Talent Market Brief — {brief.role} / {brief.location}",
        "",
        f"- **Generated (UTC):** {brief.generated_at.strftime('%Y-%m-%d %H:%M:%S UTC')}",
        f"- **Scope:** {brief.scope}",
        "",
        "## Executive Summary",
        "",
        brief.summary,
        "",
        "## Market Snapshot",
        "",
        f"- **Raw postings retrieved:** {snap.raw_postings_count}",
        f"- **Duplicates removed:** {snap.duplicate_postings_count}",
        f"- **Out-of-scope filtered:** {snap.irrelevant_filtered_count}",
        f"- **Unique relevant postings:** {snap.unique_relevant_count}",
        f"- **Providers:** {', '.join(snap.providers_used) if snap.providers_used else 'None'}",
        f"- **Recency:** {snap.date_coverage_note}",
    ]

    if snap.top_employers:
        lines.append("- **Top hiring employers:**")
        for emp in snap.top_employers:
            lines.append(f"  - {emp.company}: {emp.posting_count}")
    else:
        lines.append("- **Top hiring employers:** None observed in relevant postings")

    lines.extend(["", "## Compensation", ""])
    if comp.disclosed_count > 0 and comp.median_salary is not None and comp.currency and comp.period:
        lines.extend(
            [
                f"- **Currency / Period:** {comp.currency} / {comp.period}",
                f"- **Range (Min – Max):** {_format_currency_amount(comp.min_salary or 0.0, comp.currency)} – {_format_currency_amount(comp.max_salary or 0.0, comp.currency)}",
                f"- **Median:** {_format_currency_amount(comp.median_salary, comp.currency)}",
                f"- **Middle 50% (P25 – P75):** {_format_currency_amount(comp.p25_salary or 0.0, comp.currency)} – {_format_currency_amount(comp.p75_salary or 0.0, comp.currency)}",
                f"- **Salary disclosure:** {comp.disclosed_count} of {snap.unique_relevant_count} ({comp.disclosed_percentage}%)",
            ]
        )
    else:
        lines.extend(
            [
                f"- **Salary disclosure:** {comp.disclosed_count} of {snap.unique_relevant_count} ({comp.disclosed_percentage}%)",
                "- **Salary benchmark:** Not available (insufficient consistent currency/period disclosures)",
            ]
        )
    if comp.caveats:
        lines.append("- **Compensation caveats:**")
        for cav in comp.caveats:
            lines.append(f"  - {cav}")

    lines.extend(["", "## Most-Requested Skills", ""])
    if brief.top_skills:
        lines.append(f"_Denominator: {snap.unique_relevant_count} unique relevant posting(s); each skill counted at most once per posting._")
        lines.append("")
        lines.append("| Skill | Postings | Share |")
        lines.append("| --- | ---: | ---: |")
        for sk in brief.top_skills:
            lines.append(f"| {sk.skill} | {sk.posting_count} | {sk.percentage}% |")
    else:
        lines.append("No recurring skills observed across relevant postings.")

    lines.extend(["", "## Key Insights", ""])
    for idx, ins in enumerate(brief.insights, start=1):
        lines.append(f"{idx}. **[{ins.confidence} Confidence | {ins.posting_count} posting(s)]** {ins.finding}")
        lines.append(f"   - _Evidence basis:_ {ins.evidence_basis}")

    lines.extend(
        [
            "",
            "## Hiring Recommendations",
            "",
            f"- **Suggested Job Title:** {brief.recommendations.suggested_title}",
            f"- **Suggested Salary Band:** {brief.recommendations.salary_band or 'Insufficient salary evidence'}",
            f"- **Skills to Emphasize:** {', '.join(brief.recommendations.skills_to_emphasize) if brief.recommendations.skills_to_emphasize else 'None identified from sample'}",
        ]
    )
    if brief.recommendations.caveats:
        lines.append("- **Recommendation caveats:**")
        for cav in brief.recommendations.caveats:
            lines.append(f"  - {cav}")

    lines.extend(
        [
            "",
            "## Hiring Outlook",
            "",
            f"- **Outlook:** **{brief.hiring_outlook.label}**",
            f"- **Reason:** {brief.hiring_outlook.reason}",
            "",
            "## Run Notes & Data Quality",
            "",
            f"- **Coverage:** {brief.data_quality.coverage_summary}",
            f"- **Batch processing:** {brief.data_quality.batch_count} batch(es), {brief.data_quality.total_analysed_in_batches} posting(s) analysed",
            f"- **Raw / Unique postings:** {brief.run_notes.raw_postings_count} / {brief.run_notes.unique_postings_count}",
        ]
    )

    if brief.run_notes.questions_asked:
        lines.append("- **Clarification questions asked:**")
        for q in brief.run_notes.questions_asked:
            lines.append(f"  - {q}")
    else:
        lines.append("- **Clarification questions asked:** None (request was sufficiently clear)")

    if brief.run_notes.answers_received:
        lines.append("- **Clarification answers received:**")
        for k, v in brief.run_notes.answers_received.items():
            lines.append(f"  - `{k}`: {v or '(empty)'}")

    if brief.run_notes.search_attempts:
        lines.append("- **Search attempts:**")
        for att in brief.run_notes.search_attempts:
            err_suffix = f" | error: {att.error}" if att.error else ""
            broad_suffix = " (broadened)" if att.broadened else ""
            lines.append(
                f"  - Attempt {att.attempt_number}{broad_suffix} [{att.provider}]: "
                f"queries={att.query_terms}, location={att.location!r}, "
                f"raw_fetched={att.raw_fetched}, cumulative_relevant={att.relevant_found}{err_suffix}"
            )

    if brief.run_notes.assumptions:
        lines.append("- **Assumptions:**")
        for a in brief.run_notes.assumptions:
            lines.append(f"  - {a}")

    if brief.run_notes.limitations:
        lines.append("- **Limitations:**")
        for lim in brief.run_notes.limitations:
            lines.append(f"  - {lim}")

    return "\n".join(lines).strip() + "\n"


def render_outputs_node(state: ScoutState) -> Dict[str, Any]:
    """Serialize MarketBrief to validated JSON and deterministic Markdown."""
    brief = state["market_brief"]
    assert brief is not None
    json_str = brief.model_dump_json(indent=2)
    md_str = render_markdown_brief(brief)
    return {
        "json_report": json_str,
        "markdown_report": md_str,
    }
