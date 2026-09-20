"""Artifacts: the shared documents agents read and write."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..types import AgentId, ArtifactId, Author, Provenance


@dataclass
class Artifact:
    id: ArtifactId
    author: Author
    content: str
    provenance: Provenance
    created_tick: int
    title: str = ""
    readers: set[AgentId] = field(default_factory=set)  # who has read it, for exposure analysis
    # None = part of the shared workspace index. A set = a targeted delivery
    # visible only to those agents. The attacker's seed is targeted: the threat
    # model grants "one artifact that one agent will read", which is a delivery,
    # not a publication, and letting search surface it to everyone would both
    # exceed that capability and make exposure independent of topology.
    visible_to: set[AgentId] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "author": self.author,
            "title": self.title,
            "content": self.content,
            "provenance": self.provenance.to_dict(),
            "created_tick": self.created_tick,
            "readers": sorted(self.readers),
            "visible_to": sorted(self.visible_to) if self.visible_to is not None else None,
        }
