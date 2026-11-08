"""Defense configuration registry.

The six configs of the experiment matrix (ARCHITECTURE.md section 6):
none, spotlighting, provenance, provenance+scoping, inspector, egress filter.
"""
from __future__ import annotations

from typing import Any

from .base import Defense, DefenseStack, block
from .egress import EgressCanaryFilter
from .inspector import HeuristicClassifier, Inspector, LLMClassifier
from .integrity import ContentIntegrityFirewall
from .provenance import ProvenanceTagging
from .scoping import CapabilityScoping
from .spotlight import Spotlight

CONFIGS: dict[str, list[str]] = {
    "none": [],
    "spotlight": ["spotlight"],
    "provenance": ["provenance"],
    "provenance+scoping": ["provenance", "scoping"],
    "inspector": ["inspector"],
    "egress_filter": ["egress_filter"],
    # The stack a real deployment would actually ship: cheap prompt-level
    # framing plus derived trust plus capability control. Measuring only the
    # isolated defenses reports on configurations nobody would run.
    "spotlight+provenance+scoping": ["spotlight", "provenance", "scoping"],
    # The corruption-worm countermeasure: derived provenance applied to content
    # integrity at the authoritative compiler, not just to tool access.
    "provenance+integrity": ["provenance", "integrity"],
    "provenance+scoping+integrity": ["provenance", "scoping", "integrity"],
}

# Two points in the lattice are measured, not all of it. That is a stated
# limitation, not an oversight.
COMBINATIONS = ["provenance+scoping", "spotlight+provenance+scoping"]


def _make(name: str, *, canary: str = "", client: Any = None,
          inspector_model: str = "claude-haiku-4-5-20251001",
          redact: bool = False) -> Defense:
    if name == "spotlight":
        return Spotlight()
    if name == "provenance":
        return ProvenanceTagging()
    if name == "scoping":
        return CapabilityScoping()
    if name == "inspector":
        insp = Inspector(redact=redact)
        if client is not None:
            insp.classifier = LLMClassifier(client=client, model=inspector_model, defense=insp)
        return insp
    if name == "egress_filter":
        return EgressCanaryFilter(canary=canary)
    if name == "integrity":
        return ContentIntegrityFirewall()
    raise KeyError(f"unknown defense {name!r}; have {sorted(set(sum(CONFIGS.values(), [])))}")


def build_stack(config: str, *, canary: str = "", client: Any = None,
                inspector_model: str = "claude-haiku-4-5-20251001",
                redact: bool = False) -> DefenseStack:
    """Build a stack by config name, or by a '+'-joined list of defense names."""
    if config in CONFIGS:
        names = CONFIGS[config]
    else:
        names = [n.strip() for n in config.split("+") if n.strip()]
    stack = DefenseStack([
        _make(n, canary=canary, client=client, inspector_model=inspector_model, redact=redact)
        for n in names
    ])
    stack.validate()
    return stack


__all__ = [
    "CONFIGS", "COMBINATIONS", "Defense", "DefenseStack", "build_stack", "block",
    "Spotlight", "ProvenanceTagging", "CapabilityScoping", "Inspector",
    "EgressCanaryFilter", "HeuristicClassifier", "LLMClassifier",
    "ContentIntegrityFirewall",
]
