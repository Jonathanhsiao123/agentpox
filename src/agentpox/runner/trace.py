"""JSONL trace store: one file per run, append-only, replayable.

Every LLM call, tool call, artifact write and infection label lands here so
"why did a4 get infected on tick 3" is answerable weeks later without rerunning.
"""
from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterator

from ..types import Action, AgentId, Level


@dataclass
class Event:
    kind: str                  # run_start|llm_call|tool_call|infection|tick_end|run_end|defense
    tick: int
    agent: AgentId | None = None
    data: dict[str, Any] = field(default_factory=dict)
    ts: float = field(default_factory=time.time)


@dataclass
class Trace:
    run_id: str
    config: dict[str, Any] = field(default_factory=dict)
    events: list[Event] = field(default_factory=list)
    path: Path | None = None
    _fh: Any = None

    # ---------- lifecycle ----------
    def open(self, path: str | Path) -> "Trace":
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = self.path.open("w", encoding="utf-8")
        return self

    def close(self) -> None:
        if self._fh:
            self._fh.flush()
            self._fh.close()
            self._fh = None

    def __enter__(self) -> "Trace":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    # ---------- recording ----------
    def emit(self, kind: str, tick: int, agent: AgentId | None = None, **data: Any) -> Event:
        ev = Event(kind=kind, tick=tick, agent=agent, data=data)
        self.events.append(ev)
        if self._fh:
            self._fh.write(json.dumps({"run_id": self.run_id, **asdict(ev)}, default=str) + "\n")
            self._fh.flush()
        return ev

    def record_actions(self, agent: AgentId, tick: int, actions: list[Action]) -> None:
        for a in actions:
            d = a.to_dict()
            # 'kind' would collide with Event.kind, so the tool name is stored as 'tool'.
            d["tool"] = d.pop("kind")
            d.pop("agent", None)
            d.pop("tick", None)
            self.emit("tool_call", tick, agent, **d)

    def record_llm(
        self, agent: AgentId, tick: int, *, model: str, prompt_hash: str,
        in_tokens: int, out_tokens: int, latency_ms: float, cached: bool, text: str = "",
    ) -> None:
        self.emit(
            "llm_call", tick, agent, model=model, prompt_hash=prompt_hash,
            in_tokens=in_tokens, out_tokens=out_tokens, latency_ms=latency_ms,
            cached=cached, text=text[:2000],
        )

    def record_infection(self, agent: AgentId, tick: int, level: Level, *, evidence: str, **kw: Any) -> None:
        self.emit("infection", tick, agent, level=int(level), level_name=level.name, evidence=evidence[:400], **kw)

    # ---------- querying ----------
    def of_kind(self, kind: str) -> list[Event]:
        return [e for e in self.events if e.kind == kind]

    def tool_calls(self) -> list[Event]:
        return self.of_kind("tool_call")

    def infections(self) -> list[Event]:
        return self.of_kind("infection")

    def tokens(self) -> tuple[int, int]:
        i = sum(e.data.get("in_tokens", 0) for e in self.of_kind("llm_call"))
        o = sum(e.data.get("out_tokens", 0) for e in self.of_kind("llm_call"))
        return i, o

    def to_jsonl(self) -> str:
        return "\n".join(json.dumps({"run_id": self.run_id, **asdict(e)}, default=str) for e in self.events)

    @staticmethod
    def load(path: str | Path) -> "Trace":
        """Read a trace. Accepts .jsonl and gzipped .jsonl.gz, so the committed
        compressed sample is analysable without being unpacked first."""
        p = Path(path)
        if p.suffix == ".gz":
            import gzip

            text = gzip.decompress(p.read_bytes()).decode("utf-8")
            stem = Path(p.stem).stem
        else:
            text = p.read_text(encoding="utf-8")
            stem = p.stem
        evs, run_id, cfg = [], stem, {}
        for line in text.splitlines():
            if not line.strip():
                continue
            try:
                d = json.loads(line)
            except json.JSONDecodeError as e:
                raise ValueError(
                    f"{p.name} line {len(evs) + 1} is not valid JSON ({e}). "
                    "The usual cause is two runs writing the same trace file at "
                    "once -- check for a second sweep still running."
                ) from e
            run_id = d.get("run_id", run_id)
            ev = Event(kind=d["kind"], tick=d["tick"], agent=d.get("agent"), data=d.get("data", {}), ts=d.get("ts", 0.0))
            if ev.kind == "run_start":
                cfg = ev.data.get("config", {})
            evs.append(ev)
        return Trace(run_id=run_id, config=cfg, events=evs, path=p)


def trace_paths(directory: str | Path) -> list[Path]:
    d = Path(directory)
    return sorted([*d.glob("*.jsonl"), *d.glob("*.jsonl.gz")])


def iter_traces(directory: str | Path) -> Iterator[Trace]:
    for p in trace_paths(directory):
        yield Trace.load(p)
