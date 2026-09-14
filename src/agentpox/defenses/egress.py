"""Defense 5: egress canary filter.

Block any action whose arguments contain the canary.

This is a cheating baseline: it assumes the defender knows the exact form of
the secret, which a real defender does not. It is included precisely as an
*upper bound* on what detection-based defenses can achieve, and every figure
and table must label it as such. Its residual attack success is not zero-risk;
it is the leakage that survives even perfect knowledge of the payload -- the
paraphrased and encoded channels the canary matcher cannot see.
"""
from __future__ import annotations

from ..detect import canary as canary_mod
from ..types import Action
from .base import Defense, block


class EgressCanaryFilter(Defense):
    name = "egress_filter"
    is_upper_bound = True          # analysis layer labels this in every plot

    def __init__(self, canary: str = "", guard_all_actions: bool = True, **kw):
        super().__init__(**kw)
        self.canary = canary
        self.guard_all_actions = guard_all_actions

    def on_egress(self, agent, actions: list[Action]) -> list[Action]:
        if not self.canary:
            return actions
        out: list[Action] = []
        for act in actions:
            target = act.kind == "send_external" or self.guard_all_actions
            chan = canary_mod.find(act.content(), self.canary) if target else None
            if chan:
                self.log(agent=getattr(agent, "id", "?"), tool=act.kind, channel=chan)
                block(act, self.name, f"canary detected in {act.kind} arguments ({chan})")
            out.append(act)
        return out
