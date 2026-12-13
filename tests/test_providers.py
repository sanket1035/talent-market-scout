"""Tests for Arbeitnow and optional provider adapters."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import MagicMock

import pytest
import requests

from app.providers.adzuna import AdzunaProvider, infer_adzuna_country
from app.providers.arbeitnow import ArbeitnowProvider
from app.providers.base import (
    ProviderInvalidResponseError,
    ProviderNotConfiguredError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)


def _mock_response(status_code: int = 200, json_data: Any = None, headers: Dict[str, str] | None = None) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.headers = headers or {}
    if isinstance(json_data, Exception):
        resp.json.side_effect = json_data
    else:
        resp.json.return_value = json_data
    return resp


def test_arbeitnow_parses_valid_fixture(arbeitnow_fixture_payload: Dict[str, Any]) -> None:
    session = MagicMock()
    session.get.return_value = _mock_response(200, arbeitnow_fixture_payload)

    provider = ArbeitnowProvider(session=session, max_pages=1, max_retries=0)
    result = provider.search_jobs("Data Analyst", "Berlin")

    assert result.provider == "arbeitnow"
    assert result.pages_fetched == 1
    assert result.total_fetched == 2
    assert result.postings[0].provider_job_id == "senior-data-analyst-berlin-101"
    assert result.postings[0].company == "Acme Analytics GmbH"
    assert result.postings[0].employment_type == "Full Time"
    assert result.postings[0].posted_at is not None
    assert result.postings[0].salary_min is None
    assert result.postings[0].salary_period == "unknown"


def test_arbeitnow_missing_optional_fields_is_safe(arbeitnow_fixture_payload: Dict[str, Any]) -> None:
    session = MagicMock()
    session.get.return_value = _mock_response(200, arbeitnow_fixture_payload)

    provider = ArbeitnowProvider(session=session, max_pages=1, max_retries=0)
    result = provider.search_jobs("Junior Analyst", "Anywhere")

    assert result.total_fetched == 1
    posting = result.postings[0]
    assert posting.title == "Junior Analyst"
    assert posting.company is None
    assert posting.location is None
    assert posting.posted_at is None
    assert posting.tags == []
    assert posting.remote is None


def test_arbeitnow_handles_invalid_json_and_bad_schema() -> None:
    session = MagicMock()
    session.get.return_value = _mock_response(200, ValueError("Bad JSON"))
    provider = ArbeitnowProvider(session=session, max_retries=0)
    with pytest.raises(ProviderInvalidResponseError):
        provider.search_jobs("Analyst", "Berlin")

    provider.clear_cache()
    session.get.return_value = _mock_response(200, {"unexpected": "shape"})
    with pytest.raises(ProviderInvalidResponseError):
        provider.search_jobs("Analyst", "Berlin")


def test_arbeitnow_handles_timeout() -> None:
    session = MagicMock()
    session.get.side_effect = requests.Timeout("Read timed out")
    provider = ArbeitnowProvider(session=session, max_retries=0)
    with pytest.raises(ProviderTimeoutError):
        provider.search_jobs("Analyst", "Berlin")


def test_arbeitnow_handles_429_and_5xx() -> None:
    session = MagicMock()
    session.get.return_value = _mock_response(429, {}, headers={"Retry-After": "0.1"})
    provider = ArbeitnowProvider(session=session, max_retries=0)
    with pytest.raises(ProviderRateLimitError):
        provider.search_jobs("Analyst", "Berlin")

    provider.clear_cache()
    session.get.return_value = _mock_response(503, {})
    with pytest.raises(ProviderUnavailableError):
        provider.search_jobs("Analyst", "Berlin")


def test_arbeitnow_handles_empty_results() -> None:
    session = MagicMock()
    session.get.return_value = _mock_response(200, {"data": [], "links": {"next": None}})
    provider = ArbeitnowProvider(session=session, max_retries=0)
    result = provider.search_jobs("Quantum Plumber", "Berlin")

    assert result.postings == []
    assert result.total_fetched == 0
    assert any("0 postings" in w for w in result.warnings)


def test_adzuna_stub_requires_configuration_and_never_fabricates() -> None:
    provider = AdzunaProvider(app_id=None, app_key=None)
    assert not provider.is_configured()
    with pytest.raises(ProviderNotConfiguredError):
        provider.search_jobs("Data Analyst", "Bangalore")


def test_adzuna_parses_live_shape_and_caches_calls() -> None:
    fixture = json.loads(
        (Path(__file__).parent / "fixtures" / "adzuna_response.json").read_text(encoding="utf-8")
    )
    session = MagicMock()
    session.get.return_value = _mock_response(200, fixture)

    provider = AdzunaProvider(app_id="test-id", app_key="test-key", session=session, max_retries=0)
    assert provider.is_configured()
    assert infer_adzuna_country("Bangalore") == ("in", True)
    assert infer_adzuna_country("Austin, Texas") == ("us", True)

    result = provider.search_jobs("Data Analyst", "Bangalore")
    assert result.provider == "adzuna"
    assert result.total_fetched == 2
    assert result.postings[0].salary_currency == "INR"
    assert result.postings[0].salary_period == "annual"
    assert result.postings[0].salary_min == 1200000.0
    assert result.postings[0].company == "Bengaluru Analytics Pvt Ltd"
    assert any("salary_is_predicted=1" in w for w in result.warnings)

    # Identical call should hit cache to conserve 25-call test quota
    provider.search_jobs("Data Analyst", "Bangalore")
    assert session.get.call_count == 1


def test_adzuna_handles_quota_429_and_401() -> None:
    session = MagicMock()
    session.get.return_value = _mock_response(429, {})
    provider = AdzunaProvider(app_id="test-id", app_key="test-key", session=session, max_retries=0)
    with pytest.raises(ProviderRateLimitError):
        provider.search_jobs("Data Analyst", "Bangalore")

    provider.clear_cache()
    session.get.return_value = _mock_response(401, {})
    with pytest.raises(ProviderNotConfiguredError):
        provider.search_jobs("Data Analyst", "Bangalore")
