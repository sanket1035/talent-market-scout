"""Core domain services for LLM access, normalization, deduplication, compensation, and analysis."""

from app.services.analysis import analyse_postings, determine_confidence, determine_hiring_outlook
from app.services.compensation import analyze_compensation, parse_salary_from_text, percentile_linear
from app.services.deduplication import deduplicate_postings
from app.services.llm import build_gemini_chat_model, extract_response_text
from app.services.normalization import (
    SKILL_ALIASES,
    clean_html,
    evaluate_location_relevance,
    extract_and_normalize_skills,
    normalize_job_posting,
    normalize_title,
)

__all__ = [
    "SKILL_ALIASES",
    "analyse_postings",
    "analyze_compensation",
    "build_gemini_chat_model",
    "clean_html",
    "deduplicate_postings",
    "determine_confidence",
    "determine_hiring_outlook",
    "evaluate_location_relevance",
    "extract_and_normalize_skills",
    "extract_response_text",
    "normalize_job_posting",
    "normalize_title",
    "parse_salary_from_text",
    "percentile_linear",
]
