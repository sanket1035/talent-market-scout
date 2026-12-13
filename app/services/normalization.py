"""Normalization of HTML descriptions, job titles, skills, and location relevance."""

from __future__ import annotations

import html
import re
from typing import Dict, Iterable, List, Optional, Tuple

from app.schemas.hiring import WorkMode
from app.schemas.jobs import JobPosting, LocationScope

_TAG_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\s+")
_GENDER_MARKER_RE = re.compile(
    r"\s*[\(\[\{]?\b(?:m/w/d|f/m/d|w/m/d|m/f/d|m/f/x|d/f/m|h/f|all genders)\b[\)\]\}]?",
    re.IGNORECASE,
)

# Canonical skill mapping. Keys are lowercased aliases; values are canonical display labels.
SKILL_ALIASES: Dict[str, str] = {
    "python": "Python",
    "sql": "SQL",
    "postgres": "PostgreSQL",
    "postgresql": "PostgreSQL",
    "postgre sql": "PostgreSQL",
    "mysql": "MySQL",
    "sqlite": "SQLite",
    "mssql": "SQL Server",
    "sql server": "SQL Server",
    "nosql": "NoSQL",
    "mongodb": "MongoDB",
    "redis": "Redis",
    "node": "Node.js",
    "nodejs": "Node.js",
    "node.js": "Node.js",
    "node js": "Node.js",
    "react": "React",
    "reactjs": "React",
    "react.js": "React",
    "typescript": "TypeScript",
    "javascript": "JavaScript",
    "js": "JavaScript",
    "aws": "AWS",
    "amazon web services": "AWS",
    "gcp": "Google Cloud",
    "google cloud": "Google Cloud",
    "google cloud platform": "Google Cloud",
    "azure": "Azure",
    "microsoft azure": "Azure",
    "machine learning": "Machine Learning",
    "deep learning": "Deep Learning",
    "nlp": "NLP",
    "natural language processing": "NLP",
    "llm": "LLMs",
    "llms": "LLMs",
    "large language models": "LLMs",
    "langchain": "LangChain",
    "langgraph": "LangGraph",
    "docker": "Docker",
    "kubernetes": "Kubernetes",
    "k8s": "Kubernetes",
    "terraform": "Terraform",
    "ci/cd": "CI/CD",
    "cicd": "CI/CD",
    "git": "Git",
    "linux": "Linux",
    "power bi": "Power BI",
    "powerbi": "Power BI",
    "tableau": "Tableau",
    "looker": "Looker",
    "excel": "Excel",
    "microsoft excel": "Excel",
    "pandas": "Pandas",
    "numpy": "NumPy",
    "scikit-learn": "Scikit-learn",
    "sklearn": "Scikit-learn",
    "pytorch": "PyTorch",
    "tensorflow": "TensorFlow",
    "spark": "Apache Spark",
    "apache spark": "Apache Spark",
    "pyspark": "Apache Spark",
    "airflow": "Apache Airflow",
    "apache airflow": "Apache Airflow",
    "dbt": "dbt",
    "snowflake": "Snowflake",
    "bigquery": "BigQuery",
    "databricks": "Databricks",
    "kafka": "Kafka",
    "apache kafka": "Kafka",
    "fastapi": "FastAPI",
    "django": "Django",
    "flask": "Flask",
    "rest api": "REST APIs",
    "rest apis": "REST APIs",
    "restful": "REST APIs",
    "graphql": "GraphQL",
    "java": "Java",
    "golang": "Go",
    "c++": "C++",
    "c#": "C#",
    ".net": ".NET",
    "dotnet": ".NET",
    "etl": "ETL",
    "elt": "ELT",
    "data modeling": "Data Modeling",
    "data visualization": "Data Visualization",
    "a/b testing": "A/B Testing",
    "ab testing": "A/B Testing",
    "statistics": "Statistics",
    "agile": "Agile",
    "scrum": "Scrum",
}

# Precompiled regexes for alias matching with safe boundaries.
_SKILL_PATTERNS: List[Tuple[re.Pattern[str], str]] = []
for _alias, _canonical in sorted(SKILL_ALIASES.items(), key=lambda kv: len(kv[0]), reverse=True):
    escaped = re.escape(_alias)
    pattern = re.compile(rf"(?<![a-z0-9\+\#]){escaped}(?![a-z0-9\+\#]|\.[a-z0-9])", re.IGNORECASE)
    _SKILL_PATTERNS.append((pattern, _canonical))

# Known city/region/country normalization and hierarchy hints (strictly explicit, no guessing).
_CITY_ALIASES: Dict[str, str] = {
    "bengaluru": "bangalore",
    "bangalore": "bangalore",
    "münchen": "munich",
    "munchen": "munich",
    "munich": "munich",
    "köln": "cologne",
    "koln": "cologne",
    "cologne": "cologne",
    "zürich": "zurich",
    "zurich": "zurich",
    "frankfurt am main": "frankfurt",
    "new york city": "new york",
    "nyc": "new york",
    "sf": "san francisco",
}

_REGION_CHILDREN: Dict[str, set[str]] = {
    "texas": {"texas", "tx", "austin", "dallas", "houston", "san antonio", "fort worth", "plano"},
    "india": {"india", "bangalore", "bengaluru", "mumbai", "delhi", "hyderabad", "pune", "chennai", "gurugram", "noida"},
    "bangalore": {"bangalore", "bengaluru"},
    "germany": {"germany", "deutschland", "berlin", "munich", "hamburg", "frankfurt", "cologne", "stuttgart", "aachen", "düsseldorf", "duisburg"},
    "united kingdom": {"united kingdom", "uk", "london", "manchester", "brighton", "bristol", "edinburgh"},
    "uk": {"united kingdom", "uk", "london", "manchester", "brighton", "bristol", "edinburgh"},
    "united states": {"united states", "usa", "us", "texas", "california", "new york", "austin", "seattle", "boston", "chicago"},
    "usa": {"united states", "usa", "us", "texas", "california", "new york", "austin", "seattle", "boston", "chicago"},
}

_REMOTE_LOC_TOKENS = (
    "remote",
    "homeoffice",
    "home office",
    "anywhere",
    "worldwide",
    "global",
    "werken op afstand",
    "teletravail",
    "télétravail",
)

_HYBRID_LOC_TOKENS = ("hybrid",)


def clean_html(text: Optional[str]) -> str:
    """Strip HTML tags, unescape HTML entities, and normalize whitespace."""
    if not text:
        return ""
    # Preserve block boundaries as spaces before stripping tags.
    spaced = re.sub(r"</?(?:p|div|li|br|h[1-6]|tr|td|ul|ol)[^>]*>", " ", text, flags=re.IGNORECASE)
    stripped = _TAG_RE.sub(" ", spaced)
    unescaped = html.unescape(stripped)
    return _WHITESPACE_RE.sub(" ", unescaped).strip()


def normalize_title(title: str) -> str:
    """Normalize whitespace and strip common hiring gender-marker suffixes."""
    cleaned = html.unescape(title or "")
    cleaned = _GENDER_MARKER_RE.sub("", cleaned)
    cleaned = re.sub(r"\s*[-/|]\s*$", "", cleaned)
    return _WHITESPACE_RE.sub(" ", cleaned).strip()


def normalize_location_text(location: Optional[str]) -> Optional[str]:
    """Normalize location string punctuation and common city spelling variants."""
    if not location:
        return None
    cleaned = _WHITESPACE_RE.sub(" ", html.unescape(location)).strip()
    if not cleaned:
        return None
    lowered = cleaned.lower()
    for variant, canonical in _CITY_ALIASES.items():
        if lowered == variant:
            return canonical.title()
    return cleaned


def extract_and_normalize_skills(
    title: str,
    tags: Iterable[str],
    description: str,
) -> List[str]:
    """Extract unique canonical skills from a single posting (counted at most once per posting)."""
    found: List[str] = []
    seen: set[str] = set()

    def _add(skill: str) -> None:
        if skill not in seen:
            seen.add(skill)
            found.append(skill)

    # 1. Check explicit provider tags first.
    for raw_tag in tags:
        tag_clean = _WHITESPACE_RE.sub(" ", str(raw_tag)).strip()
        if not tag_clean:
            continue
        alias_hit = SKILL_ALIASES.get(tag_clean.lower())
        if alias_hit:
            _add(alias_hit)
        else:
            for pattern, canonical in _SKILL_PATTERNS:
                if pattern.search(tag_clean):
                    _add(canonical)

    # 2. Scan cleaned title + description for known canonical skills.
    combined = f"{title} {clean_html(description)}"
    for pattern, canonical in _SKILL_PATTERNS:
        if pattern.search(combined):
            _add(canonical)

    # Special case: exact uppercase 'R' in tags only to avoid false matches in prose.
    for raw_tag in tags:
        if str(raw_tag).strip() == "R":
            _add("R")

    return found


def _canonicalize_loc_tokens(text: str) -> set[str]:
    tokens = set(re.findall(r"[a-z0-9\u00c0-\u017f]+", text.lower()))
    expanded = set(tokens)
    for tok in list(tokens):
        if tok in _CITY_ALIASES:
            expanded.add(_CITY_ALIASES[tok])
    return expanded


def evaluate_location_relevance(
    posting: JobPosting,
    target_location: str,
    work_mode: WorkMode = "any",
) -> Tuple[LocationScope, bool, str]:
    """Determine posting LocationScope and whether it matches the requested location/work_mode."""
    raw_loc = (posting.location or "").strip()
    loc_lower = raw_loc.lower()
    target_clean = " ".join(target_location.strip().lower().split())
    target_canonical = _CITY_ALIASES.get(target_clean, target_clean)

    is_remote_loc = any(tok in loc_lower for tok in _REMOTE_LOC_TOKENS)
    is_hybrid_loc = any(tok in loc_lower for tok in _HYBRID_LOC_TOKENS)

    if is_hybrid_loc:
        scope: LocationScope = "hybrid"
    elif posting.remote is True or is_remote_loc:
        scope = "remote"
    elif raw_loc:
        scope = "local"
    else:
        scope = "unknown"

    # If user explicitly asked for remote as location.
    if target_canonical in {"remote", "worldwide", "anywhere", "global"}:
        if scope == "remote":
            return scope, True, "Remote posting matches remote location request."
        return scope, False, f"Posting scope '{scope}' ({raw_loc or 'unspecified'}) is not remote."

    # Check explicit location string match (never match against description/company).
    loc_tokens = _canonicalize_loc_tokens(raw_loc)
    accepted_targets = _REGION_CHILDREN.get(target_canonical, {target_canonical})
    # Also handle multi-part locations like "Austin, Texas" or "Bangalore, India".
    target_parts = [p.strip() for p in re.split(r"[,;/]", target_canonical) if p.strip()]
    for part in target_parts:
        part_norm = _CITY_ALIASES.get(part, part)
        if part_norm in _REGION_CHILDREN:
            accepted_targets = accepted_targets | _REGION_CHILDREN[part_norm]
        accepted_targets = accepted_targets | {part_norm}

    # Exact phrase or token match on posting.location.
    direct_match = False
    if raw_loc:
        for candidate in accepted_targets:
            if len(candidate) <= 2:
                # Require whole-token match for short abbreviations like 'tx', 'uk', 'us'.
                if candidate in loc_tokens:
                    direct_match = True
                    break
            elif candidate in loc_lower or candidate in loc_tokens:
                direct_match = True
                break

    if direct_match:
        if work_mode == "remote" and scope == "local":
            return scope, False, f"Location '{raw_loc}' matches, but posting is not marked remote."
        if work_mode == "onsite" and scope == "remote":
            return scope, False, f"Location '{raw_loc}' matches, but posting is remote-only."
        return scope, True, f"Posting location '{raw_loc}' matches '{target_location}'."

    # Global/worldwide remote postings only match when user asked for remote work_mode.
    global_remote_only = any(tok in loc_lower for tok in ("worldwide", "anywhere", "global")) or (
        scope == "remote" and not re.sub(r"\b(?:remote|homeoffice|home office)\b", "", loc_lower).strip(" ()-/")
    )
    if work_mode == "remote" and global_remote_only:
        return "remote", True, "Global/unspecified remote posting matches remote work_mode."

    if not raw_loc:
        return scope, False, "Posting has no location metadata; excluded from local relevance."

    return scope, False, f"Posting location '{raw_loc}' does not match '{target_location}'."


def normalize_job_posting(
    posting: JobPosting,
    target_location: str,
    work_mode: WorkMode = "any",
) -> JobPosting:
    """Return a normalized copy of a JobPosting with cleaned text, skills, and location check."""
    cleaned_desc = clean_html(posting.description)
    norm_title = normalize_title(posting.title)
    norm_loc = normalize_location_text(posting.location)
    extracted_skills = extract_and_normalize_skills(posting.title, posting.tags, cleaned_desc)
    # Preserve pre-extracted canonical skills (e.g. from untruncated full description before tool truncation).
    skills: List[str] = []
    seen_skills: set[str] = set()
    for sk in [*(posting.normalized_skills or []), *extracted_skills]:
        if sk and sk not in seen_skills:
            seen_skills.add(sk)
            skills.append(sk)
    scope, loc_match, match_reason = evaluate_location_relevance(posting, target_location, work_mode)

    return posting.model_copy(
        update={
            "normalized_title": norm_title,
            "normalized_location": norm_loc,
            "description": cleaned_desc,
            "normalized_skills": skills,
            "location_scope": scope,
            "location_match": loc_match,
            "location_match_reason": match_reason,
        }
    )
