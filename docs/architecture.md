# Architecture — Joveo Talent Market Scout Agent

## 1. End-to-End LangGraph Workflow

The application is built as an explicit, stateful `langgraph.graph.StateGraph` (`app/graph.py`) backed by a `MemorySaver` checkpointer and a typed `ScoutState` schema (`app/state.py`).

```mermaid
flowchart TD
    START([START]) --> intake[intake_request]
    intake --> clarity[assess_clarity]
    clarity -->|clarification_needed = True| clarify["clarify_request (interrupt)"]
    clarity -->|clarification_needed = False| plan[plan_search]
    clarify -->|"Command(resume=answers)"| validate[validate_clarification]
    validate -->|vague & budget remains| clarify
    validate -->|resolved or budget spent| plan
    plan --> fetch[fetch_agent]
    fetch -->|tool_calls & cycles <= cap| tools["tools (ToolNode: search_public_jobs)"]
    tools --> fetch
    fetch -->|no tool_calls or cap hit| norm[normalize_and_deduplicate]
    norm -->|relevant < target & retries < 2| broaden[broaden_search]
    broaden --> fetch
    norm -->|relevant >= target OR retries == 2| analyse[analyse_market]
    analyse --> brief[build_structured_brief]
    brief --> render[render_outputs]
    render --> END([END])
```

## 2. Typed State (`ScoutState`)

All node transitions read and return explicit fields on `ScoutState`:

| Group | Fields | Purpose |
| --- | --- | --- |
| Intake | `raw_request`, `request`, `thread_id` | Validated `HiringRequest` and thread identifier for checkpointed resume. |
| HITL Clarification | `clarity_assessment`, `clarification_needed`, `questions_asked`, `pending_questions`, `answers_received`, `clarification_rounds`, `assumptions` | Tracks 1–3 focused clarification questions, user answers across `interrupt()`/`Command(resume=...)`, and unresolved assumptions. |
| Search & Tool Loop | `search_plan`, `messages`, `tool_cycles`, `processed_tool_call_ids`, `search_attempts`, `broadening_retries` | Stores `SearchPlan`, LangChain tool-calling message history, idempotent tool-call tracking, and the strict 2-retry broadening cap. |
| Posting Pipeline | `raw_postings`, `relevant_postings`, `duplicate_count`, `irrelevant_filtered_count`, `providers_used`, `provider_warnings` | Preserves raw fetched records vs. deduplicated, location-relevant postings. |
| Output | `analysis`, `market_brief`, `json_report`, `markdown_report`, `error` | Deterministic `AggregateAnalysis`, Pydantic-validated `MarketBrief`, and synchronized JSON/Markdown strings. |

## 3. Node Responsibilities & Conditional Edges

1. **`intake_request`**: Validates `raw_request` into `HiringRequest` and initializes counters/lists.
2. **`assess_clarity`**: Applies deterministic role/location ambiguity checks (plus optional Gemini phrasing refinement for ambiguous inputs).
   - **Conditional edge `route_after_clarity`**: Clear requests (e.g., `Data Analyst`, `Bangalore`) skip directly to `plan_search`; ambiguous requests (e.g., `Engineer`, `Texas`) route to `clarify_request`.
3. **`clarify_request`**: Calls `langgraph.types.interrupt(payload)` to pause execution cleanly while checkpointing full state under `thread_id`. Resumes via `Command(resume=answers)`.
4. **`validate_clarification`**: Maps answers back onto `HiringRequest`, detects vague replies (e.g., `"any"`, `"not sure"`), and either schedules one focused follow-up (within the 2-round / 3-question cap) via **`route_after_clarification_validation`** or logs explicit assumptions.
5. **`plan_search`**: Produces a `SearchPlan` (title variants, location, work mode, rationale) and emits the initial `HumanMessage` for the fetch loop.
6. **`fetch_agent` & `tools` (`ToolNode`)**:
   - `search_public_jobs` (`app/tools/job_search.py`) is registered as a LangChain `@tool` and bound to Gemini via `llm.bind_tools([search_tool])`.
   - **Conditional edge `route_after_fetch_agent`**: Routes tool calls to `ToolNode` and loops back to `fetch_agent`, bounded by `max_tool_cycles` (default `6`).
7. **`normalize_and_deduplicate`**:
   - Strips HTML (`clean_html`), strips gender markers (`(m/w/d)`), canonicalizes skill aliases (`Postgres`/`Postgre SQL` -> `PostgreSQL`, `Node` -> `Node.js`, `ReactJS` -> `React`, `Amazon Web Services` -> `AWS`, `Google Cloud Platform` -> `Google Cloud`), and evaluates `location_scope` and `location_match` strictly from `posting.location` and `posting.remote` (never from company/description text).
   - Deduplicates by `(provider, provider_job_id)`, then canonical `source_url`, then `(title, company, location, date/description-hash)` fingerprint.
   - **Conditional edge `route_after_normalize`**: Triggers `broaden_search` when `len(relevant_postings) < target_postings` and `broadening_retries < 2`; otherwise routes to `analyse_market` with full transparency on remaining gaps.
8. **`broaden_search`**: Expands title variants / relaxes optional work-mode filters without silently changing the target city/country into global remote jobs. Strictly capped at 2 retries (`3` total search attempts).
9. **`analyse_market`**: Computes deterministic counts, employer frequencies, recency, skill percentages (each skill counted at most once per unique relevant posting), and compensation percentiles (`min`, `p25`, `median`, `p75`, `max` in a single coherent currency and period). When `len(relevant_postings) > 200`, partitions postings into batches of `<= 200`, generates batch summaries, and merges counts without double-counting.
10. **`build_structured_brief` & `render_outputs`**: Assembles and validates `MarketBrief` (Pydantic v2), enforcing deterministic confidence bounds (`High`/`Medium`/`Low`), a single `HiringOutlook` (`Favourable`/`Competitive`/`Hard to fill`), and `salary_band=None` when salary disclosure is insufficient. Deterministic JSON and Markdown renderers ensure 100% numeric agreement.

## 4. Provider Abstraction

- `JobProvider` (`app/providers/base.py`) defines a clean protocol with typed errors (`ProviderTimeoutError`, `ProviderRateLimitError`, `ProviderUnavailableError`, `ProviderInvalidResponseError`, `ProviderNotConfiguredError`).
- `AdzunaProvider` (`app/providers/adzuna.py`) activates automatically when `ADZUNA_APP_ID`/`ADZUNA_APP_KEY` are configured, inferring national market codes (`in`, `us`, `gb`, `de`, etc.), caching queries, and mapping structured `salary_min`/`salary_max` fields (raising `ProviderNotConfiguredError` if invoked without credentials).
- `ArbeitnowProvider` (`app/providers/arbeitnow.py`) serves as an always-on keyless public feed (`https://www.arbeitnow.com/api/job-board-api`) and automatic fallback, with bounded retries, per-page caching, and strict schema validation.
- `RemotiveProvider` (`app/providers/remotive.py`) is an optional remote-only adapter (`ENABLE_REMOTIVE=false` by default).

## 5. Deterministic vs. LLM Responsibilities

| Responsibility | Handled By | Rationale |
| --- | --- | --- |
| Clarity detection, question refinement | Deterministic rules + Gemini structured output | Ensures clear requests never pause unnecessarily and ambiguous requests always get 1–3 focused questions. |
| Search term selection & tool invocation | Gemini (`bind_tools`) + `ToolNode` | Satisfies genuine LLM tool-calling while bounding pages and cycle counts in Python. |
| HTML cleaning, skill canonicalization, dedup, location matching | Deterministic Python | Reproducible, unit-tested, and immune to prompt drift. |
| Volume, employer counts, skill percentages, salary percentiles, >200 batching | Deterministic Python | Prevents fabricated counts, mixed currencies, or miscalculated percentiles. |
| Confidence tags & hiring outlook | Central deterministic threshold functions | Prevents arbitrary LLM confidence inflation when sample sizes are small. |
| Executive summary & title polish | Gemini (`with_structured_output`) with deterministic fallback | Improves narrative readability while Pydantic locks down all numeric claims. |
