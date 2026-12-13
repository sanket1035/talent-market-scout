# Demo Walkthrough Script (2–3 Minutes)

Use this checklist when recording the 2–3 minute assessment walkthrough.

## 0:00 – 0:30 | Problem & Repository Tour
- Introduce **Joveo Talent Market Scout**: helps a Joveo CSM turn a hiring request into an evidence-backed market brief (volume, pay, skills, outlook) in seconds instead of hours.
- Briefly show the repo tree:
  - `app/graph.py` & `app/state.py` (LangGraph `StateGraph`, `ScoutState`, conditional edges, `MemorySaver`)
  - `app/tools/job_search.py` (`@tool search_public_jobs` bound to Gemini via `bind_tools` + `ToolNode`)
  - `app/providers/` (`JobProvider` protocol, live `ArbeitnowProvider`, optional `RemotiveProvider`, `AdzunaProvider` stub)
  - `app/services/` (deterministic normalization, deduplication, compensation percentiles, >200-posting batching)

## 0:30 – 1:15 | Live Run 1: Clear Request (`Data Analyst, Bangalore`)
- Run:
  ```powershell
  .\.venv\Scripts\python.exe -m app.main --role "Data Analyst" --location "Bangalore" --seniority "mid-level" --currency "INR"
  ```
- Point out in the terminal logs:
  - `Clarity assessment | is_clear=True` — skips `interrupt()` automatically.
  - Gemini calls `search_public_jobs` via `ToolNode`, then broadens up to **2 times** when relevant postings are below target.
  - Show the generated `market_brief.md` and `market_brief.json` — highlight how the agent **honestly reports weak Bangalore coverage and 0% salary disclosure** rather than fabricating data.

## 1:15 – 2:15 | Live Run 2: Ambiguous Request (`Engineer, Texas`) — HITL Pause & Resume
- Run:
  ```powershell
  .\.venv\Scripts\python.exe -m app.main --role "Engineer" --location "Texas"
  ```
- Show the graph pausing at `interrupt()` with 1–3 targeted questions (`discipline`, `location_detail`, `seniority`).
- Enter answers interactively (e.g., `Software`, `Austin, Texas`, `Senior`).
- Point out `Resuming thread <thread_id> with clarification answers...` (`Command(resume=...)` on the exact same `thread_id`).
- Show `questions_and_answers.json` and `market_brief.md` with updated role/location and run notes.

## 2:15 – 2:45 | Failure Handling, Tests & Limitations
- Run the offline test suite (`.\.venv\Scripts\python.exe -m pytest -q`) showing all tests passing without live API quota.
- Mention one limitation and mitigation: public Arbeitnow data lacks salaries and non-EU local coverage, so the brief suppresses numeric salary bands and flags data gaps explicitly, while the `JobProvider` protocol makes adding Adzuna/regional boards straightforward.
