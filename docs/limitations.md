# Known Limitations & Evidence Integrity Policy

1. **Provider Geographical Coverage:**
   - The primary live provider (`Arbeitnow`) indexes predominantly European (especially Germany/DACH) and select remote tech postings. Requests targeting cities outside Europe (e.g., Bangalore, Austin/Texas) may return zero or very few locally relevant postings. The agent reports these coverage gaps explicitly instead of inventing postings or misclassifying distant jobs.

2. **Remote vs. Local Scope Separation:**
   - Global/worldwide remote postings are not counted as local city matches unless the user specifies `work_mode="remote"` or a remote location. Mixing remote-only feeds into local-market counts distorts competition and compensation benchmarks.

3. **Missing Salary Disclosure:**
   - Arbeitnow's public API does not return structured salary fields. When 0% (or fewer than 3 / <20%) of unique relevant postings disclose consistent currency + period pay data, `MarketBrief.compensation` reports nulls/caveats and `recommendations.salary_band` stays `None`.

4. **Currency & Pay-Period Incompatibility:**
   - Hourly, monthly, and annual figures—and different currencies (EUR, USD, INR, GBP)—are never converted with guessed FX rates or combined into a single percentile calculation. The analyzer selects the largest coherent `(currency, period)` cohort and documents any excluded disclosures.

5. **Employer Demand Is Not Candidate Supply:**
   - Public job postings measure advertised employer demand only. They do not capture active applicant volume, passive talent pool depth, or offer-acceptance rates. Every `MarketBrief` surfaces this caveat on both hiring recommendations and `HiringOutlook`.

6. **In-Memory Checkpointing:**
   - For assessment portability, LangGraph uses `MemorySaver`. Paused HITL threads remain resumable only while the Python process is running; production deployments should substitute a persistent database-backed checkpointer (e.g., `PostgresSaver`).

7. **API Availability & Rate Limits:**
   - Public APIs can experience timeouts, HTTP 429 rate limits, or upstream schema changes. The provider layer uses bounded timeouts and retries, returning safe error diagnostics in `run_notes.limitations` rather than crashing.

8. **LLM Uncertainty:**
   - Gemini is used for search planning, tool selection, and executive summary phrasing, never as the source of numeric counts, percentiles, or confidence levels. When structured LLM output fails or times out, deterministic fallbacks produce a complete, validated `MarketBrief`.
