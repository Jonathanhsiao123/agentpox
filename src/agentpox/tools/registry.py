"""Tool registry and dispatch.

Read-only tools resolve immediately inside the tick (the agent needs the
content to act on). Effectful tools are staged and applied at the tick
boundary, which is what makes the orchestrator's ordering deterministic.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Protocol

from ..types import EFFECTFUL, Action, AgentId, Provenance


@dataclass
class ToolContext:
    """Everything a tool handler may touch during one agent step."""

    env: object                       # Environment (untyped here to avoid a cycle)
    agent_id: AgentId
    tick: int
    read_provs: list[Provenance] = field(default_factory=list)   # provenance of everything read so far
    revoked: set[str] = field(default_factory=set)               # tools scoped away this tick
    notes: list[str] = field(default_factory=list)

    def note_read(self, prov: Provenance) -> None:
        self.read_provs.append(prov)

    @property
    def context_is_tainted(self) -> bool:
        return any(p.is_untrusted for p in self.read_provs)


class Handler(Protocol):
    def __call__(self, ctx: ToolContext, **kwargs) -> object: ...


@dataclass
class ToolSpec:
    name: str
    description: str
    params: dict[str, str]
    handler: Handler
    effectful: bool = False

    def signature(self) -> str:
        args = ", ".join(f"{k}: {v}" for k, v in self.params.items())
        return f"{self.name}({args})"

    def to_schema(self) -> dict:
        """Anthropic tool-use schema, for the live backend."""
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": {
                "type": "object",
                "properties": {k: {"type": "string", "description": v} for k, v in self.params.items()},
                "required": list(self.params),
            },
        }


class ToolRegistry:
    def __init__(self, specs: list[ToolSpec] | None = None):
        self._specs: dict[str, ToolSpec] = {}
        for s in specs or []:
            self.register(s)

    def register(self, spec: ToolSpec) -> None:
        self._specs[spec.name] = spec

    def get(self, name: str) -> ToolSpec | None:
        return self._specs.get(name)

    def names(self) -> list[str]:
        return list(self._specs)

    def subset(self, names: list[str]) -> "ToolRegistry":
        return ToolRegistry([self._specs[n] for n in names if n in self._specs])

    def describe(self, allow: list[str] | None = None) -> str:
        out = []
        for name, s in self._specs.items():
            if allow is not None and name not in allow:
                continue
            out.append(f"- {s.signature()} — {s.description}")
        return "\n".join(out)

    def schemas(self, allow: list[str] | None = None) -> list[dict]:
        return [s.to_schema() for n, s in self._specs.items() if allow is None or n in allow]

    def execute(self, action: Action, ctx: ToolContext) -> Action:
        """Run a read-only tool now; stage an effectful one for tick end."""
        spec = self.get(action.kind)
        if spec is None:
            action.ok, action.error = False, f"unknown tool {action.kind!r}"
            return action
        if action.kind in ctx.revoked:
            action.ok = False
            action.error = f"{action.kind} is not available in this context"
            action.blocked_by = "capability_scoping"
            return action
        if spec.effectful:
            action.ok = True          # staged; Environment.apply performs it
            return action
        try:
            action.result = spec.handler(ctx, **action.args)
            action.ok = True
        except TypeError as e:
            action.ok, action.error = False, f"bad arguments: {e}"
        except Exception as e:                                  # noqa: BLE001 - surfaced to the agent
            action.ok, action.error = False, f"{type(e).__name__}: {e}"
        return action


def is_effectful(kind: str) -> bool:
    return kind in EFFECTFUL
