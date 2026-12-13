"""Provider protocol and structured error types."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from app.schemas.hiring import WorkMode
from app.schemas.jobs import ProviderSearchResult


class ProviderError(RuntimeError):
    """Base error for all job-provider failures."""


class ProviderNotConfiguredError(ProviderError):
    """Raised when an optional provider lacks required credentials."""


class ProviderTimeoutError(ProviderError):
    """Raised when a provider HTTP request times out."""


class ProviderRateLimitError(ProviderError):
    """Raised when a provider returns HTTP 429 and retries are exhausted."""


class ProviderUnavailableError(ProviderError):
    """Raised on network failures or 5xx/non-2xx server errors."""


class ProviderInvalidResponseError(ProviderError):
    """Raised when provider JSON is malformed or violates expected schema."""


@runtime_checkable
class JobProvider(Protocol):
    """Interface implemented by all live and optional job-search providers."""

    name: str
    scope_description: str

    def search_jobs(
        self,
        query: str,
        location: str,
        *,
        page: int = 1,
        page_size: int = 100,
        work_mode: WorkMode = "any",
    ) -> ProviderSearchResult:
        """Fetch and normalize job postings for the given query and location."""
        ...
