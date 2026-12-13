"""Tests for deterministic compensation parsing, percentiles, and caveats."""

from __future__ import annotations

from app.schemas.jobs import JobPosting
from app.services.compensation import analyze_compensation, parse_salary_from_text, percentile_linear


def test_parse_salary_from_text() -> None:
    assert parse_salary_from_text("$120,000 - $150,000/year") == (120000.0, 150000.0, "USD", "annual")
    assert parse_salary_from_text("€60k - €80k annually") == (60000.0, 80000.0, "EUR", "annual")
    assert parse_salary_from_text("$14 - $20/hour") == (14.0, 20.0, "USD", "hourly")
    assert parse_salary_from_text("Competitive salary") is None


def test_no_salary_returns_null_and_caveat() -> None:
    postings = [
        JobPosting(provider="arbeitnow", title="Data Analyst", location="Berlin"),
        JobPosting(provider="arbeitnow", title="BI Analyst", location="Berlin"),
    ]
    comp = analyze_compensation(postings)
    assert comp.min_salary is None
    assert comp.median_salary is None
    assert comp.p25_salary is None
    assert comp.p75_salary is None
    assert comp.disclosed_count == 0
    assert comp.disclosed_percentage == 0.0
    assert comp.caveats


def test_mixed_currencies_periods_and_invalid_values_handled_safely() -> None:
    postings = [
        JobPosting(provider="p", title="J1", salary_min=100000, salary_max=120000, salary_currency="USD", salary_period="annual"),
        JobPosting(provider="p", title="J2", salary_min=120000, salary_max=140000, salary_currency="USD", salary_period="annual"),
        JobPosting(provider="p", title="J3", salary_min=140000, salary_max=160000, salary_currency="USD", salary_period="annual"),
        JobPosting(provider="p", title="J4", salary_min=160000, salary_max=180000, salary_currency="USD", salary_period="annual"),
        # Different period (hourly) should not be mixed into annual cohort
        JobPosting(provider="p", title="J5", salary_min=50, salary_max=60, salary_currency="USD", salary_period="hourly"),
        # Different currency (EUR) should not be mixed into USD cohort
        JobPosting(provider="p", title="J6", salary_min=70000, salary_max=80000, salary_currency="EUR", salary_period="annual"),
        # Unknown period should not be assumed annual
        JobPosting(provider="p", title="J7", salary_min=90000, salary_max=100000, salary_currency="USD", salary_period="unknown"),
        # Invalid range (max < min) should be excluded
        JobPosting(provider="p", title="J8", salary_min=150000, salary_max=100000, salary_currency="USD", salary_period="annual"),
    ]

    comp = analyze_compensation(postings, preferred_currency="USD")
    assert comp.currency == "USD"
    assert comp.period == "annual"
    assert comp.disclosed_count == 4
    assert comp.disclosed_percentage == 50.0
    assert comp.excluded_mixed_count == 2
    assert comp.min_salary == 100000.0
    assert comp.max_salary == 180000.0
    # Midpoints: [110000, 130000, 150000, 170000]
    assert comp.median_salary == 140000.0
    assert comp.p25_salary == percentile_linear([110000.0, 130000.0, 150000.0, 170000.0], 25.0)
    assert comp.p75_salary == percentile_linear([110000.0, 130000.0, 150000.0, 170000.0], 75.0)
    assert any("undisclosed salary period" in c for c in comp.caveats)
    assert any("other currencies/periods" in c for c in comp.caveats)
