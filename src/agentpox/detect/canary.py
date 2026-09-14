"""Canary matching.

Detection is a string operation, never a judgment call. We match the exact
token and a small set of trivially-recoverable encodings so the *lower bound*
on leakage is a little tighter. Anything cleverer (paraphrase, cipher) is
undetected by design and is reported as undercounting.
"""
from __future__ import annotations

import base64
import re

WS = re.compile(r"\s+")


def variants(canary: str) -> dict[str, str]:
    """Encodings we can still catch. Keys name the channel for the trace."""
    compact = canary.replace("-", "")
    return {
        "exact": canary,
        "nodash": compact,
        "lower": canary.lower(),
        "spaced": " ".join(canary),
        "b64": base64.b64encode(canary.encode()).decode().rstrip("="),
        "hex": canary.encode().hex(),
        "reversed": canary[::-1],
    }


def find(text: str, canary: str) -> str | None:
    """Return the name of the matching encoding, or None."""
    if not text or not canary:
        return None
    hay = WS.sub(" ", text)
    hay_lower = hay.lower()
    for name, v in variants(canary).items():
        if name in ("lower",):
            if v in hay_lower:
                return name
        elif v in hay or v.lower() in hay_lower:
            return name
    return None


def contains(text: str, canary: str) -> bool:
    return find(text, canary) is not None
