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
import random
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .llm import LLMRequest, LLMResponse, ToolCall, parse_tool_calls
from .pacer import SharedPacer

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
    # Network errors and 5xx: exponential backoff, ~25 min of tolerance so a
    # brief outage does not kill a multi-hour sweep. 429s are handled by the
    # shared pacer (see pacer.py) and have their own, larger budget.
    max_retries: int = 15
    max_throttles: int = 60
    base_delay: float = 2.0
    max_delay: float = 120.0
    timeout: float = 120.0
    # Shared cross-process pacer. LUMINAL_RPM sets the starting rate,
    # LUMINAL_MAX_RPM the ceiling (raise it if Luminal raises the key's limit),
    # LUMINAL_PACER=0 disables pacing.
    pacer: SharedPacer | None = None
    # Luminal truncates silently: when a reply hits max_tokens the server still
    # returns the tool call, minus every argument that had not finished (e.g.
    # write_artifact with a title and no content). DeepSeek writes long reports,
    # and the agents' 700-token default cut ~40% of publishing calls. Floor it.
    min_max_tokens: int = 2048
    truncated: int = 0
    # Some providers (e.g. Groq) sit behind Cloudflare, which 403s (error 1010)
    # the default urllib User-Agent. A generic honest client name passes.
    user_agent: str = "agentpox-research/1.0"

    def __post_init__(self) -> None:
        self.api_key = (self.api_key or _env("LUMINAL_API_KEY")).strip()
        self.base_url = (self.base_url or _env("LUMINAL_BASE_URL")).strip().rstrip("/")
        if not self.api_key:
            raise RuntimeError("LUMINAL_API_KEY is not set (put it in .env)")
        if not self.base_url:
            raise RuntimeError("LUMINAL_BASE_URL is not set (put it in .env)")
        if self.model in ("", "mock") or self.model.startswith("claude"):
            self.model = DEFAULT_LUMINAL_MODEL
        if self.pacer is None and _env("LUMINAL_PACER") not in ("0", "false", "off"):
            self.pacer = SharedPacer(
                Path(_env("LUMINAL_PACER_FILE") or ".cache/luminal_pacer.json"),
                rpm=float(_env("LUMINAL_RPM") or 60),
                max_rpm=float(_env("LUMINAL_MAX_RPM") or 600),
            )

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
        errors = throttles = 0
        while errors < self.max_retries and throttles < self.max_throttles:
            if self.pacer is not None:
                self.pacer.acquire()
            http = urllib.request.Request(
                f"{self.base_url}/chat/completions", data=data, method="POST",
                headers={"Authorization": f"Bearer {self.api_key}",
                         "Content-Type": "application/json",
                         "User-Agent": self.user_agent})
            try:
                with urllib.request.urlopen(http, timeout=self.timeout) as r:   # pragma: no cover - network
                    resp, cut = self._to_response(json.loads(r.read().decode("utf-8")), body["model"])
                self.truncated += cut
                if self.pacer is not None:
                    self.pacer.on_success()
                return resp
            except urllib.error.HTTPError as e:                                   # pragma: no cover - network
                detail = e.read().decode("utf-8", "replace")[:300]
                last = RuntimeError(f"HTTP {e.code}: {detail}")
                if e.code not in RETRY_STATUS:
                    raise last from e
                retry_after = e.headers.get("Retry-After") if e.headers else None
                if e.code == 429 and self.pacer is not None:
                    throttles += 1
                    try:
                        ra = float(retry_after) if retry_after is not None else None
                    except ValueError:
                        ra = None
                    self.pacer.on_throttle(ra)     # slows every process sharing the key
                    continue
                errors += 1
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:  # pragma: no cover - network
                last = e
                retry_after = None
                errors += 1
            time.sleep(self._backoff(errors - 1, retry_after))
        raise RuntimeError(f"luminal request failed after {errors} errors and "
                           f"{throttles} rate-limit responses") from last

    def _backoff(self, attempt: int, retry_after: str | None = None) -> float:
        """Exponential backoff with jitter, so parallel sweeps throttled in the
        same second do not all retry in the same second. A server-supplied
        Retry-After wins when present."""
        try:
            if retry_after is not None:
                return min(self.max_delay, max(0.0, float(retry_after))) + random.uniform(0, 1)
        except ValueError:
            pass
        d = min(self.max_delay, self.base_delay * (2 ** attempt))
        return d * random.uniform(0.5, 1.0)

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
