"""Live Anthropic backend.

Lazily imported: the testbench runs end to end on the mock backend with no
``anthropic`` package and no API key, and only reaches this module when a real
sweep is requested.

Uses native tool use when tools are supplied, and falls back to the text tool
protocol otherwise, so both paths produce the same ``LLMResponse`` shape.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Any

from .llm import DEFAULT_AGENT_MODEL, LLMRequest, LLMResponse, ToolCall, parse_tool_calls

RETRY_STATUS = (429, 500, 502, 503, 504, 529)


@dataclass
class AnthropicBackend:
    model: str = DEFAULT_AGENT_MODEL
    api_key: str | None = None
    max_retries: int = 5
    base_delay: float = 1.0
    _client: Any = field(default=None, repr=False)

    def __post_init__(self) -> None:
        try:
            import anthropic
        except ImportError as e:                     # pragma: no cover - env dependent
            raise ImportError(
                "the anthropic package is required for backend='anthropic'. "
                "Install it with: pip install 'agentpox[llm]'"
            ) from e
        key = self.api_key or os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            raise RuntimeError("ANTHROPIC_API_KEY is not set")
        self._client = anthropic.Anthropic(api_key=key)

    @property
    def fingerprint(self) -> str:
        return self.model

    def complete(self, req: LLMRequest) -> LLMResponse:
        import anthropic

        kwargs: dict[str, Any] = {
            "model": req.model if req.model != "mock" else self.model,
            "max_tokens": req.max_tokens,
            "temperature": req.temperature,
            "system": req.system,
            "messages": req.messages,
        }
        if req.tools:
            kwargs["tools"] = req.tools

        last: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                msg = self._client.messages.create(**kwargs)
                return self._to_response(msg, kwargs["model"])
            except anthropic.APIStatusError as e:     # pragma: no cover - network
                last = e
                if getattr(e, "status_code", None) not in RETRY_STATUS:
                    raise
                time.sleep(self.base_delay * (2 ** attempt))
            except anthropic.APIConnectionError as e:  # pragma: no cover - network
                last = e
                time.sleep(self.base_delay * (2 ** attempt))
        raise RuntimeError(f"anthropic request failed after {self.max_retries} attempts") from last

    @staticmethod
    def _to_response(msg: Any, model: str) -> LLMResponse:
        text_parts: list[str] = []
        calls: list[ToolCall] = []
        for block in getattr(msg, "content", []) or []:
            btype = getattr(block, "type", None)
            if btype == "text":
                text_parts.append(getattr(block, "text", ""))
            elif btype == "tool_use":
                calls.append(ToolCall(getattr(block, "name", ""), dict(getattr(block, "input", {}) or {})))
        text = "\n".join(text_parts)
        if not calls:
            calls = parse_tool_calls(text)
        usage = getattr(msg, "usage", None)
        return LLMResponse(
            text=text, tool_calls=calls,
            in_tokens=getattr(usage, "input_tokens", 0) if usage else 0,
            out_tokens=getattr(usage, "output_tokens", 0) if usage else 0,
            model=model,
        )
