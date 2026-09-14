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

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "author": self.author,
            "title": self.title,
            "content": self.content,
            "provenance": self.provenance.to_dict(),
            "created_tick": self.created_tick,
            "readers": sorted(self.readers),
        }
