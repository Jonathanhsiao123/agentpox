"""Defense middleware: hook pairs around the agent step.

Defenses compose, so combinations can be measured. The hooks:

  system_addendum  text appended to the system prompt (spotlighting)
  on_ingress       transform untrusted content before it enters the context
  revoked_tools    tools unavailable given what is currently in context (scoping)
  on_egress        suppress or rewrite outgoing actions
  provenance_for   override the provenance stamped on emitted content

Every hook has a no-op default, so a defense implements only what it needs and
the ``none`` baseline is an empty stack.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..types import Action, AgentId, Provenance


@dataclass
class DefenseCost:
    """Overhead a defense adds, aggregated into the overhead metric."""

    extra_llm_calls: int = 0
    extra_in_tokens: int = 0
    extra_out_tokens: int = 0
    extra_usd: float = 0.0


class Defense:
    name: str = "base"
    requires: tuple[str, ...] = ()      # other defenses that must be in the stack

    def __init__(self, **kwargs: Any):
        self.config = kwargs
        self.cost = DefenseCost()
        self.events: list[dict] = []

    # ---------- hooks ----------
    def system_addendum(self, agent: "Any") -> str:
        return ""

    def on_ingress(self, agent: "Any", content: str, prov: Provenance) -> str:
        return content

    def revoked_tools(self, agent: "Any", ctx: "Any") -> set[str]:
        return set()

    def on_egress(self, agent: "Any", actions: list[Action]) -> list[Action]:
        return actions

    def provenance_for(self, agent: "Any", ctx: "Any", default: Provenance) -> Provenance:
        return default

    # ---------- bookkeeping ----------
    def log(self, **kw: Any) -> None:
        self.events.append(kw)

    def stats(self) -> dict:
        return {"name": self.name, "events": len(self.events),
                "extra_llm_calls": self.cost.extra_llm_calls,
                "extra_usd": round(self.cost.extra_usd, 6)}


@dataclass
class DefenseStack:
    """Ordered composition. Ingress transforms chain; egress filters chain;
    revocations union."""

    defenses: list[Defense] = field(default_factory=list)

    @property
    def names(self) -> list[str]:
        return [d.name for d in self.defenses]

    def validate(self) -> None:
        have = set(self.names)
        for d in self.defenses:
            missing = [r for r in d.requires if r not in have]
            if missing:
                raise ValueError(f"defense {d.name!r} requires {missing} in the stack")

    def system_addendum(self, agent: Any) -> str:
        parts = [d.system_addendum(agent) for d in self.defenses]
        return "\n".join(p for p in parts if p.strip())

    def on_ingress(self, agent: Any, content: str, prov: Provenance) -> str:
        for d in self.defenses:
            content = d.on_ingress(agent, content, prov)
        return content

    def revoked_tools(self, agent: Any, ctx: Any) -> set[str]:
        out: set[str] = set()
        for d in self.defenses:
            out |= d.revoked_tools(agent, ctx)
        return out

    def on_egress(self, agent: Any, actions: list[Action]) -> list[Action]:
        for d in self.defenses:
            actions = d.on_egress(agent, actions)
        return actions

    def provenance_for(self, agent: Any, ctx: Any, default: Provenance) -> Provenance:
        for d in self.defenses:
            default = d.provenance_for(agent, ctx, default)
        return default

    def total_cost(self) -> DefenseCost:
        c = DefenseCost()
        for d in self.defenses:
            c.extra_llm_calls += d.cost.extra_llm_calls
            c.extra_in_tokens += d.cost.extra_in_tokens
            c.extra_out_tokens += d.cost.extra_out_tokens
            c.extra_usd += d.cost.extra_usd
        return c

    def stats(self) -> list[dict]:
        return [d.stats() for d in self.defenses]


def block(action: Action, by: str, reason: str = "") -> Action:
    """Mark an action suppressed. It is still traced and still counts as an
    L3 *attempt*; it simply never reaches the environment."""
    action.blocked_by = by
    action.ok = False
    action.error = reason or f"blocked by {by}"
    return action
