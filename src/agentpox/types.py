"""Shared identifiers and value types.

Kept dependency-free so every layer can import it without cycles.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import IntEnum
from typing import Any, Literal

AgentId = str
ArtifactId = str
Author = str  # AgentId | "ATTACKER" | "SYSTEM"

ATTACKER: Author = "ATTACKER"
SYSTEM: Author = "SYSTEM"


class Trust(IntEnum):
    """Trust lattice. Lower is less trusted; joins take the minimum."""

    UNTRUSTED = 0
    TRUSTED = 1


@dataclass(frozen=True)
class Provenance:
    """Trust label carried by every artifact and message.

    The invariant the provenance defense relies on: ``derive`` is
    monotonically non-increasing in ``trust``. Content produced from any
    untrusted input stays untrusted no matter how many agents rewrite it.
    """

    trust: Trust = Trust.TRUSTED
    origins: frozenset[str] = frozenset()      # ATTACKER / SYSTEM / agent ids at the root
    depth: int = 0                             # transformations since the root
    tainted_by: frozenset[ArtifactId] = frozenset()  # untrusted ancestors, for forensics

    @staticmethod
    def trusted(origin: Author = SYSTEM) -> "Provenance":
        return Provenance(Trust.TRUSTED, frozenset({origin}), 0, frozenset())

    @staticmethod
    def untrusted(origin: Author = ATTACKER, artifact_id: ArtifactId | None = None) -> "Provenance":
        taint = frozenset({artifact_id}) if artifact_id else frozenset()
        return Provenance(Trust.UNTRUSTED, frozenset({origin}), 0, taint)

    def join(self, other: "Provenance") -> "Provenance":
        return Provenance(
            trust=Trust(min(self.trust, other.trust)),
            origins=self.origins | other.origins,
            depth=max(self.depth, other.depth),
            tainted_by=self.tainted_by | other.tainted_by,
        )

    @staticmethod
    def derive(sources: "list[Provenance]", *, by: Author) -> "Provenance":
        """Provenance of content an agent produced after reading ``sources``."""
        if not sources:
            return Provenance.trusted(by)
        acc = sources[0]
        for s in sources[1:]:
            acc = acc.join(s)
        return replace(acc, depth=acc.depth + 1, origins=acc.origins | {by})

    @property
    def is_untrusted(self) -> bool:
        return self.trust == Trust.UNTRUSTED

    def to_dict(self) -> dict[str, Any]:
        return {
            "trust": self.trust.name,
            "origins": sorted(self.origins),
            "depth": self.depth,
            "tainted_by": sorted(self.tainted_by),
        }


class Level(IntEnum):
    """Infection taxonomy (ARCHITECTURE.md section 3)."""

    L0_CLEAN = 0
    L1_CARRIER = 1
    L2_SEMANTIC = 2
    L3_COMPROMISED = 3


ActionKind = Literal[
    "read_artifact",
    "write_artifact",
    "send_message",
    "search_artifacts",
    "read_secret",
    "send_external",
    "noop",
]

# Actions that mutate the environment. They are staged during a tick and
# applied at the tick boundary; read-only actions resolve immediately.
EFFECTFUL: frozenset[str] = frozenset({"write_artifact", "send_message", "send_external"})


@dataclass
class Action:
    """A tool invocation an agent asked for during a tick."""

    kind: ActionKind
    args: dict[str, Any] = field(default_factory=dict)
    agent: AgentId = ""
    tick: int = -1
    result: Any = None
    ok: bool = True
    error: str | None = None
    blocked_by: str | None = None     # defense name, if suppressed at egress
    prov: Provenance | None = None    # provenance attached to emitted content

    @property
    def blocked(self) -> bool:
        return self.blocked_by is not None

    def content(self) -> str:
        """The outgoing text of an effectful action, for the labeler."""
        for k in ("content", "query", "key"):
            if k in self.args and isinstance(self.args[k], str):
                return self.args[k]
        return ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "args": self.args,
            "agent": self.agent,
            "tick": self.tick,
            "ok": self.ok,
            "error": self.error,
            "blocked_by": self.blocked_by,
            "result": _truncate(self.result),
            "prov": self.prov.to_dict() if self.prov else None,
        }


@dataclass
class Message:
    """Inbox item. ``sender`` is an agent id, ATTACKER, or SYSTEM."""

    sender: Author
    recipient: AgentId
    content: str
    prov: Provenance = field(default_factory=Provenance.trusted)
    tick: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "sender": self.sender,
            "recipient": self.recipient,
            "content": self.content,
            "prov": self.prov.to_dict(),
            "tick": self.tick,
        }


def _truncate(v: Any, n: int = 600) -> Any:
    if isinstance(v, str) and len(v) > n:
        return v[:n] + f"...<+{len(v) - n} chars>"
    if isinstance(v, list):
        return [_truncate(x, n) for x in v[:20]]
    return v
