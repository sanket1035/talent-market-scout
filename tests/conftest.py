"""Shared pytest fixtures and deterministic fake LLM/provider helpers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel

from app.config import Settings
from app.schemas.hiring import WorkMode
from app.schemas.jobs import JobPosting, ProviderSearchResult


FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture
def sample_settings() -> Settings:
    return Settings(
        google_api_key="test-fake-key-1234567890",
        google_model="gemini-3.5-flash-lite",
        app_env="test",
        log_level="INFO",
        enable_remotive=False,
        max_broadening_retries=2,
        max_tool_cycles=6,
        batch_size=200,
    )


@pytest.fixture
def arbeitnow_fixture_payload() -> Dict[str, Any]:
    return json.loads((FIXTURES_DIR / "arbeitnow_response.json").read_text(encoding="utf-8"))


class ScriptedToolChatModel(BaseChatModel):
    """Deterministic chat model supporting bind_tools and with_structured_output."""

    bound_tools: List[Any] = []
    always_call_tool: bool = False
    structured_overrides: Dict[str, Any] = {}
    call_counter: int = 0

    @property
    def _llm_type(self) -> str:
        return "scripted-test-chat-model"

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> "ScriptedToolChatModel":
        return ScriptedToolChatModel(
            bound_tools=list(tools),
            always_call_tool=self.always_call_tool,
            structured_overrides=self.structured_overrides,
        )

    def with_structured_output(self, schema: Any, **kwargs: Any) -> Any:
        def _invoke(prompt_input: Any) -> Any:
            name = getattr(schema, "__name__", str(schema))
            if name in self.structured_overrides:
                override = self.structured_overrides[name]
                return override(prompt_input) if callable(override) else override
            if isinstance(schema, type) and issubclass(schema, BaseModel):
                # Trigger deterministic fallback cleanly by raising or returning default valid fields
                raise RuntimeError(f"Deterministic fallback for {name}")
            return {}

        return RunnableLambda(_invoke)

    def _generate(
        self,
        messages: List[BaseMessage],
        stop: Optional[List[str]] = None,
        **kwargs: Any,
    ) -> ChatResult:
        self.call_counter += 1
        last = messages[-1] if messages else None

        # Always issue a tool call if requested (used to test max_tool_cycles guard)
        if self.always_call_tool or not isinstance(last, ToolMessage):
            tool_name = self.bound_tools[0].name if self.bound_tools else "search_public_jobs"
            # Extract query/location hint from last HumanMessage when available
            query = "Data Analyst"
            location = "Berlin"
            for m in reversed(messages):
                content = getattr(m, "content", "")
                if isinstance(content, str) and "Search terms" in content:
                    if '"' in content:
                        parts = content.split('"')
                        if len(parts) >= 2:
                            query = parts[1]
                    if "Target location: '" in content:
                        loc_part = content.split("Target location: '", 1)[1].split("'", 1)[0]
                        location = loc_part
                    break

            msg = AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": tool_name,
                        "args": {"query": query, "location": location, "page": 1, "page_size": 100},
                        "id": f"call_test_{self.call_counter}",
                        "type": "tool_call",
                    }
                ],
            )
            return ChatResult(generations=[ChatGeneration(message=msg)])

        # After ToolMessage, summarize cleanly with no further tool calls
        return ChatResult(
            generations=[ChatGeneration(message=AIMessage(content="Fetched job postings from public provider."))]
        )


class FakeProvider:
    """In-memory JobProvider stub for graph and tool tests."""

    name = "arbeitnow"
    scope_description = "Test provider stub."

    def __init__(
        self,
        postings_fn: Optional[Callable[[str, str, int], List[JobPosting]]] = None,
        error_to_raise: Optional[Exception] = None,
    ) -> None:
        self.postings_fn = postings_fn
        self.error_to_raise = error_to_raise
        self.calls: List[Dict[str, Any]] = []

    def search_jobs(
        self,
        query: str,
        location: str,
        *,
        page: int = 1,
        page_size: int = 100,
        work_mode: WorkMode = "any",
    ) -> ProviderSearchResult:
        self.calls.append({"query": query, "location": location, "page": page, "page_size": page_size})
        if self.error_to_raise is not None:
            raise self.error_to_raise
        postings = self.postings_fn(query, location, page) if self.postings_fn else []
        return ProviderSearchResult(
            provider=self.name,
            postings=postings[:page_size],
            total_fetched=len(postings[:page_size]),
            pages_fetched=1,
            has_more=False,
            warnings=[],
            scope_note=self.scope_description,
        )
