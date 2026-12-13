# Assessment Write-Up — Joveo Talent Market Scout Agent

## 1. Architecture & Design Rationale

Talent Market Scout is built as an inspectable **LangGraph `StateGraph`** rather than a single monolithic prompt or hardcoded pipeline. State is explicitly typed via `ScoutState` (`app/state.py`), making every intermediate artifact—clarification history, `SearchPlan`, bound tool-call messages, deduplicated postings, batch summaries, and the final Pydantic `MarketBrief`—checkpointable and auditable.

Key design choices:
- **Separation of deterministic analytics from LLM reasoning:** Gemini (`gemini-3.5-flash-lite` via `langchain-google-genai`) handles ambiguity refinement, search planning, `search_public_jobs` tool invocation (`bind_tools` + `ToolNode`), and concise narrative synthesis (`with_structured_output`). All counts, deduplication, skill normalization, >200-posting batch merging, salary percentiles, confidence thresholds, and `salary_band` suppression rules are executed deterministically in Python so the model can never invent evidence.
- **Provider abstraction (`JobProvider`):** `ArbeitnowProvider` supplies live public postings today; `RemotiveProvider` is available as an opt-in remote-only source; `AdzunaProvider` defines the future country-level adapter boundary without blocking execution when credentials are unavailable.

## 2. Human-in-the-Loop (HITL)

Clarity assessment (`assess_clarity`) inspects role specificity and geographic precision before any API calls occur:
- **Fast path:** Specific requests such as `Data Analyst` in `Bangalore` skip clarification entirely (`clarification_needed = False`).
- **Pause & resume:** Ambiguous requests such as `Engineer` in `Texas` route to `clarify_request`, which invokes LangGraph's `interrupt()` with 1–3 targeted questions (discipline, target metro/remote scope, seniority) while saving state in `MemorySaver` under a unique `thread_id`. The CLI collects answers and resumes the exact same `thread_id` with `Command(resume=answers)`.
- **Vague answer handling:** `validate_clarification` maps valid replies into `HiringRequest` and allows at most one focused follow-up within the 3-question budget; if answers remain vague, it logs explicit assumptions and proceeds cleanly instead of looping infinitely.

## 3. Failure Modes & Mitigations

1. **Weak geographic coverage in public feeds:** Arbeitnow's free public API primarily indexes European (especially Germany/DACH) and select remote postings. When a user queries `Bangalore` or `Texas`, location relevance checks (`evaluate_location_relevance`) exclude non-matching European postings instead of hallucinating relevance or treating company-description mentions as job locations, and the brief explicitly reports `0` local matches and provider limitations.
2. **Missing or mixed compensation data:** Arbeitnow postings do not include structured salary fields. Rather than fabricating numbers or guessing pay periods, compensation analysis reports `0%` disclosure and sets `recommendations.salary_band = None`. Mixed currencies/periods are never combined into a single percentile calculation.
3. **API failures, rate limits, and infinite loops:** `ArbeitnowProvider` enforces connect/read timeouts, bounded retries on `429`/`5xx`, and JSON schema checks. `search_public_jobs` returns structured JSON error payloads to `ToolNode`, while `max_tool_cycles` (`6`) and `max_broadening_retries` (`2`) prevent runaway agent loops.
4. **In-memory checkpointing:** `MemorySaver` preserves thread state during a process run, meaning a process crash loses paused threads.

## 4. What Comes Next (Production Readiness)

Before deploying for Joveo CSMs in production:
1. **Persistent checkpointer:** Swap `MemorySaver` for `PostgresSaver` / Redis-backed LangGraph checkpointing so multi-turn HITL sessions survive restarts.
2. **Regional job providers:** Activate Adzuna (or licensed regional feeds/aggregators) via the existing `JobProvider` protocol to deliver comprehensive India, US, and global coverage with structured salary fields.
3. **Secrets, observability, and rate-limit governance:** Move keys to a secrets manager, attach OpenTelemetry/LangSmith tracing (with PII/key scrubbing), and add distributed caching/rate-limiting across concurrent CSM requests.
4. **Supply-side context:** Pair job-ad demand signals with internal ATS/CRM historical application and time-to-fill data, since public postings alone measure employer demand rather than candidate supply.
