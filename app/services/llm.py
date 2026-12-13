"""Gemini LLM factory and safe response text extraction helpers."""

from __future__ import annotations

from typing import Any, Optional

from langchain_google_genai import ChatGoogleGenerativeAI

from app.config import Settings


def build_gemini_chat_model(
    settings: Settings,
    *,
    temperature: Optional[float] = None,
    max_retries: int = 2,
) -> ChatGoogleGenerativeAI:
    """Create a configured ChatGoogleGenerativeAI client from validated settings."""
    kwargs: dict[str, Any] = {
        "model": settings.google_model,
        "google_api_key": settings.google_api_key,
        "max_retries": max_retries,
    }
    if temperature is not None:
        kwargs["temperature"] = temperature
    return ChatGoogleGenerativeAI(**kwargs)


def extract_response_text(content: Any) -> str:
    """Safely extract text from Gemini response.content (string or list of blocks)."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                if block.strip():
                    parts.append(block.strip())
            elif isinstance(block, dict):
                if block.get("type") == "text" and isinstance(block.get("text"), str):
                    text = block["text"].strip()
                    if text:
                        parts.append(text)
                elif isinstance(block.get("text"), str):
                    text = block["text"].strip()
                    if text:
                        parts.append(text)
            elif hasattr(block, "text") and isinstance(getattr(block, "text"), str):
                text = getattr(block, "text").strip()
                if text:
                    parts.append(text)
        return "\n".join(parts).strip()
    return str(content).strip()
