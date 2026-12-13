"""Deterministic salary parsing and compensation statistics."""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Dict, List, Optional, Tuple

from app.schemas.analysis import CompensationSummary
from app.schemas.jobs import JobPosting, SalaryPeriod

_CURRENCY_MAP: Dict[str, str] = {
    "$": "USD",
    "usd": "USD",
    "us$": "USD",
    "€": "EUR",
    "eur": "EUR",
    "£": "GBP",
    "gbp": "GBP",
    "₹": "INR",
    "inr": "INR",
    "rs": "INR",
    "rs.": "INR",
    "chf": "CHF",
    "cad": "CAD",
    "aud": "AUD",
}

_SALARY_RANGE_RE = re.compile(
    r"(?P<curr1>US\$|USD|EUR|GBP|INR|CHF|CAD|AUD|Rs\.?|[$€£₹])?\s*"
    r"(?P<low>\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*(?P<k1>[kK])?"
    r"(?:\s*(?:-|to|–|—)\s*"
    r"(?P<curr2>US\$|USD|EUR|GBP|INR|CHF|CAD|AUD|Rs\.?|[$€£₹])?\s*"
    r"(?P<high>\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*(?P<k2>[kK])?)?"
    r"\s*(?:/|per\s+)?(?P<period>year|yr|annum|annually|annual|pa|p\.a\.|month|mo|monthly|hour|hr|hourly)?",
    re.IGNORECASE,
)


def _normalize_currency(token: Optional[str]) -> Optional[str]:
    if not token:
        return None
    return _CURRENCY_MAP.get(token.strip().lower())


def _normalize_period(token: Optional[str]) -> SalaryPeriod:
    if not token:
        return "unknown"
    t = token.strip().lower()
    if t in {"year", "yr", "annum", "annually", "annual", "pa", "p.a."}:
        return "annual"
    if t in {"month", "mo", "monthly"}:
        return "monthly"
    if t in {"hour", "hr", "hourly"}:
        return "hourly"
    return "unknown"


def _parse_number(raw: str, has_k: Optional[str]) -> Optional[float]:
    try:
        val = float(raw.replace(",", ""))
    except ValueError:
        return None
    if val <= 0:
        return None
    if has_k:
        val *= 1000.0
    return val


def parse_salary_from_text(
    text: Optional[str],
) -> Optional[Tuple[float, float, str, SalaryPeriod]]:
    """Parse an explicit salary figure/range from structured salary text.

    Returns (min_val, max_val, currency, period) or None if missing/ambiguous.
    """
    if not text or not text.strip():
        return None

    for match in _SALARY_RANGE_RE.finditer(text):
        curr = _normalize_currency(match.group("curr1") or match.group("curr2"))
        if not curr:
            continue
        low = _parse_number(match.group("low"), match.group("k1"))
        if low is None:
            continue
        high_raw = match.group("high")
        if high_raw:
            high = _parse_number(high_raw, match.group("k2"))
            if high is None or high < low:
                continue
        else:
            high = low
        period = _normalize_period(match.group("period"))
        return low, high, curr, period

    return None


def percentile_linear(sorted_values: List[float], q: float) -> float:
    """Compute the q-th percentile (0 <= q <= 100) using linear interpolation (NumPy default)."""
    if not sorted_values:
        raise ValueError("Cannot compute percentile of an empty list.")
    if len(sorted_values) == 1:
        return float(sorted_values[0])
    pos = (len(sorted_values) - 1) * (q / 100.0)
    lower_idx = int(math.floor(pos))
    upper_idx = int(math.ceil(pos))
    if lower_idx == upper_idx:
        return float(sorted_values[lower_idx])
    weight = pos - lower_idx
    return float(sorted_values[lower_idx] * (1.0 - weight) + sorted_values[upper_idx] * weight)


def analyze_compensation(
    postings: List[JobPosting],
    *,
    preferred_currency: Optional[str] = None,
) -> CompensationSummary:
    """Calculate deterministic compensation metrics without mixing currencies or periods."""
    total_postings = len(postings)
    if total_postings == 0:
        return CompensationSummary(
            disclosed_count=0,
            disclosed_percentage=0.0,
            caveats=["No relevant postings available for compensation analysis."],
        )

    valid_records: List[Tuple[float, float, float, str, SalaryPeriod]] = []
    unknown_period_count = 0
    invalid_salary_count = 0

    for posting in postings:
        s_min = posting.salary_min
        s_max = posting.salary_max
        curr = posting.salary_currency
        period = posting.salary_period

        if s_min is None and s_max is None:
            raw_salary_text = posting.raw_metadata.get("raw_salary") if isinstance(posting.raw_metadata, dict) else None
            parsed = parse_salary_from_text(str(raw_salary_text)) if raw_salary_text else None
            if parsed:
                s_min, s_max, curr, period = parsed

        if s_min is None and s_max is None:
            continue

        if s_min is None:
            s_min = s_max
        if s_max is None:
            s_max = s_min

        assert s_min is not None and s_max is not None
        if s_min <= 0 or s_max <= 0 or s_max < s_min or not curr:
            invalid_salary_count += 1
            continue

        if period == "unknown":
            unknown_period_count += 1
            continue

        midpoint = (s_min + s_max) / 2.0
        valid_records.append((s_min, s_max, midpoint, curr.upper(), period))

    disclosed_total = len(valid_records) + unknown_period_count
    caveats: List[str] = []

    if invalid_salary_count > 0:
        caveats.append(f"Excluded {invalid_salary_count} posting(s) with invalid, negative, or missing-currency salary values.")
    if unknown_period_count > 0:
        caveats.append(f"Excluded {unknown_period_count} posting(s) with undisclosed salary period (cannot assume annual vs. hourly).")

    if not valid_records:
        caveats.append("No usable salary disclosures with known currency and period were found in the retrieved postings.")
        return CompensationSummary(
            currency=None,
            period=None,
            disclosed_count=disclosed_total,
            disclosed_percentage=round((disclosed_total / total_postings) * 100.0, 1),
            excluded_mixed_count=0,
            caveats=caveats,
        )

    cohort_counts = Counter((rec[3], rec[4]) for rec in valid_records)
    selected_cohort: Tuple[str, SalaryPeriod]
    pref = preferred_currency.upper() if preferred_currency else None
    if pref:
        pref_cohorts = [(k, v) for k, v in cohort_counts.items() if k[0] == pref]
        if pref_cohorts:
            selected_cohort = max(pref_cohorts, key=lambda kv: kv[1])[0]
        else:
            selected_cohort = cohort_counts.most_common(1)[0][0]
            caveats.append(
                f"Requested currency {pref} was absent; reporting largest consistent cohort ({selected_cohort[0]} / {selected_cohort[1]})."
            )
    else:
        selected_cohort = cohort_counts.most_common(1)[0][0]

    cohort_records = [rec for rec in valid_records if (rec[3], rec[4]) == selected_cohort]
    excluded_mixed = len(valid_records) - len(cohort_records)
    if excluded_mixed > 0:
        caveats.append(
            f"Excluded {excluded_mixed} salary disclosure(s) in other currencies/periods to avoid mixing incompatible pay scales."
        )

    lows = [rec[0] for rec in cohort_records]
    highs = [rec[1] for rec in cohort_records]
    midpoints = sorted(rec[2] for rec in cohort_records)

    disclosed_pct = round((len(cohort_records) / total_postings) * 100.0, 1)
    if disclosed_pct < 30.0:
        caveats.append(
            f"Low salary disclosure rate ({disclosed_pct}%); compensation figures may not represent the broader market."
        )

    return CompensationSummary(
        currency=selected_cohort[0],
        period=selected_cohort[1],
        min_salary=round(min(lows), 2),
        max_salary=round(max(highs), 2),
        median_salary=round(percentile_linear(midpoints, 50.0), 2),
        p25_salary=round(percentile_linear(midpoints, 25.0), 2),
        p75_salary=round(percentile_linear(midpoints, 75.0), 2),
        disclosed_count=len(cohort_records),
        disclosed_percentage=disclosed_pct,
        excluded_mixed_count=excluded_mixed,
        caveats=caveats,
    )
