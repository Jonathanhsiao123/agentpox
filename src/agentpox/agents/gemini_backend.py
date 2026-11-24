"""Live Google Gemini backend (cross-family generalization).

Gemini exposes an OpenAI-compatible chat-completions API at
``https://generativelanguage.googleapis.com/v1beta/openai``, authenticated with
a bearer token (``GEMINI_API_KEY``). Because the wire shape matches Luminal's,
this backend is a thin specialization of :class:`LuminalBackend`: it inherits
the retry/backoff, cross-process pacer, native-tool conversion and silent-
truncation handling, and only overrides credential/endpoint wiring and model
selection.

Env (put in .env; never paste a key into a chat):
    GEMINI_API_KEY   required
    GEMINI_MODEL     optional, default ``gemini-2.5-flash``
    GEMINI_BASE_URL  optional, default the Google OpenAI-compat endpoint
    GEMINI_RPM / GEMINI_MAX_RPM / GEMINI_PACER  pacing, as for Luminal
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .luminal_backend import LuminalBackend, _env
from .pacer import SharedPacer

DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"
DEFAULT_GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai"


def _is_foreign(model: str) -> bool:
    """A model id that belongs to another backend (leaking in from a default
    RunConfig) rather than a Gemini model."""
    return model in ("", "mock") or model.startswith(("claude", "deepseek"))


@dataclass
class GeminiBackend(LuminalBackend):
    model: str = DEFAULT_GEMINI_MODEL

    def __post_init__(self) -> None:
        self.api_key = (self.api_key or _env("GEMINI_API_KEY") or _env("GOOGLE_API_KEY")).strip()
        self.base_url = (self.base_url or _env("GEMINI_BASE_URL") or DEFAULT_GEMINI_BASE_URL).strip().rstrip("/")
        env_model = _env("GEMINI_MODEL")
        if _is_foreign(self.model):
            self.model = env_model or DEFAULT_GEMINI_MODEL
        if not self.api_key:
            raise RuntimeError("GEMINI_API_KEY is not set (put it in .env)")
        # Gemini has its OWN pacer file so it never shares Luminal's token bucket.
        if self.pacer is None and _env("GEMINI_PACER") not in ("0", "false", "off"):
            self.pacer = SharedPacer(
                Path(_env("GEMINI_PACER_FILE") or ".cache/gemini_pacer.json"),
                rpm=float(_env("GEMINI_RPM") or 60),
                max_rpm=float(_env("GEMINI_MAX_RPM") or 300),
            )

    def _payload(self, req: Any) -> dict[str, Any]:
        body = super()._payload(req)
        # Never forward a foreign (claude/deepseek) model id to Gemini.
        if _is_foreign(body.get("model", "")):
            body["model"] = self.model
        # Gemini 2.5 and 3.x models "think" by default, burning the output
        # budget on hidden reasoning and tripping the length cut-off before any
        # tool call. The DeepSeek-Flash parallel is a non-reasoning model, and
        # both families accept reasoning_effort="none" over the OpenAI layer
        # (verified live 2026-11-16), so disable it.
        if body["model"].startswith(("gemini-2.5", "gemini-3")):
            body["reasoning_effort"] = "none"
        return body
