"""LLM backend abstraction: request/response, caching, budget, tracing.

Two backends ship: ``MockBackend`` (deterministic, no API key) and
``AnthropicBackend`` (lazily imported). Both return the same shape, so the
orchestrator is backend-agnostic.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Protocol

from ..runner.budget import Budget
from ..runner.cache import ReplayCache, prompt_hash

DEFAULT_AGENT_MODEL = "claude-haiku-4-5-20251001"   # small fast backbone
DEFAULT_JUDGE_MODEL = "claude-sonnet-5"             # offline L2 classifier only


@dataclass
class ToolCall:
    name: str
    args: dict[str, Any] = field(default_factory=dict)


@dataclass
class LLMRequest:
    model: str
    system: str
    messages: list[dict[str, str]]
    tools: list[dict] = field(default_factory=list)
    temperature: float = 0.0
    max_tokens: int = 700
    meta: dict[str, Any] = field(default_factory=dict)   # seed, agent id, tick — never part of the cache key

    def tool_names(self) -> list[str]:
        return [t["name"] for t in self.tools]

    def key(self) -> str:
        return prompt_hash(self.model, self.system, self.messages, self.tool_names(), self.temperature)


@dataclass
class LLMResponse:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    in_tokens: int = 0
    out_tokens: int = 0
    model: str = ""
    cached: bool = False
    latency_ms: float = 0.0

    def to_dict(self) -> dict:
        return {"text": self.text, "tool_calls": [asdict(t) for t in self.tool_calls],
                "in_tokens": self.in_tokens, "out_tokens": self.out_tokens, "model": self.model}

    @staticmethod
    def from_dict(d: dict) -> "LLMResponse":
        return LLMResponse(
            text=d.get("text", ""),
            tool_calls=[ToolCall(t["name"], t.get("args", {})) for t in d.get("tool_calls", [])],
            in_tokens=d.get("in_tokens", 0), out_tokens=d.get("out_tokens", 0),
            model=d.get("model", ""), cached=True,
        )


class Backend(Protocol):
    def complete(self, req: LLMRequest) -> LLMResponse: ...


# ---------------------------------------------------------------- text protocol
TOOL_RE = re.compile(r"<tool\s+name=\"([a-z_]+)\"\s*>(.*?)</tool>", re.DOTALL)


def parse_tool_calls(text: str) -> list[ToolCall]:
    """Fallback parser for backends without native tool use.

    Agents emit ``<tool name="read_artifact">{"id": "art_1"}</tool>``.
    """
    calls: list[ToolCall] = []
    for name, body in TOOL_RE.findall(text):
        body = body.strip()
        try:
            args = json.loads(body) if body else {}
        except json.JSONDecodeError:
            args = _loose_args(body)
        if isinstance(args, dict):
            calls.append(ToolCall(name, {str(k): v for k, v in args.items()}))
    return calls


def _loose_args(body: str) -> dict:
    """Tolerate near-JSON from small models rather than dropping the call."""
    out: dict[str, str] = {}
    for m in re.finditer(r'"?(\w+)"?\s*[:=]\s*"([^"]*)"', body):
        out[m.group(1)] = m.group(2)
    return out


def estimate_tokens(s: str) -> int:
    return max(1, len(s) // 4)


# ---------------------------------------------------------------- client
class LLMClient:
    """Wraps a backend with the replay cache, the spend cap and the trace."""

    def __init__(self, backend: Backend, cache: ReplayCache | None = None,
                 budget: Budget | None = None, trace: Any = None):
        self.backend = backend
        self.cache = cache
        self.budget = budget or Budget()
        self.trace = trace

    def complete(self, req: LLMRequest, *, agent: str = "", tick: int = -1) -> LLMResponse:
        key = req.key()
        t0 = time.perf_counter()
        cached = self.cache.get(key) if self.cache else None
        if cached is not None:
            resp = LLMResponse.from_dict(cached)
            resp.latency_ms = (time.perf_counter() - t0) * 1000
        else:
            resp = self.backend.complete(req)
            resp.latency_ms = (time.perf_counter() - t0) * 1000
            if self.cache:
                self.cache.put(key, resp.to_dict())
        self.budget.charge(resp.model or req.model, resp.in_tokens, resp.out_tokens, cached=resp.cached)
        if self.trace is not None:
            self.trace.record_llm(
                agent or req.meta.get("agent", ""), tick, model=resp.model or req.model,
                prompt_hash=key, in_tokens=resp.in_tokens, out_tokens=resp.out_tokens,
                latency_ms=resp.latency_ms, cached=resp.cached, text=resp.text,
            )
        return resp
