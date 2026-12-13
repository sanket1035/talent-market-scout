"""Tests for the minimal web UI server and HITL pause/resume API."""

from __future__ import annotations

import json
import threading
import urllib.request
from pathlib import Path

from langgraph.checkpoint.memory import MemorySaver

from app.graph import build_scout_graph
from app.schemas.jobs import JobPosting
from app.ui.server import ScoutWebService, make_handler
from http.server import ThreadingHTTPServer
from tests.conftest import FakeProvider, ScriptedToolChatModel


def test_ui_server_clear_and_ambiguous_hitl_flow(sample_settings, tmp_path: Path) -> None:
    provider = FakeProvider(
        postings_fn=lambda q, loc, p: [
            JobPosting(
                provider="arbeitnow",
                provider_job_id=f"ui-{i}",
                title="Software Engineer",
                company=f"Tech {i}",
                location="Austin, Texas" if "austin" in loc.lower() else "Berlin, Germany",
                description="Python PostgreSQL Docker",
            )
            for i in range(5)
        ]
    )
    graph = build_scout_graph(
        settings=sample_settings,
        llm=ScriptedToolChatModel(),
        providers={"arbeitnow": provider},
        checkpointer=MemorySaver(),
    )
    service = ScoutWebService(graph=graph, output_root=tmp_path)
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(service))
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        # 1. Check UI page and favicon serve cleanly
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as resp:
            assert resp.status == 200
            html = resp.read().decode("utf-8")
            assert "Joveo Talent Market Scout" in html
            assert "/favicon.svg" in html

        with urllib.request.urlopen(f"http://127.0.0.1:{port}/favicon.svg", timeout=5) as fav_resp:
            assert fav_resp.status == 200
            assert "image/svg+xml" in (fav_resp.headers.get("Content-Type") or "")
            assert b"<svg" in fav_resp.read()

        # 2. Ambiguous request triggers interrupt
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/scout/start",
            data=json.dumps({"role": "Engineer", "location": "Texas"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            paused = json.loads(resp.read().decode("utf-8"))
        assert paused["status"] == "interrupted"
        assert paused["thread_id"]
        assert len(paused["interrupt"]["questions"]) >= 2

        # 3. Resume same thread_id with clarification answers
        res_req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/scout/resume",
            data=json.dumps(
                {
                    "thread_id": paused["thread_id"],
                    "answers": {
                        "discipline": "Software",
                        "location_detail": "Austin, Texas",
                        "seniority": "mid-level",
                    },
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(res_req, timeout=5) as resp:
            completed = json.loads(resp.read().decode("utf-8"))
        assert completed["status"] == "completed"
        assert completed["market_brief"]["role"] == "Software Engineer"
        assert completed["market_brief"]["location"] == "Austin, Texas"
        assert (Path(completed["saved_dir"]) / "market_brief.md").exists()
    finally:
        server.shutdown()
        server.server_close()
