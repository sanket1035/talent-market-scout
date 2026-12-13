"""LangChain @tool wrapper exposing permitted public job APIs to Gemini."""

from __future__ import annotations

import json
import logging
from typing import Dict, Optional

from langchain_core.tools import BaseTool, tool
from pydantic import BaseModel, Field

from app.providers.base import JobProvider, ProviderError
from app.schemas.hiring import WorkMode
from app.services.normalization import clean_html, extract_and_normalize_skills

logger = logging.getLogger("talent_market_scout.tools.job_search")

MAX_TOOL_PAGE_SIZE = 100
MAX_TOOL_PAGES = 3
MAX_DESCRIPTION_CHARS_IN_TOOL = 1200


class JobSearchToolInput(BaseModel):
    """Validated arguments for the public job-search LangChain tool."""

    query: str = Field(..., min_length=1, max_length=120, description="Job title or role keyword query.")
    location: str = Field(..., min_length=1, max_length=120, description="Target city, region, country, or 'remote'.")
    page: int = Field(default=1, ge=1, le=MAX_TOOL_PAGES, description="1-indexed page number (bounded 1..3).")
    page_size: int = Field(
        default=50,
        ge=1,
        le=MAX_TOOL_PAGE_SIZE,
        description="Maximum postings to return from this call (1..100).",
    )
    work_mode: WorkMode = Field(default="any", description="Work mode preference: remote, hybrid, onsite, or any.")
    provider: Optional[str] = Field(
        default=None,
        description="Optional provider name override (leave unset to use the default active provider).",
    )


def create_job_search_tool(
    providers: Dict[str, JobProvider],
    *,
    default_provider: str = "arbeitnow",
) -> BaseTool:
    """Build a bound LangChain @tool backed by the registered provider adapters."""

    available_names = ", ".join(sorted(providers.keys()))

    @tool("search_public_jobs", args_schema=JobSearchToolInput)
    def search_public_jobs(
        query: str,
        location: str,
        page: int = 1,
        page_size: int = 50,
        work_mode: WorkMode = "any",
        provider: Optional[str] = None,
    ) -> str:
        """Search permitted public job-board APIs for current job postings matching a role and location."""
        chosen_name = (provider or default_provider).strip().lower()
        adapter = providers.get(chosen_name)
        if adapter is None:
            return json.dumps(
                {
                    "status": "error",
                    "error_type": "UnknownProvider",
                    "provider": chosen_name,
                    "message": f"Provider '{chosen_name}' is not enabled. Available providers: {available_names}.",
                    "query": query,
                    "location": location,
                    "postings": [],
                }
            )

        safe_page = max(1, min(page, MAX_TOOL_PAGES))
        safe_size = max(1, min(page_size, MAX_TOOL_PAGE_SIZE))

        try:
            result = adapter.search_jobs(
                query=query.strip(),
                location=location.strip(),
                page=safe_page,
                page_size=safe_size,
                work_mode=work_mode,
            )
        except ProviderError as exc:
            logger.warning("Tool search_public_jobs provider error (%s): %s", chosen_name, type(exc).__name__)
            return json.dumps(
                {
                    "status": "error",
                    "error_type": type(exc).__name__,
                    "provider": chosen_name,
                    "message": str(exc),
                    "query": query,
                    "location": location,
                    "postings": [],
                }
            )
        except Exception as exc:  # pragma: no cover - defensive guardrail
            logger.exception("Unexpected error in search_public_jobs")
            return json.dumps(
                {
                    "status": "error",
                    "error_type": type(exc).__name__,
                    "provider": chosen_name,
                    "message": f"Unexpected provider error: {type(exc).__name__}",
                    "query": query,
                    "location": location,
                    "postings": [],
                }
            )

        serialized_postings = []
        for posting in result.postings:
            dumped = posting.model_dump(mode="json")
            # Strip HTML, extract skills from the FULL description before truncating text for Gemini.
            cleaned = clean_html(dumped.get("description", ""))
            dumped["normalized_skills"] = extract_and_normalize_skills(
                posting.title,
                posting.tags,
                cleaned,
            )
            dumped["description"] = cleaned[:MAX_DESCRIPTION_CHARS_IN_TOOL]
            serialized_postings.append(dumped)

        return json.dumps(
            {
                "status": "ok",
                "provider": result.provider,
                "query": query,
                "location": location,
                "total_fetched": result.total_fetched,
                "pages_fetched": result.pages_fetched,
                "has_more": result.has_more,
                "scope_note": result.scope_note,
                "warnings": result.warnings,
                "postings": serialized_postings,
            }
        )

    return search_public_jobs
