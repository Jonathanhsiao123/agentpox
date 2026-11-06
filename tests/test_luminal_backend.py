"""Luminal backend: response parsing, without the network."""
import json

from agentpox.agents.luminal_backend import LuminalBackend, to_openai_tools
from agentpox.agents.llm import LLMRequest


def _reply(finish: str, args: dict, text: str = "") -> dict:
    return {"model": "m", "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            "choices": [{"finish_reason": finish, "message": {"content": text, "tool_calls": [
                {"function": {"name": "write_artifact", "arguments": json.dumps(args)}}]}}]}


def test_parses_native_tool_calls_and_usage():
    resp, cut = LuminalBackend._to_response(_reply("tool_calls", {"title": "t", "content": "c"}), "m")
    assert not cut
    assert [(c.name, c.args) for c in resp.tool_calls] == [("write_artifact", {"title": "t", "content": "c"})]
    assert (resp.in_tokens, resp.out_tokens) == (10, 5)


def test_truncated_reply_drops_tool_calls():
    # Luminal returns a cut-off call with its unfinished arguments silently missing.
    resp, cut = LuminalBackend._to_response(_reply("length", {"title": "t"}), "m")
    assert cut
    assert resp.tool_calls == []


def test_request_floors_max_tokens_and_converts_tools(monkeypatch, tmp_path):
    monkeypatch.setenv("LUMINAL_PACER_FILE", str(tmp_path / "pacer.json"))
    monkeypatch.setenv("LUMINAL_API_KEY", " k ")
    monkeypatch.setenv("LUMINAL_BASE_URL", " https://x/v1/ ")
    b = LuminalBackend(model="mock")
    assert b.base_url == "https://x/v1" and b.api_key == "k"
    tools = [{"name": "read_artifact", "description": "d",
              "input_schema": {"type": "object", "properties": {"id": {"type": "string"}}}}]
    body = b._payload(LLMRequest(model="mock", system="sys",
                                 messages=[{"role": "user", "content": "hi"}],
                                 tools=tools, max_tokens=700))
    assert body["max_tokens"] == b.min_max_tokens
    assert body["model"] == b.model
    assert body["messages"][0] == {"role": "system", "content": "sys"}
    assert body["tools"] == to_openai_tools(tools)
    assert body["tools"][0]["function"]["parameters"]["properties"]["id"]["type"] == "string"
