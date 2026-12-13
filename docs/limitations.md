# Known Limitations & Evidence Integrity Policy

1. **Provider Geographical & Quota Coverage:**
   - **Adzuna Jobs API v1** covers national markets (India, US, UK, Germany, etc.) when `ADZUNA_APP_ID` / `ADZUNA_APP_KEY` are configured, with trial keys limited to 25 test calls.
   - **Arbeitnow** (default keyless fallback) indexes predominantly European (Germany/DACH) and select remote postings; non-European queries on Arbeitnow alone may return zero local matches, which the agent reports explicitly rather than fabricating data.

2. **Remote vs. Local Scope Separation:**
   - Global/worldwide remote postings are not counted as local city matches unless the user specifies `work_mode="remote"` or a remote location. Mixing remote-only feeds into local-market counts distorts competition and compensation benchmarks.

3. **Missing or Predicted Salary Disclosure:**
   - Arbeitnow postings omit structured salary fields, while some Adzuna postings include platform-estimated figures (`salary_is_predicted=1`). When fewer than 3 postings (or <20%) disclose usable pay data, `recommendations.salary_band` stays `None`, and predicted Adzuna figures are flagged explicitly in caveats.

4. **Currency & Pay-Period Incompatibility:**
   - Hourly, monthly, and annual figures—and different currencies (EUR, USD, INR, GBP)—are never converted with guessed FX rates or combined into a single percentile calculation. The analyzer selects the largest coherent `(currency, period)` cohort and documents any excluded disclosures.

5. **Employer Demand Is Not Candidate Supply:**
   - Public job postings measure advertised employer demand only. They do not capture active applicant volume, passive talent pool depth, or offer-acceptance rates. Every `MarketBrief` surfaces this caveat on both hiring recommendations and `HiringOutlook`.

6. **In-Memory Checkpointing:**
   - By default, LangGraph uses `MemorySaver`. Paused HITL threads remain resumable only while the Python process is running; production deployments should substitute a persistent database-backed checkpointer (e.g., `PostgresSaver`).

7. **API Availability & Rate Limits:**
   - Public APIs can experience timeouts, HTTP 429 rate limits, or upstream schema changes. The provider layer uses bounded timeouts, caching, and retries, returning safe diagnostics in `run_notes.limitations` rather than crashing.

8. **LLM Uncertainty:**
   - Gemini is used for search planning, tool selection, and executive summary phrasing, never as the source of numeric counts, percentiles, or confidence levels. When structured LLM output fails or times out, deterministic fallbacks produce a complete, validated `MarketBrief`.
