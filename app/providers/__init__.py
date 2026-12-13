"""Job board provider adapters and registry."""

from app.providers.adzuna import AdzunaProvider
from app.providers.arbeitnow import ArbeitnowProvider
from app.providers.base import (
    JobProvider,
    ProviderError,
    ProviderInvalidResponseError,
    ProviderNotConfiguredError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from app.providers.remotive import RemotiveProvider

__all__ = [
    "AdzunaProvider",
    "ArbeitnowProvider",
    "JobProvider",
    "ProviderError",
    "ProviderInvalidResponseError",
    "ProviderNotConfiguredError",
    "ProviderRateLimitError",
    "ProviderTimeoutError",
    "ProviderUnavailableError",
    "RemotiveProvider",
]
