"""Command-line entry point for Talent Market Scout Agent."""

from __future__ import annotations

import argparse
import json
import re
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from langgraph.types import Command

from app.config import ConfigurationError, get_settings
from app.graph import build_scout_graph
from app.logging_config import configure_logging, redact_secrets


def _slugify(text: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", text.strip().lower()).strip("_")
    return cleaned[:40] or "run"


def _prompt_interactive_request() -> Dict[str, Any]:
    print("=== Joveo Talent Market Scout ===")
    role = input("Target role (required, e.g. Data Analyst): ").strip()
    location = input("Target location (required, e.g. Bangalore or Berlin): ").strip()
    seniority = input("Seniority (optional, e.g. mid-level, senior) [skip]: ").strip() or None
    work_mode = input("Work mode [any/remote/hybrid/onsite] (default: any): ").strip().lower() or "any"
    if work_mode not in {"any", "remote", "hybrid", "onsite"}:
        work_mode = "any"
    currency = input("Preferred currency (optional, e.g. EUR, USD, INR) [skip]: ").strip().upper() or None
    target_raw = input("Target number of postings (default: 25): ").strip()
    target_postings = int(target_raw) if target_raw.isdigit() else 25

    payload: Dict[str, Any] = {
        "role": role,
        "location": location,
        "work_mode": work_mode,
        "target_postings": target_postings,
    }
    if seniority:
        payload["seniority"] = seniority
    if currency:
        payload["currency"] = currency
    return payload


def _collect_interrupt_answers(
    interrupt_payload: Any,
    *,
    preset_answers: Optional[Dict[str, str]] = None,
    non_interactive: bool = False,
) -> Dict[str, str]:
    payload = interrupt_payload if isinstance(interrupt_payload, dict) else {}
    questions = payload.get("questions") or []
    reason = payload.get("reason") or "Additional clarification is requested."
    round_num = payload.get("round") or 1

    print(f"\n--- Clarification Required (Round {round_num}) ---")
    print(f"Reason: {reason}\n")

    answers: Dict[str, str] = {}
    for idx, q in enumerate(questions, start=1):
        if isinstance(q, dict):
            field = str(q.get("field") or f"q{idx}")
            q_text = str(q.get("question") or "")
            why = str(q.get("why_it_matters") or "")
        else:
            field = f"q{idx}"
            q_text = str(q)
            why = ""

        print(f"{idx}. [{field}] {q_text}")
        if why:
            print(f"   Why it matters: {why}")

        if preset_answers is not None and field in preset_answers:
            ans = str(preset_answers[field]).strip()
            print(f"   Answer (preset): {ans}")
        elif non_interactive:
            ans = ""
            print("   Answer (non-interactive empty -> fallback assumption)")
        else:
            ans = input(f"   Your answer for [{field}]: ").strip()
        answers[field] = ans

    return answers


def run_scout_session(
    raw_request: Dict[str, Any],
    *,
    output_dir: Optional[Path] = None,
    preset_answers: Optional[Dict[str, str]] = None,
    non_interactive: bool = False,
    thread_id: Optional[str] = None,
    graph: Any = None,
) -> Dict[str, Any]:
    """Execute a full LangGraph Talent Market Scout session, handling HITL interrupts."""
    active_graph = graph
    if active_graph is None:
        settings = get_settings()
        configure_logging(settings.log_level)
        active_graph = build_scout_graph(settings=settings)

    active_thread = thread_id or f"scout-{uuid.uuid4().hex[:10]}"
    config = {"configurable": {"thread_id": active_thread}}

    print(f"\nStarting run (thread_id={active_thread})...")
    result = active_graph.invoke({"raw_request": raw_request, "thread_id": active_thread}, config=config)

    while "__interrupt__" in result and result["__interrupt__"]:
        interrupt_items = result["__interrupt__"]
        first_interrupt = interrupt_items[0]
        interrupt_value = getattr(first_interrupt, "value", first_interrupt)
        answers = _collect_interrupt_answers(
            interrupt_value,
            preset_answers=preset_answers,
            non_interactive=non_interactive,
        )
        print(f"\nResuming thread {active_thread} with clarification answers...")
        result = active_graph.invoke(Command(resume=answers), config=config)

    brief = result.get("market_brief")
    json_report = result.get("json_report")
    md_report = result.get("markdown_report")
    if brief is None or not json_report or not md_report:
        raise RuntimeError("Workflow completed without producing a validated MarketBrief.")

    target_dir = output_dir
    if target_dir is None:
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        slug = _slugify(f"{brief.role}_{brief.location}")
        target_dir = Path("outputs") / f"{ts}_{slug}"

    target_dir.mkdir(parents=True, exist_ok=True)
    (target_dir / "request.json").write_text(json.dumps(raw_request, indent=2) + "\n", encoding="utf-8")
    qa_payload = {
        "thread_id": active_thread,
        "clarification_triggered": bool(brief.run_notes.questions_asked),
        "questions_asked": brief.run_notes.questions_asked,
        "answers_received": brief.run_notes.answers_received,
        "assumptions": brief.run_notes.assumptions,
    }
    (target_dir / "questions_and_answers.json").write_text(json.dumps(qa_payload, indent=2) + "\n", encoding="utf-8")
    (target_dir / "market_brief.json").write_text(json_report + "\n", encoding="utf-8")
    (target_dir / "market_brief.md").write_text(md_report, encoding="utf-8")

    print(f"\nReport saved to: {target_dir.resolve()}")
    print(f"Hiring Outlook: {brief.hiring_outlook.label} — {brief.hiring_outlook.reason}")
    print(f"Raw postings: {brief.run_notes.raw_postings_count} | Unique relevant: {brief.run_notes.unique_postings_count}")
    return result


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Joveo Talent Market Scout Agent CLI")
    parser.add_argument("--role", help="Target role/title (e.g. 'Data Analyst')")
    parser.add_argument("--location", help="Target location (e.g. 'Bangalore' or 'Berlin')")
    parser.add_argument("--seniority", help="Optional seniority level")
    parser.add_argument("--work-mode", default="any", choices=["any", "remote", "hybrid", "onsite"])
    parser.add_argument("--employment-type", help="Optional employment type")
    parser.add_argument("--currency", help="Preferred reporting currency (e.g. EUR, USD, INR)")
    parser.add_argument("--target-postings", type=int, default=25)
    parser.add_argument("--date-range-days", type=int, default=30)
    parser.add_argument("--request-json", help="Path to JSON file containing HiringRequest fields")
    parser.add_argument("--answers-json", help="Path to JSON file with preset clarification answers")
    parser.add_argument("--output-dir", help="Directory where request/QA/JSON/Markdown outputs are written")
    parser.add_argument("--non-interactive", action="store_true", help="Do not block on stdin prompts")
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    try:
        if args.request_json:
            raw_request = json.loads(Path(args.request_json).read_text(encoding="utf-8"))
        elif args.role and args.location:
            raw_request = {
                "role": args.role,
                "location": args.location,
                "work_mode": args.work_mode,
                "target_postings": args.target_postings,
                "date_range_days": args.date_range_days,
            }
            if args.seniority:
                raw_request["seniority"] = args.seniority
            if args.employment_type:
                raw_request["employment_type"] = args.employment_type
            if args.currency:
                raw_request["currency"] = args.currency
        elif args.non_interactive:
            print("Error: --role and --location (or --request-json) are required in --non-interactive mode.", file=sys.stderr)
            return 2
        else:
            raw_request = _prompt_interactive_request()

        preset_answers: Optional[Dict[str, str]] = None
        if args.answers_json:
            loaded = json.loads(Path(args.answers_json).read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                preset_answers = {str(k): str(v) for k, v in loaded.items()}

        out_dir = Path(args.output_dir) if args.output_dir else None
        run_scout_session(
            raw_request,
            output_dir=out_dir,
            preset_answers=preset_answers,
            non_interactive=args.non_interactive,
        )
        return 0
    except ConfigurationError as exc:
        print(f"Configuration error: {redact_secrets(str(exc))}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nInterrupted by user.", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"Error: {redact_secrets(f'{type(exc).__name__}: {exc}')}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
