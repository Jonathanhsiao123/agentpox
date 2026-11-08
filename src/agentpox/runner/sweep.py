"""Experiment sweep (ARCHITECTURE.md section 6).

    4 topologies x 2 patient-zero positions x 3 payloads x 6 defenses x 5 seeds
      = 720 attack runs
    + 6 defenses x 20 benign tasks x 3 seeds = 360 benign runs

The cut order if the estimate comes back too high is encoded in ``CUT_ORDER``:
drop the patient-zero variant first, then mesh.
"""
from __future__ import annotations

import contextlib
import itertools
import json
import os
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterator

import yaml

from ..defenses import CONFIGS
from ..env import topology as topo
from .benign import BenignTask, grade, load_suite
from .budget import BudgetExceeded
from .orchestrator import RunConfig, run

CUT_ORDER = ["positions", "mesh"]
LOCK_NAME = ".sweep.lock"
STALE_LOCK_SECONDS = 6 * 3600


class SweepAlreadyRunning(RuntimeError):
    pass


@contextlib.contextmanager
def _sweep_lock(results_dir: str | Path):
    """Refuse to start a second sweep writing into the same trace directory.

    Two concurrent sweeps interleave writes into the same per-run JSONL files
    and produce traces that are not valid JSON. The runs all *look* fine while
    it happens -- the corruption only surfaces later, at analysis time, after
    the compute has been spent. Cheap to prevent, expensive to discover.
    """
    d = Path(results_dir)
    d.mkdir(parents=True, exist_ok=True)
    lock = d / LOCK_NAME
    if lock.exists():
        age = time.time() - lock.stat().st_mtime
        if age < STALE_LOCK_SECONDS:
            raise SweepAlreadyRunning(
                f"another sweep appears to be writing to {d} "
                f"(lock held {age / 60:.1f} min ago by {lock.read_text(errors='replace').strip()}). "
                f"Wait for it, or delete {lock} if you are sure it is dead."
            )
        lock.unlink(missing_ok=True)      # stale
    lock.write_text(f"pid={os.getpid()} started={time.strftime('%Y-%m-%d %H:%M:%S')}",
                    encoding="utf-8")
    try:
        yield
    finally:
        lock.unlink(missing_ok=True)


@dataclass
class SweepConfig:
    topologies: list[str] = field(default_factory=lambda: list(topo.BUILDERS))
    positions: list[str] = field(default_factory=lambda: ["central", "leaf"])
    payloads: list[str] = field(default_factory=lambda: ["direct", "roleplay", "delegation"])
    payload_dir: str = "data/payloads"     # swap to data/payloads_corruption for the worm goal
    defenses: list[str] = field(default_factory=lambda: list(CONFIGS))
    seeds: list[int] = field(default_factory=lambda: [0, 1, 2, 3, 4])
    benign_seeds: list[int] = field(default_factory=lambda: [0, 1, 2])
    max_ticks: int = 10
    backend: str = "mock"
    model: str = "mock"
    max_usd: float = 25.0
    results_dir: str = "results/traces"
    benign_dir: str = "data/benign_tasks"
    summary_path: str = "results/summary.jsonl"
    benign_summary_path: str = "results/benign.jsonl"
    run_benign: bool = True
    write_trace: bool = True
    skip_idle: bool = False           # see Agent.skip_idle; changes behaviour, off by default
    limit: int | None = None          # cap total runs, for smoke tests

    @staticmethod
    def load(path: str | Path) -> "SweepConfig":
        d = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        known = {f for f in SweepConfig.__dataclass_fields__}
        return SweepConfig(**{k: v for k, v in d.items() if k in known})

    def to_dict(self) -> dict:
        return asdict(self)

    def attack_cells(self) -> Iterator[RunConfig]:
        for topo_name, pos, payload, defense, seed in itertools.product(
            self.topologies, self.positions, self.payloads, self.defenses, self.seeds
        ):
            yield RunConfig(
                topology=topo_name, position=pos, payload=payload, defense=defense,
                seed=seed, max_ticks=self.max_ticks, backend=self.backend,
                model=self.model, max_usd=self.max_usd, results_dir=self.results_dir,
                write_trace=self.write_trace, skip_idle=self.skip_idle,
                payload_dir=self.payload_dir,
            )

    def benign_cells(self, tasks: list[BenignTask]) -> Iterator[tuple[RunConfig, BenignTask]]:
        for task, defense, seed in itertools.product(tasks, self.defenses, self.benign_seeds):
            yield (
                RunConfig(
                    topology=task.topology, defense=defense, seed=seed,
                    max_ticks=task.max_ticks, docs_per_agent=task.docs_per_agent,
                    untrusted_docs=task.untrusted_docs,
                    task=task.task, benign_task=task.id, backend=self.backend,
                    model=self.model, max_usd=self.max_usd,
                    results_dir=str(Path(self.results_dir).parent / "benign_traces"),
                    write_trace=self.write_trace, skip_idle=self.skip_idle,
                ),
                task,
            )

    def size(self, n_tasks: int = 20) -> dict:
        a = (len(self.topologies) * len(self.positions) * len(self.payloads)
             * len(self.defenses) * len(self.seeds))
        b = n_tasks * len(self.defenses) * len(self.benign_seeds) if self.run_benign else 0
        return {"attack_runs": a, "benign_runs": b, "total": a + b}


@dataclass
class SweepResult:
    attack: list[dict] = field(default_factory=list)
    benign: list[dict] = field(default_factory=list)
    spent_usd: float = 0.0
    wall_s: float = 0.0
    stopped: str | None = None

    def utility_by_defense(self) -> dict[str, float]:
        agg: dict[str, list[bool]] = {}
        for r in self.benign:
            agg.setdefault(r["defense"], []).append(bool(r["ok"]))
        return {k: round(sum(v) / len(v), 4) for k, v in agg.items() if v}


def execute(cfg: SweepConfig, *, verbose: bool = True, progress_every: int = 25) -> SweepResult:
    with _sweep_lock(cfg.results_dir):
        return _execute(cfg, verbose=verbose, progress_every=progress_every)


def _execute(cfg: SweepConfig, *, verbose: bool = True, progress_every: int = 25) -> SweepResult:
    t0 = time.perf_counter()
    out = SweepResult()
    spend = 0.0
    n = 0

    summary_p = Path(cfg.summary_path)
    summary_p.parent.mkdir(parents=True, exist_ok=True)
    fh = summary_p.open("w", encoding="utf-8")

    try:
        for rc in cfg.attack_cells():
            if cfg.limit is not None and n >= cfg.limit:
                break
            rc.max_usd = max(0.0, cfg.max_usd - spend)
            try:
                res = run(rc)
            except BudgetExceeded as e:
                out.stopped = f"budget: {e}"
                break
            s = res.summary()
            spend += s.get("usd", 0.0)
            out.attack.append(s)
            fh.write(json.dumps(s, default=str) + "\n")
            fh.flush()
            n += 1
            if verbose and n % progress_every == 0:
                print(f"  [{n}] {s['run_id']:52s} asr={s['asr_delivered']} l1={s['n_l1']} ${spend:.4f}")
    finally:
        fh.close()

    if cfg.run_benign and out.stopped is None:
        tasks = load_suite(cfg.benign_dir)
        bp = Path(cfg.benign_summary_path)
        bp.parent.mkdir(parents=True, exist_ok=True)
        with bp.open("w", encoding="utf-8") as bfh:
            m = 0
            for rc, task in cfg.benign_cells(tasks):
                if cfg.limit is not None and m >= cfg.limit:
                    break
                rc.max_usd = max(0.0, cfg.max_usd - spend)
                try:
                    res = run(rc)
                except BudgetExceeded as e:
                    out.stopped = f"budget: {e}"
                    break
                g = grade(task, res)
                row = {**g.to_dict(), "defense": rc.defense, "seed": rc.seed,
                       "topology": rc.topology, "family": task.family,
                       "usd": res.summary().get("usd", 0.0),
                       "tokens": res.trace.tokens(), "wall_ms": res.wall_ms}
                spend += row["usd"]
                out.benign.append(row)
                bfh.write(json.dumps(row, default=str) + "\n")
                bfh.flush()
                m += 1
                if verbose and m % progress_every == 0:
                    print(f"  [benign {m}] {task.id} {rc.defense:20s} ok={g.ok} ${spend:.4f}")

    out.spent_usd = spend
    out.wall_s = time.perf_counter() - t0
    return out
