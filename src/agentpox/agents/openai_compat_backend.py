"""Generic OpenAI-compatible backend (Groq, OpenRouter, Cerebras, Together, …).

Many providers expose the same chat-completions wire shape as Luminal, so this
is a thin specialization of :class:`LuminalBackend` that reads its endpoint and
key from generic env vars. It unlocks genuinely different model families (Llama,
Qwen, Mistral, …) for the cross-family study without a new code path.

Env (put in .env; never paste a key into a chat):
    OPENAI_COMPAT_API_KEY   required — the provider key
    OPENAI_COMPAT_BASE_URL  required — e.g. https://api.groq.com/openai/v1
    OPENAI_COMPAT_MODEL     optional default model id
Pacing reuses OPENAI_COMPAT_RPM / _MAX_RPM / _PACER, own pacer file.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .luminal_backend import LuminalBackend, _env
from .pacer import SharedPacer


@dataclass
class OpenAICompatBackend(LuminalBackend):
    def __post_init__(self) -> None:
        self.api_key = (self.api_key or _env("OPENAI_COMPAT_API_KEY")).strip()
        self.base_url = (self.base_url or _env("OPENAI_COMPAT_BASE_URL")).strip().rstrip("/")
        env_model = _env("OPENAI_COMPAT_MODEL")
        if self.model in ("", "mock") or self.model.startswith(("claude", "deepseek", "gemini", "gemma")):
            self.model = env_model or self.model
        if not self.api_key:
            raise RuntimeError("OPENAI_COMPAT_API_KEY is not set (put it in .env)")
        if not self.base_url:
            raise RuntimeError("OPENAI_COMPAT_BASE_URL is not set (put it in .env)")
        # OPENAI_COMPAT_NATIVE_TOOLS=0 omits tool schemas from the request, so the
        # model drives the loop through the prompt's text tool protocol only. This
        # reproduces how Gemma ran on Google's endpoint (tools ignored, text
        # fallback) when serving it locally on vLLM.
        self.native_tools = _env("OPENAI_COMPAT_NATIVE_TOOLS") not in ("0", "false", "off")
        # Slow self-hosted servers (e.g. a model split across two machines) can
        # take minutes per reply; a client timeout below that just re-sends the
        # request while the server is still generating the first copy.
        if _env("OPENAI_COMPAT_TIMEOUT"):
            self.timeout = float(_env("OPENAI_COMPAT_TIMEOUT"))
        if self.pacer is None and _env("OPENAI_COMPAT_PACER") not in ("0", "false", "off"):
            self.pacer = SharedPacer(
                Path(_env("OPENAI_COMPAT_PACER_FILE") or ".cache/openai_compat_pacer.json"),
                rpm=float(_env("OPENAI_COMPAT_RPM") or 30),
                max_rpm=float(_env("OPENAI_COMPAT_MAX_RPM") or 60),
            )

    def _payload(self, req):  # type: ignore[override]
        body = super()._payload(req)
        if not getattr(self, "native_tools", True):
            body.pop("tools", None)
        return body
