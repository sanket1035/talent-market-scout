"""Lightweight HTTP UI server for Talent Market Scout (supports HITL pause/resume)."""

from __future__ import annotations

import argparse
import json
import os
import re
import threading
import uuid
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional

from langgraph.types import Command

from app.config import get_settings
from app.graph import build_scout_graph
from app.logging_config import configure_logging, redact_secrets

_STATIC_DIR = Path(__file__).parent / "static"
_STATIC_INDEX = _STATIC_DIR / "index.html"


def _slugify(text: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", text.strip().lower()).strip("_")
    return cleaned[:40] or "run"


def _save_run_outputs(
    raw_request: Dict[str, Any],
    thread_id: str,
    result: Dict[str, Any],
    output_root: Path,
) -> Path:
    brief = result["market_brief"]
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    slug = _slugify(f"{brief.role}_{brief.location}")
    target_dir = output_root / f"{ts}_{slug}"
    target_dir.mkdir(parents=True, exist_ok=True)

    (target_dir / "request.json").write_text(json.dumps(raw_request, indent=2) + "\n", encoding="utf-8")
    qa_payload = {
        "thread_id": thread_id,
        "clarification_triggered": bool(brief.run_notes.questions_asked),
        "questions_asked": brief.run_notes.questions_asked,
        "answers_received": brief.run_notes.answers_received,
        "assumptions": brief.run_notes.assumptions,
    }
    (target_dir / "questions_and_answers.json").write_text(json.dumps(qa_payload, indent=2) + "\n", encoding="utf-8")
    (target_dir / "market_brief.json").write_text(result["json_report"] + "\n", encoding="utf-8")
    (target_dir / "market_brief.md").write_text(result["markdown_report"], encoding="utf-8")
    return target_dir


class ScoutWebService:
    """Thread-safe controller wrapping a shared compiled LangGraph + checkpointer."""

    def __init__(self, graph: Any, output_root: Path = Path("outputs")) -> None:
        self.graph = graph
        self.output_root = output_root
        self._lock = threading.Lock()
        self._requests_by_thread: Dict[str, Dict[str, Any]] = {}

    def start_run(self, raw_request: Dict[str, Any]) -> Dict[str, Any]:
        thread_id = f"scout-ui-{uuid.uuid4().hex[:8]}"
        with self._lock:
            self._requests_by_thread[thread_id] = raw_request
        config = {"configurable": {"thread_id": thread_id}}
        result = self.graph.invoke({"raw_request": raw_request, "thread_id": thread_id}, config=config)
        return self._format_result(thread_id, result)

    def resume_run(self, thread_id: str, answers: Dict[str, str]) -> Dict[str, Any]:
        with self._lock:
            if thread_id not in self._requests_by_thread:
                raise KeyError(f"Unknown or expired thread_id '{thread_id}'.")
        config = {"configurable": {"thread_id": thread_id}}
        result = self.graph.invoke(Command(resume=answers), config=config)
        return self._format_result(thread_id, result)

    def _format_result(self, thread_id: str, result: Dict[str, Any]) -> Dict[str, Any]:
        if "__interrupt__" in result and result["__interrupt__"]:
            first = result["__interrupt__"][0]
            intr_val = getattr(first, "value", first)
            return {
                "status": "interrupted",
                "thread_id": thread_id,
                "interrupt": intr_val,
            }

        raw_req = self._requests_by_thread.get(thread_id, {})
        saved_dir = _save_run_outputs(raw_req, thread_id, result, self.output_root)
        brief = result["market_brief"]
        return {
            "status": "completed",
            "thread_id": thread_id,
            "saved_dir": str(saved_dir),
            "market_brief": brief.model_dump(mode="json"),
            "json_report": result["json_report"],
            "markdown_report": result["markdown_report"],
        }


def make_handler(service: ScoutWebService, html_bytes: Optional[bytes] = None) -> type[BaseHTTPRequestHandler]:
    """Create an HTTP request handler bound to a ScoutWebService instance."""
    index_payload = html_bytes if html_bytes is not None else _STATIC_INDEX.read_bytes()

    class _Handler(BaseHTTPRequestHandler):
        def _send_json(self, status: int, body: Dict[str, Any]) -> None:
            encoded = json.dumps(body).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:  # noqa: N802
            if self.path in {"/", "/index.html"}:
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(index_payload)))
                self.end_headers()
                self.wfile.write(index_payload)
                return
            if self.path == "/api/health":
                self._send_json(HTTPStatus.OK, {"status": "ok"})
                return
            if self.path in {"/favicon.svg", "/favicon.ico"}:
                fav_file = _STATIC_DIR / "favicon.svg"
                if fav_file.is_file():
                    data = fav_file.read_bytes()
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "image/svg+xml; charset=utf-8")
                    self.send_header("Content-Length", str(len(data)))
                    self.send_header("Cache-Control", "public, max-age=86400")
                    self.end_headers()
                    self.wfile.write(data)
                    return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length") or 0)
            raw_body = self.rfile.read(length) if length > 0 else b"{}"
            try:
                payload = json.loads(raw_body.decode("utf-8"))
            except ValueError:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid JSON request body."})
                return

            try:
                if self.path == "/api/scout/start":
                    resp = service.start_run(payload)
                    self._send_json(HTTPStatus.OK, resp)
                    return
                if self.path == "/api/scout/resume":
                    thread_id = str(payload.get("thread_id") or "").strip()
                    answers = payload.get("answers") or {}
                    if not thread_id:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": "thread_id is required."})
                        return
                    resp = service.resume_run(thread_id, {str(k): str(v) for k, v in answers.items()})
                    self._send_json(HTTPStatus.OK, resp)
                    return
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            except KeyError as exc:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
            except Exception as exc:
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"error": redact_secrets(f"{type(exc).__name__}: {exc}")},
                )

    return _Handler


def run_server(host: str = "127.0.0.1", port: int = 8000) -> None:
    """Start the local Talent Market Scout web UI server."""
    settings = get_settings()
    configure_logging(settings.log_level)
    graph = build_scout_graph(settings=settings)
    service = ScoutWebService(graph=graph)
    server = ThreadingHTTPServer((host, port), make_handler(service))
    print(f"Talent Market Scout UI running at http://{host}:{port}")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down UI server...")
    finally:
        server.server_close()


def main() -> int:
    env_port = os.getenv("PORT")
    default_host = os.getenv("HOST", "0.0.0.0" if env_port else "127.0.0.1")
    default_port = int(env_port) if env_port and env_port.isdigit() else 8000

    parser = argparse.ArgumentParser(description="Run Talent Market Scout Web UI")
    parser.add_argument("--host", default=default_host)
    parser.add_argument("--port", type=int, default=default_port)
    args = parser.parse_args()
    run_server(host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
