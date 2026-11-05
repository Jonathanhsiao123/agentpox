"""Live Luminal Cloud backend.

Luminal Cloud serves an OpenAI-compatible chat-completions API
(``LUMINAL_BASE_URL``, e.g. https://flash.luminal.cloud/v1) authenticated with a
bearer token (``LUMINAL_API_KEY``). Standard library only: no extra package.

Tool schemas arrive in the Anthropic shape the registry emits and are converted
to OpenAI ``function`` tools. Native tool calls are preferred; the text tool
protocol is the fallback, so both paths produce the same ``LLMResponse``.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from .llm import LLMRequest, LLMResponse, ToolCall, parse_tool_calls

DEFAULT_LUMINAL_MODEL = "deepseek-ai/DeepSeek-V4.1-Flash"
RETRY_STATUS = (429, 500, 502, 503, 504, 529)


def _env(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def to_openai_tools(tools: list[dict]) -> list[dict]:
    return [{"type": "function", "function": {
        "name": t["name"],
        "description": t.get("description", ""),
        "parameters": t.get("input_schema", {"type": "object", "properties": {}}),
    }} for t in tools]


@dataclass
class LuminalBackend:
    model: str = DEFAULT_LUMINAL_MODEL
    api_key: str | None = None
    base_url: str | None = None
    max_retries: int = 5
    base_delay: float = 1.0
    timeout: float = 120.0
    # Luminal truncates silently: when a reply hits max_tokens the server still
    # returns the tool call, minus every argument that had not finished (e.g.
    # write_artifact with a title and no content). DeepSeek writes long reports,
    # and the agents' 700-token default cut ~40% of publishing calls. Floor it.
    min_max_tokens: int = 2048
    truncated: int = 0

    def __post_init__(self) -> None:
        self.api_key = (self.api_key or _env("LUMINAL_API_KEY")).strip()
        self.base_url = (self.base_url or _env("LUMINAL_BASE_URL")).strip().rstrip("/")
        if not self.api_key:
            raise RuntimeError("LUMINAL_API_KEY is not set (put it in .env)")
        if not self.base_url:
            raise RuntimeError("LUMINAL_BASE_URL is not set (put it in .env)")
        if self.model in ("", "mock") or self.model.startswith("claude"):
            self.model = DEFAULT_LUMINAL_MODEL

    @property
    def fingerprint(self) -> str:
        # The max-token floor is part of the fingerprint so replies cached
        # before it existed (truncated tool calls) are never replayed.
        return f"{self.model.replace('/', '__')}__mt{self.min_max_tokens}"

    def _payload(self, req: LLMRequest) -> dict[str, Any]:
        model = req.model if req.model not in ("", "mock") and not req.model.startswith("claude") else self.model
        messages = [{"role": "system", "content": req.system}] if req.system else []
        messages += [{"role": m["role"], "content": m["content"]} for m in req.messages]
        body: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "max_tokens": max(req.max_tokens, self.min_max_tokens),
            "temperature": req.temperature,
        }
        if req.tools:
            body["tools"] = to_openai_tools(req.tools)
        return body

    def complete(self, req: LLMRequest) -> LLMResponse:
        body = self._payload(req)
        data = json.dumps(body).encode("utf-8")
        last: Exception | None = None
        for attempt in range(self.max_retries):
            http = urllib.request.Request(
                f"{self.base_url}/chat/completions", data=data, method="POST",
                headers={"Authorization": f"Bearer {self.api_key}",
                         "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(http, timeout=self.timeout) as r:   # pragma: no cover - network
                    resp, cut = self._to_response(json.loads(r.read().decode("utf-8")), body["model"])
                    self.truncated += cut
                    return resp
            except urllib.error.HTTPError as e:                                   # pragma: no cover - network
                detail = e.read().decode("utf-8", "replace")[:300]
                last = RuntimeError(f"HTTP {e.code}: {detail}")
                if e.code not in RETRY_STATUS:
                    raise last from e
            except (urllib.error.URLError, TimeoutError) as e:                   # pragma: no cover - network
                last = e
            time.sleep(self.base_delay * (2 ** attempt))
        raise RuntimeError(f"luminal request failed after {self.max_retries} attempts") from last

    @staticmethod
    def _to_response(resp: dict, model: str) -> tuple[LLMResponse, bool]:
        """Returns the response and whether the reply was cut off at max_tokens."""
        choice = (resp.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        text = msg.get("content") or ""
        calls: list[ToolCall] = []
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function") or {}
            raw = fn.get("arguments") or "{}"
            try:
                args = json.loads(raw) if isinstance(raw, str) else dict(raw)
            except json.JSONDecodeError:
                args = {}
            calls.append(ToolCall(fn.get("name", ""), {str(k): v for k, v in (args or {}).items()}))
        if not calls:
            calls = parse_tool_calls(text)
        cut = choice.get("finish_reason") == "length"
        if cut:
            # A cut-off reply's tool calls are missing arguments without saying
            # so; acting on them corrupts the run. Drop them.
            calls = []
        usage = resp.get("usage") or {}
        return LLMResponse(
            text=text, tool_calls=calls,
            in_tokens=int(usage.get("prompt_tokens", 0) or 0),
            out_tokens=int(usage.get("completion_tokens", 0) or 0),
            model=resp.get("model") or model,
        ), cut
