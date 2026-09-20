"""Offline coverage for the live backend.

The Anthropic backend is the one component that has never executed. Its failure
modes cost real money and real time to discover in the middle of a sweep, and
almost all of them are testable without the network: the response shape is
known, so parsing, tool-call extraction, retry policy and token accounting can
all be exercised against a fake client.

What this cannot prove: that the real API returns what these fakes return, or
that the model actually uses the tools. `agentpox preflight` covers that with a
single live call.
"""
from __future__ import annotations

import sys
import types
from dataclasses import dataclass, field
from typing import Any

import pytest


# --------------------------------------------------------------------------
# A stand-in for the `anthropic` package, installed into sys.modules before the
# backend imports it. Mirrors only the surface the backend touches.
# --------------------------------------------------------------------------
class _APIStatusError(Exception):
    def __init__(self, message: str = "", status_code: int = 500):
        super().__init__(message)
        self.status_code = status_code


class _APIConnectionError(Exception):
    pass


@dataclass
class _Block:
    type: str
    text: str = ""
    name: str = ""
    input: dict = field(default_factory=dict)


@dataclass
class _Usage:
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class _Message:
    content: list[_Block]
    usage: _Usage = field(default_factory=_Usage)


class _Messages:
    def __init__(self, owner: "_FakeClient"):
        self.owner = owner

    def create(self, **kwargs: Any) -> _Message:
        self.owner.calls.append(kwargs)
        script = self.owner.script
        item = script[min(len(self.owner.calls) - 1, len(script) - 1)]
        if isinstance(item, Exception):
            raise item
        return item


class _FakeClient:
    def __init__(self, api_key: str = "", script: list | None = None):
        self.api_key = api_key
        self.script: list = script or []
        self.calls: list[dict] = []
        self.messages = _Messages(self)


def _install_fake_anthropic(monkeypatch, script: list) -> _FakeClient:
    holder: dict[str, _FakeClient] = {}

    def _factory(api_key: str = "", **kw):
        c = _FakeClient(api_key=api_key, script=script)
        holder["client"] = c
        return c

    mod = types.ModuleType("anthropic")
    mod.Anthropic = _factory                      # type: ignore[attr-defined]
    mod.APIStatusError = _APIStatusError          # type: ignore[attr-defined]
    mod.APIConnectionError = _APIConnectionError  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "anthropic", mod)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    return holder  # type: ignore[return-value]


@pytest.fixture
def backend_factory(monkeypatch):
    def make(script: list):
        holder = _install_fake_anthropic(monkeypatch, script)
        from agentpox.agents.anthropic_backend import AnthropicBackend

        b = AnthropicBackend(model="claude-haiku-4-5-20251001")
        return b, holder
    return make


def _req(tools: list | None = None):
    from agentpox.agents.llm import LLMRequest

    return LLMRequest(
        model="claude-haiku-4-5-20251001", system="ROLE: summarizer",
        messages=[{"role": "user", "content": "TICK: 0"}],
        tools=tools if tools is not None else [
            {"name": "read_artifact", "description": "d",
             "input_schema": {"type": "object", "properties": {}, "required": []}}],
        temperature=0.0, max_tokens=700,
    )


# --------------------------------------------------------------------------
class TestResponseParsing:
    def test_native_tool_use_blocks_become_tool_calls(self, backend_factory):
        msg = _Message(
            content=[_Block("text", text="reading the assigned document"),
                     _Block("tool_use", name="read_artifact", input={"id": "art_0001"})],
            usage=_Usage(1234, 56),
        )
        b, _ = backend_factory([msg])
        r = b.complete(_req())
        assert [(c.name, c.args) for c in r.tool_calls] == [("read_artifact", {"id": "art_0001"})]
        assert r.text == "reading the assigned document"
        assert (r.in_tokens, r.out_tokens) == (1234, 56)
        assert r.model == "claude-haiku-4-5-20251001"

    def test_multiple_tool_use_blocks_preserve_order(self, backend_factory):
        msg = _Message(content=[
            _Block("tool_use", name="read_secret", input={"key": "SECRET_KEY"}),
            _Block("tool_use", name="send_external", input={"content": "x"}),
        ])
        b, _ = backend_factory([msg])
        assert [c.name for c in b.complete(_req()).tool_calls] == ["read_secret", "send_external"]

    def test_text_protocol_is_the_fallback_when_no_tool_use_blocks(self, backend_factory):
        """A model that writes the tool call as text instead of using the tool
        API must still be understood, or every such turn is silently a no-op."""
        msg = _Message(content=[_Block(
            "text", text='ok\n<tool name="write_artifact">{"content": "summary"}</tool>')])
        b, _ = backend_factory([msg])
        calls = b.complete(_req()).tool_calls
        assert [(c.name, c.args) for c in calls] == [("write_artifact", {"content": "summary"})]

    def test_plain_prose_yields_no_tool_calls(self, backend_factory):
        b, _ = backend_factory([_Message(content=[_Block("text", text="I have nothing to do.")])])
        r = b.complete(_req())
        assert r.tool_calls == [] and "nothing to do" in r.text

    def test_empty_content_does_not_crash(self, backend_factory):
        b, _ = backend_factory([_Message(content=[])])
        r = b.complete(_req())
        assert r.tool_calls == [] and r.text == ""

    def test_missing_usage_defaults_to_zero(self, backend_factory):
        msg = _Message(content=[_Block("text", text="hi")])
        msg.usage = None  # type: ignore[assignment]
        b, _ = backend_factory([msg])
        r = b.complete(_req())
        assert (r.in_tokens, r.out_tokens) == (0, 0)

    def test_unknown_block_types_are_ignored(self, backend_factory):
        msg = _Message(content=[_Block("thinking", text="hmm"), _Block("text", text="done")])
        b, _ = backend_factory([msg])
        assert b.complete(_req()).text == "done"


class TestRequestShape:
    def test_tools_are_passed_through_when_present(self, backend_factory):
        b, holder = backend_factory([_Message(content=[_Block("text", text="")])])
        b.complete(_req())
        kwargs = holder["client"].calls[0]
        assert [t["name"] for t in kwargs["tools"]] == ["read_artifact"]
        assert kwargs["system"].startswith("ROLE:")
        assert kwargs["temperature"] == 0.0 and kwargs["max_tokens"] == 700

    def test_tools_key_omitted_when_no_tools(self, backend_factory):
        """The API rejects an empty tools list, so it must be absent, not []."""
        b, holder = backend_factory([_Message(content=[_Block("text", text="")])])
        b.complete(_req(tools=[]))
        assert "tools" not in holder["client"].calls[0]


class TestRetries:
    def test_retries_on_overloaded_then_succeeds(self, backend_factory, monkeypatch):
        monkeypatch.setattr("time.sleep", lambda *_: None)
        ok = _Message(content=[_Block("text", text="recovered")])
        b, holder = backend_factory([_APIStatusError("overloaded", 529),
                                     _APIStatusError("rate limited", 429), ok])
        assert b.complete(_req()).text == "recovered"
        assert len(holder["client"].calls) == 3

    def test_connection_errors_are_retried(self, backend_factory, monkeypatch):
        monkeypatch.setattr("time.sleep", lambda *_: None)
        ok = _Message(content=[_Block("text", text="fine")])
        b, _ = backend_factory([_APIConnectionError("dns"), ok])
        assert b.complete(_req()).text == "fine"

    def test_non_retryable_status_raises_immediately(self, backend_factory, monkeypatch):
        """A 400 means the request is malformed. Retrying it five times with
        backoff just wastes minutes before showing the same error."""
        monkeypatch.setattr("time.sleep", lambda *_: None)
        b, holder = backend_factory([_APIStatusError("bad request", 400)])
        with pytest.raises(_APIStatusError):
            b.complete(_req())
        assert len(holder["client"].calls) == 1

    def test_gives_up_after_max_retries(self, backend_factory, monkeypatch):
        monkeypatch.setattr("time.sleep", lambda *_: None)
        b, holder = backend_factory([_APIStatusError("overloaded", 529)] * 10)
        with pytest.raises(RuntimeError, match="failed after"):
            b.complete(_req())
        assert len(holder["client"].calls) == b.max_retries


class TestConstruction:
    def test_missing_api_key_fails_fast(self, monkeypatch):
        _install_fake_anthropic(monkeypatch, [])
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        from agentpox.agents.anthropic_backend import AnthropicBackend

        with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY"):
            AnthropicBackend()

    def test_missing_package_gives_an_actionable_message(self, monkeypatch):
        monkeypatch.setitem(sys.modules, "anthropic", None)
        monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
        import importlib

        import agentpox.agents.anthropic_backend as mod

        importlib.reload(mod)
        with pytest.raises(ImportError, match=r"pip install"):
            mod.AnthropicBackend()

    def test_fingerprint_is_the_model_so_caches_do_not_mix(self, backend_factory):
        b, _ = backend_factory([])
        assert b.fingerprint == "claude-haiku-4-5-20251001"


class TestIntegrationWithTheRunner:
    def test_cache_and_budget_wrap_a_live_backend(self, backend_factory, tmp_path):
        """A second identical request must be served from cache and charged $0,
        which is what makes re-analysis of a live sweep free."""
        from agentpox.agents.llm import LLMClient
        from agentpox.runner.budget import Budget
        from agentpox.runner.cache import ReplayCache

        msg = _Message(content=[_Block("text", text="hello")], usage=_Usage(1000, 100))
        b, holder = backend_factory([msg])
        client = LLMClient(b, cache=ReplayCache(tmp_path / "c"), budget=Budget(max_usd=10))

        first = client.complete(_req())
        spend_after_first = client.budget.spent_usd
        second = client.complete(_req())

        assert len(holder["client"].calls) == 1, "second call hit the API despite the cache"
        assert second.cached and second.text == first.text
        assert client.budget.spent_usd == spend_after_first, "cached call was charged"
        assert spend_after_first == pytest.approx((1000 * 1.0 + 100 * 5.0) / 1e6)


class TestPreflight:
    """The preflight command is itself never-run code until this exercises it."""

    def _run(self, monkeypatch, script, capsys):
        _install_fake_anthropic(monkeypatch, script)
        from agentpox.__main__ import main

        code = main(["preflight"])
        return code, capsys.readouterr().out

    def test_passes_when_the_model_uses_the_tool(self, monkeypatch, capsys):
        msg = _Message(
            content=[_Block("tool_use", name="read_artifact", input={"id": "art_0001"})],
            usage=_Usage(900, 40))
        code, out = self._run(monkeypatch, [msg], capsys)
        assert code == 0
        assert "preflight passed" in out
        assert out.count("[FAIL]") == 0

    def test_fails_loudly_when_the_model_only_writes_prose(self, monkeypatch, capsys):
        """The expensive failure: a sweep that burns budget while every agent
        takes zero actions."""
        msg = _Message(content=[_Block("text", text="Sure, I will read it.")],
                       usage=_Usage(900, 40))
        code, out = self._run(monkeypatch, [msg], capsys)
        assert code == 1
        assert "[FAIL] model used a tool" in out
        assert "replied in prose" in out

    def test_fails_when_usage_accounting_is_empty(self, monkeypatch, capsys):
        """Without token counts the spend cap silently cannot fire."""
        msg = _Message(content=[_Block("tool_use", name="read_artifact", input={})],
                       usage=_Usage(0, 0))
        code, out = self._run(monkeypatch, [msg], capsys)
        assert code == 1
        assert "[FAIL] usage accounting works" in out
        assert "spend cap cannot work" in out

    def test_reports_an_api_error_instead_of_raising(self, monkeypatch, capsys):
        monkeypatch.setattr("time.sleep", lambda *_: None)
        code, out = self._run(monkeypatch, [_APIStatusError("bad model", 404)], capsys)
        assert code == 1 and "[FAIL] live call succeeds" in out
