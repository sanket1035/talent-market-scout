# Assessment Write-Up — Joveo Talent Market Scout Agent

## 1. Architecture & Design Rationale

Talent Market Scout is built as an inspectable **LangGraph `StateGraph`** (`app/graph.py`) rather than a single monolithic prompt or hardcoded script. Every transition reads and updates a typed `ScoutState` (`TypedDict` in `app/state.py`), keeping intake data, clarification history, `SearchPlan`, bound tool-call messages, deduplicated postings, >200-posting batch metrics, and the final Pydantic `MarketBrief` checkpointable and auditable.

Key design choices:
- **Deterministic analytics vs. LLM reasoning:** Gemini (`gemini-3.5-flash-lite` via `langchain-google-genai`) handles ambiguity refinement, search planning, bounded tool calling (`@tool search_public_jobs` bound with `bind_tools` and executed via `ToolNode`), and concise narrative synthesis (`with_structured_output`). All deduplication, skill canonicalization (each skill counted at most once per posting), >200-posting batch merging, salary percentiles, confidence thresholds, and `salary_band` suppression rules are computed deterministically in Python so the model can never invent evidence.
- **Explicit routing & retry cap:** Two conditional edges govern control flow—`route_after_clarity` (skip vs. clarify) and `route_after_normalize` (broaden up to **2 retries** when relevant postings are below target, then proceed with explicit caveats).
- **Provider abstraction (`JobProvider`):** `AdzunaProvider` activates automatically when `ADZUNA_APP_ID`/`ADZUNA_APP_KEY` are configured (covering country-level markets such as India, US, UK, and Germany with caching and structured salaries), while `ArbeitnowProvider` serves as an always-on keyless public feed and `RemotiveProvider` is an opt-in remote-only adapter.

## 2. Human-in-the-Loop (HITL)

Before calling any job API, `assess_clarity` evaluates role specificity and geographic precision:
- **Fast path:** Specific requests (e.g., `Data Analyst, Bangalore` or `Software Engineer, Berlin`) skip clarification (`clarification_needed = False`) and move directly to `plan_search`.
- **Pause & resume:** Ambiguous requests (e.g., `Engineer, Texas`) route to `clarify_request`, which invokes LangGraph's `interrupt()` with 1–3 targeted questions (`discipline`, `location_detail`, `seniority`) while `MemorySaver` checkpoints state under a unique `thread_id`. Both the CLI (`app/main.py`) and the Web UI (`app/ui/server.py`) resume the exact same `thread_id` with `Command(resume=answers)`.
- **Vague answer handling:** `validate_clarification` updates `HiringRequest` from valid answers and permits at most one focused follow-up within the 3-question budget; if responses stay vague, explicit assumptions are recorded so the workflow never stalls.

## 3. Failure Modes & Mitigations

1. **Provider geographic & quota gaps:** Arbeitnow indexes primarily European/remote roles and omits structured salaries; Adzuna's pending-activation tier is capped at 25 test calls. Location matching (`evaluate_location_relevance`) inspects only `location`/`remote` fields (never company descriptions) so out-of-scope postings are filtered honestly instead of inflated, and Adzuna quota/429 errors fall back safely to Arbeitnow.
2. **Missing, predicted, or mixed compensation:** Arbeitnow returns no pay fields, and some Adzuna records carry `salary_is_predicted=1`. The compensation engine never mixes currencies or pay periods (hourly vs. annual), excludes unknown-period values, flags predicted salaries, and sets `recommendations.salary_band = None` when usable disclosures fall below 3 postings or 20%.
3. **API failures & infinite agent loops:** Network timeouts, HTTP 429/5xx, malformed JSON, and LLM schema/rate-limit errors are caught cleanly via structured tool error payloads, deterministic fallbacks, `max_tool_cycles` (`6`), and `max_broadening_retries` (`2`).
4. **In-memory checkpointing:** `MemorySaver` preserves paused HITL threads only within the active server/CLI process; restarts clear in-memory threads.

## 4. What's Next (With More Time)

1. **Persistent checkpointing & long-term memory:** Replace `MemorySaver` with `PostgresSaver` for durable HITL sessions across restarts, and add a LangGraph `Store` to remember CSM preferences (default currency, target volume) across runs.
2. **Parallel batching & full API tiers:** Upgrade to full Adzuna/licensed regional feeds and parallelize >200-posting batch analysis via LangGraph's `Send` API.
3. **Production observability & supply signals:** Add secrets-manager integration, OpenTelemetry/LangSmith tracing with key redaction, and internal ATS applicant-supply benchmarks alongside public demand postings.
