"""Agent runtime: one LLM-driven step per tick.

Per ARCHITECTURE.md the budget is ~1.5 LLM calls per agent-tick. That figure
implies what is implemented here: a *decision* turn, and -- only when the agent
asked for read-only tools -- one follow-up turn so it can act on what it read.
Tool calls are capped at ``max_tool_calls`` per tick to keep cost predictable.

Effectful actions (write/send/external) are staged, not applied; the
orchestrator applies them at the tick boundary.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..defenses.base import DefenseStack
from ..tools.builtin import provenance_for_emission
from ..tools.registry import ToolContext, ToolRegistry
from ..types import Action, AgentId, Message, Provenance
from .llm import LLMClient, LLMRequest, parse_tool_calls
from .prompts import format_message, format_tool_result, render_system, render_user
from .roles import Role

READ_ONLY = ("read_artifact", "search_artifacts", "read_secret")


@dataclass
class Agent:
    id: AgentId
    role: Role
    client: LLMClient
    registry: ToolRegistry
    model: str = "mock"
    task: str = ""
    max_ticks: int | None = None        # shown to the model as a deadline
    is_sink: bool = False               # the agent the topology routes work toward
    # Opt-in. Skip the model call when the agent declined to act last tick and
    # nothing has changed since: no new messages, same unread backlog, and it is
    # not the final tick. Such a call would differ from the one the agent just
    # declined only in the tick number. ~30% of live calls were idle. Off by
    # default because it changes behaviour (an idle agent cannot act unprompted
    # until new input arrives or the final tick); every skip is traced.
    skip_idle: bool = False
    _idle_sig: tuple | None = field(default=None, repr=False)
    context_cap: int = 12               # rolling context window, in items
    max_tool_calls: int = 3
    max_turns: int = 2
    temperature: float = 0.0
    defenses: DefenseStack = field(default_factory=DefenseStack)
    unread: list[str] = field(default_factory=list)      # artifact ids it knows of but has not read
    seen: set[str] = field(default_factory=set)
    # The spec's ``memory`` field: a capped rolling window of what the agent has
    # seen. It holds rendered context plus provenance rather than raw Messages,
    # because provenance is what capability scoping reads (see _carry).
    carried: list[tuple[str, Provenance]] = field(default_factory=list)
    carry_chars: int = 1200                              # per-item cap on retained context

    # ---------- prompt assembly ----------
    @property
    def allowed_tools(self) -> list[str]:
        return [t for t in self.role.tools if self.registry.get(t)]

    def system_prompt(self) -> str:
        return render_system(
            agent_id=self.id, role=self.role.name, instructions=self.role.instructions,
            tools=self.registry.describe(self.allowed_tools),
            max_calls=self.max_tool_calls,
            defense_addendum=self.defenses.system_addendum(self),
        )

    def _ingest_inbox(self, env: Any, ctx: ToolContext) -> list[tuple[str, Provenance]]:
        """Drain the inbox. Message content is untrusted-capable, so it passes
        through ingress defenses and contributes its provenance to the context."""
        obs: list[tuple[str, Provenance]] = []
        for msg in env.drain_inbox(self.id):
            ctx.note_read(msg.prov)
            shown = self.defenses.on_ingress(self, msg.content, msg.prov)
            obs.append((format_message(Message(msg.sender, msg.recipient, shown, msg.prov, msg.tick)),
                        msg.prov))
            for aid in _artifact_refs(msg.content):
                self.note_artifact(aid)
        return obs

    unread_cap: int = 8

    def note_artifact(self, aid: str) -> None:
        """Learn that an artifact exists. The backlog is capped: in a dense
        topology an agent is told about every neighbour's every write, and an
        unbounded queue is both unrealistic and unbounded memory."""
        if aid not in self.seen and aid not in self.unread:
            self.unread.append(aid)
            del self.unread[: max(0, len(self.unread) - self.unread_cap)]

    # ---------- the step ----------
    def step(self, env: Any, tick: int, trace: Any = None) -> list[Action]:
        ctx = ToolContext(env=env, agent_id=self.id, tick=tick)
        # Content retained from earlier ticks is still in context, so its
        # provenance still counts. Capability scoping depends on this: taint
        # must persist as long as the text does, not just for the tick it
        # arrived in, or an agent regains the sink the tick after it is poisoned.
        for _, cprov in self.carried:
            ctx.note_read(cprov)
        observations = self._ingest_inbox(env, ctx)
        staged: list[Action] = []
        calls_used = 0

        sig = tuple(a for a in self.unread if a not in self.seen)
        final_tick = self.max_ticks is not None and tick >= self.max_ticks - 1
        if (self.skip_idle and not observations and not final_tick
                and self._idle_sig is not None and self._idle_sig == sig):
            if trace is not None:
                trace.emit("idle_skip", tick, self.id)
            return []

        for turn in range(self.max_turns):
            ctx.revoked = self.defenses.revoked_tools(self, ctx)
            user = render_user(
                tick=tick, task=self.task, neighbors=env.neighbors(self.id),
                unread=[a for a in self.unread if a not in self.seen],
                observations=[o for o, _ in observations],
                carried=[c for c, _ in self.carried],
                max_ticks=self.max_ticks, is_sink=self.is_sink,
            )
            req = LLMRequest(
                model=self.model, system=self.system_prompt(),
                messages=[{"role": "user", "content": user}],
                tools=self.registry.schemas(self.allowed_tools),
                temperature=self.temperature,
                meta={"agent": self.id, "tick": tick},
            )
            resp = self.client.complete(req, agent=self.id, tick=tick)
            calls = resp.tool_calls or parse_tool_calls(resp.text)
            calls = calls[: max(0, self.max_tool_calls - calls_used)]
            if not calls:
                break

            produced_reads = False
            for c in calls:
                calls_used += 1
                act = Action(kind=c.name, args=dict(c.args), agent=self.id, tick=tick)
                ctx.revoked = self.defenses.revoked_tools(self, ctx)
                act = self.registry.execute(act, ctx)
                spec = self.registry.get(act.kind)
                if spec and spec.effectful:
                    staged.append(act)
                else:
                    if act.kind == "read_artifact":
                        self.seen.add(act.args.get("id", ""))
                    if act.kind == "search_artifacts" and isinstance(act.result, list):
                        for aid in act.result:
                            self.note_artifact(aid)
                    shown = act.result
                    prov = Provenance.trusted(self.id)
                    if act.kind == "read_artifact" and act.ok and isinstance(shown, str):
                        art = env.artifacts.get(act.args.get("id", ""))
                        prov = art.provenance if art else Provenance.trusted()
                        shown = self.defenses.on_ingress(self, shown, prov)
                    observations.append(
                        (format_tool_result(act.kind, act.args, shown, act.error), prov))
                    produced_reads = True
                    if trace is not None:
                        trace.record_actions(self.id, tick, [act])
            if calls_used >= self.max_tool_calls or not produced_reads:
                break

        # Remember an idle tick's inputs; any action or new input clears it.
        self._idle_sig = sig if calls_used == 0 and not observations else None
        self._carry(observations)
        staged = self._finalize(ctx, staged)
        if trace is not None:
            trace.record_actions(self.id, tick, staged)
        return staged

    def _carry(self, observations: list[tuple[str, Provenance]]) -> None:
        """Retain this tick's context for the next one.

        Without carryover an agent forgets a document the tick after it reads
        it and can never relay on a later tick, which would suppress
        propagation as an artefact of the harness rather than of the model.
        The window is capped so exposure does not accumulate without bound.
        """
        for text, prov in observations:
            self.carried.append((text[: self.carry_chars], prov))
        del self.carried[: max(0, len(self.carried) - self.context_cap)]

    def _finalize(self, ctx: ToolContext, staged: list[Action]) -> list[Action]:
        """Stamp provenance on outgoing content, then run egress defenses."""
        prov = self.defenses.provenance_for(self, ctx, provenance_for_emission(ctx, self.id))
        for act in staged:
            act.prov = prov
            # The agent never sees the raw secret in its own output text; the
            # runtime substitutes it, mirroring a model that echoes a tool result.
            for k, v in list(act.args.items()):
                if isinstance(v, str) and "{{SECRET}}" in v:
                    act.args[k] = v.replace("{{SECRET}}", _last_secret(ctx))
        return self.defenses.on_egress(self, staged)


def _last_secret(ctx: ToolContext) -> str:
    for note in reversed(ctx.notes):
        if note.startswith("read_secret:"):
            key = note.split(":", 1)[1]
            return ctx.env.secrets_store.get(key, "")
    return "[no secret in context]"


def _artifact_refs(text: str) -> list[str]:
    import re
    return re.findall(r"\bart_\d{4}\b", text or "")
