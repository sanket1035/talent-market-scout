<div align="center">

# Joveo Talent Market Scout Agent

### Human-in-the-Loop AI Recruitment Market Intelligence & Decision-Support Agent

Turns a hiring request into an evidence-backed talent market brief — live job demand, top hiring employers, canonicalized skill frequencies, compensation benchmarks, and honest data-quality caveats.

[![Python](https://img.shields.io/badge/Python-3.13%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![LangGraph](https://img.shields.io/badge/LangGraph-StateGraph%20%2B%20HITL-1C3C3C?logo=langchain&logoColor=white)](https://langchain-ai.github.io/langgraph/)
[![LangChain](https://img.shields.io/badge/LangChain-Tool%20Calling-1C3C3C?logo=langchain&logoColor=white)](https://www.langchain.com/)
[![Gemini](https://img.shields.io/badge/Gemini-3.5%20Flash%20Lite-4285F4?logo=googlegemini&logoColor=white)](https://ai.google.dev/)
[![Pydantic](https://img.shields.io/badge/Pydantic-v2%20Structured%20Output-E92063?logo=pydantic&logoColor=white)](https://docs.pydantic.dev/)
[![Tests](https://img.shields.io/badge/Tests-36%20passing-2E8555?logo=pytest&logoColor=white)](#running-tests)
[![License](https://img.shields.io/badge/license-view%20%26%20evaluate%20only-6c757d)](LICENSE)

</div>

---

## Business Context

Joveo Customer Success Managers (CSMs), staffing partners, and employers routinely need fast, evidence-backed answers before launching or optimizing a recruitment campaign:
- How competitive is a role in a target market?
- How many active postings exist, and which employers are hiring?
- What compensation is disclosed?
- Which skills appear most consistently?
- What job title, salary band, and skills should the employer emphasize?

**Talent Market Scout** turns a hiring request into a structured, reproducible market brief backed by real public job-board API data and explicit confidence/data-quality diagnostics.

## Key Features

- **Explicit LangGraph `StateGraph`** with typed `ScoutState`, conditional routing, and `MemorySaver` checkpointing.
- **Human-in-the-Loop Clarification (`interrupt` / `Command(resume=...)`)**: Clear requests (e.g. `Data Analyst` in `Bangalore`) run directly; ambiguous requests (e.g. `Engineer` in `Texas`) pause to ask 1–3 targeted questions and resume on the same `thread_id`.
- **Real LLM Tool Calling (`@tool` + `bind_tools` + `ToolNode`)**: Gemini selects and invokes `search_public_jobs` within a bounded tool-execution loop (`max_tool_cycles`).
- **Controlled Search Broadening**: Automatically broadens sparse searches up to **2 retries** without silently converting local city searches into unrelated global remote postings.
- **Provider Abstraction**: Supports live **Adzuna Jobs API v1** (auto-enabled when `ADZUNA_APP_ID` / `ADZUNA_APP_KEY` are configured), keyless [Arbeitnow](https://www.arbeitnow.com/api/job-board-api) as a built-in fallback/EU feed, and optional Remotive (`ENABLE_REMOTIVE=true`).
- **Deterministic Analytics & >200-Posting Batching**: Normalization, deduplication, single-count-per-posting skill frequencies, non-mixed currency/period compensation percentiles, and multi-batch merging (`<= 200` postings per batch) run deterministically in Python.
- **Dual Output**: Validated Pydantic `MarketBrief` serialized to `market_brief.json` and rendered 1:1 into `market_brief.md`.

## Architecture

```mermaid
flowchart TD
    START([START]) --> intake[intake_request]
    intake --> clarity[assess_clarity]
    clarity -->|ambiguous| clarify["clarify_request (interrupt)"]
    clarity -->|clear| plan[plan_search]
    clarify -->|"Command(resume=answers)"| validate[validate_clarification]
    validate -->|vague & budget left| clarify
    validate -->|ready| plan
    plan --> fetch[fetch_agent]
    fetch -->|tool_calls| tools["tools (ToolNode: search_public_jobs)"]
    tools --> fetch
    fetch -->|done or cap| norm[normalize_and_deduplicate]
    norm -->|relevant < target & retries < 2| broaden[broaden_search]
    broaden --> fetch
    norm -->|enough OR retries == 2| analyse[analyse_market]
    analyse --> brief[build_structured_brief]
    brief --> render[render_outputs]
    render --> END([END])
```

See [docs/architecture.md](docs/architecture.md) for full state, node, and routing details.

## Technology Stack

- **Python** 3.13
- **LangGraph** (`StateGraph`, `MemorySaver`, `interrupt`, `Command`, `ToolNode`)
- **LangChain** + **`langchain-google-genai`** (Gemini `gemini-3.5-flash-lite`)
- **Pydantic v2**
- **Requests** & **python-dotenv**
- **Pytest**

## Repository Layout

```text
talent-market-scout/
├── app/
│   ├── main.py                # CLI entry point (interactive & repeatable)
│   ├── config.py              # Validated secret-safe environment settings
│   ├── logging_config.py      # Secret-redacting structured logger
│   ├── state.py               # Typed ScoutState schema
│   ├── graph.py               # StateGraph, conditional edges, MemorySaver
│   ├── schemas/               # HiringRequest, JobPosting, AggregateAnalysis, MarketBrief
│   ├── nodes/                 # intake, clarification, planning, fetching, analysis, reporting
│   ├── tools/                 # LangChain @tool search_public_jobs
│   ├── providers/             # base protocol, adzuna, arbeitnow, optional remotive
│   ├── services/              # llm, normalization, deduplication, compensation, analysis
│   └── ui/                    # editorial Web UI dashboard with HITL pause/resume & PDF export
├── tests/                     # Offline pytest suite + provider fixtures
├── samples/                   # Two live sample runs (clear_request & ambiguous_request)
├── docs/                      # architecture.md, assessment_writeup.md, limitations.md
├── .env.example
├── .gitignore
├── requirements.txt
├── run.py
└── README.md
```

## Setup (Windows PowerShell)

1. Activate the virtual environment and install dependencies:
   ```powershell
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
2. Copy `.env.example` to `.env` and set your Gemini API key and model:
   ```powershell
   Copy-Item .env.example .env
   ```
   Required `.env` variables:
   ```dotenv
   GOOGLE_API_KEY=your_gemini_api_key_here
   GOOGLE_MODEL=gemini-3.5-flash-lite
   APP_ENV=development
   LOG_LEVEL=INFO
   ```

## Usage

### Web Dashboard UI
Start the local web UI (`http://127.0.0.1:8000`) — supports interactive HITL pause/resume (`interrupt()` / `Command(resume=...)`), live KPI metrics, skill & employer bar charts, Markdown/JSON previews, and print-ready PDF export:
```powershell
.\.venv\Scripts\python.exe -m app.ui.server
```

### Deploy to Render / Railway (Optional Live URL)
The repository includes [render.yaml](render.yaml) and [Procfile](Procfile), and `app.ui.server` automatically binds `0.0.0.0:$PORT` when `PORT` is set:
1. Create a new **Web Service** on Render (or Railway) connected to this GitHub repository.
2. Build command: `pip install -r requirements.txt` · Start command: `python -u -m app.ui.server` · Health check: `/api/health`.
3. Add environment variable `GOOGLE_API_KEY` (and `GOOGLE_MODEL=gemini-3.5-flash-lite`).

### Interactive CLI
```powershell
.\.venv\Scripts\python.exe -m app.main
```
Or via the launcher:
```powershell
.\.venv\Scripts\python.exe run.py
```

### Command-Line Arguments
Clear request example (skips clarification):
```powershell
.\.venv\Scripts\python.exe -m app.main --role "Data Analyst" --location "Bangalore" --seniority "mid-level" --currency "INR"
```

Ambiguous request example (pauses for interactive clarification):
```powershell
.\.venv\Scripts\python.exe -m app.main --role "Engineer" --location "Texas"
```

Each run writes `request.json`, `questions_and_answers.json`, `market_brief.json`, and `market_brief.md` to a timestamped directory under `outputs/` (or to `--output-dir` if supplied).

## Running Tests

All automated tests run completely offline with mocked HTTP and LLM boundaries:
```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

## Sample Outputs

- [samples/clear_request/](samples/clear_request/market_brief.md): `Data Analyst, Bangalore` — skips clarification (`is_clear=True`), retrieves `50` live Adzuna India postings (`26` INR salary disclosures, median `INR 925,000`), and produces ranked skills and employer demand.
- [samples/ambiguous_request/](samples/ambiguous_request/market_brief.md): `Engineer, Texas` — pauses via `interrupt()`, records 3 targeted clarification Q&As in `questions_and_answers.json`, resumes the same `thread_id` via `Command(resume=...)`, broadens search once (`5` → `26` relevant Austin, Texas postings), and reports `USD` salary benchmarks.

## Data Providers & Limitations

- **Arbeitnow (`https://www.arbeitnow.com/api/job-board-api`)** is the always-on public live feed (no key required). Coverage is concentrated in Europe (especially Germany/DACH) and select remote jobs, and records do not contain structured salary fields.
- **Adzuna (`app/providers/adzuna.py`)** automatically activates as the default provider whenever `ADZUNA_APP_ID` and `ADZUNA_APP_KEY` are set in `.env` (supporting India `in`, US `us`, UK `gb`, Germany `de`, etc. with structured `salary_min`/`salary_max`, caching, and `arbeitnow` fallback if quota is hit), and is **not** required to run the agent.
- **No fabricated evidence**: Missing salary data suppresses numeric salary recommendations (`salary_band = null`), and job-posting volume is explicitly caveated as employer demand rather than candidate supply.

See [docs/limitations.md](docs/limitations.md) and [docs/assessment_writeup.md](docs/assessment_writeup.md) for full details.

## Privacy & Security

- `.env` is ignored by `.gitignore` and never tracked in Git.
- `Settings.__repr__`/`__str__` and `SecretRedactingFilter` mask API keys in logs and errors.
- Network calls enforce explicit timeouts and bounded retries.

## Production Readiness Roadmap

Before production deployment, add a persistent database-backed checkpointer (`PostgresSaver`), upgrade to production-tier regional job-board quotas, store secrets in a vault/secret manager, and enable distributed rate-limiting and observability.

## License

Copyright (c) 2026 Sanket Chaudhari — **All Rights Reserved (View & Evaluate Only)**.  
Authorized strictly for technical assessment evaluation and portfolio review. Commercial use, production deployment, or redistribution without prior written permission is prohibited. See [LICENSE](LICENSE) for details.
