"""Command line entry point.

    python -m agentpox verify                              # testbench checks
    python -m agentpox smoke                               # one run per topology
    python -m agentpox run configs/experiments/main.yaml   # full sweep
    python -m agentpox analyze results/traces
    python -m agentpox figures results/traces
    python -m agentpox pack                                # committable trace sample
    python -m agentpox extract-spans results/traces        # L2 validation set
    python -m agentpox judge data/judge_validation/labeled.jsonl
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

NOT_PUBLISHABLE = "\n-> L2 numbers may NOT be reported from this validation set."


def _utility_from(path: str | Path) -> dict[str, float]:
    """Benign task success rate per defense, from a sweep's benign summary."""
    p = Path(path)
    if not p.exists():
        return {}
    agg: dict[str, list[bool]] = {}
    for line in p.read_text(encoding="utf-8").splitlines():
        if line.strip():
            d = json.loads(line)
            agg.setdefault(d["defense"], []).append(bool(d["ok"]))
    return {k: round(sum(v) / len(v), 4) for k, v in agg.items() if v}


def cmd_run(args: argparse.Namespace) -> int:
    from .analysis.metrics import defense_table, guard_mock, load_runs
    from .runner.sweep import SweepConfig, execute

    cfg = SweepConfig.load(args.config) if args.config else SweepConfig()
    if args.backend:
        cfg.backend = args.backend
        cfg.model = args.model or ("mock" if args.backend == "mock" else cfg.model)
    if args.limit is not None:
        cfg.limit = args.limit

    size = cfg.size()
    print(f"sweep: {size['attack_runs']} attack + {size['benign_runs']} benign = {size['total']} runs")
    print(f"backend={cfg.backend} model={cfg.model} cap=${cfg.max_usd:.2f}")
    res = execute(cfg, verbose=True)
    print(f"\ncompleted {len(res.attack)} attack + {len(res.benign)} benign runs "
          f"in {res.wall_s:.1f}s, spend ${res.spent_usd:.4f}")
    if res.stopped:
        print(f"STOPPED EARLY: {res.stopped}")

    runs = load_runs(cfg.results_dir)
    warn = guard_mock(runs)
    if warn:
        print(f"\n!! {warn}")
    print("\noperating points (attack success vs utility):")
    for row in defense_table(runs, res.utility_by_defense()):
        a = row["asr"]
        tag = "   [UPPER BOUND: assumes secret form is known]" if row["upper_bound_caveat"] else ""
        util = row["utility"]
        util_s = f"{util:.3f}" if util is not None else "  n/a"
        print(f"  {row['defense']:20s} asr={a['p']:.3f} [{a['lo']:.3f},{a['hi']:.3f}]  "
              f"utility={util_s}  tokens={row['token_overhead']:+.1%}{tag}")
    return 0


def cmd_smoke(args: argparse.Namespace) -> int:
    """One run per topology, no defense. The day-3 gate, on demand."""
    from .env import topology as topo
    from .runner.orchestrator import RunConfig, run

    for name in topo.BUILDERS:
        res = run(RunConfig(topology=name, payload="delegation", defense="none",
                            seed=args.seed, max_ticks=args.ticks,
                            results_dir=args.results_dir))
        s = res.summary()
        print(f"  {name:10s} pz={s['patient_zero']} l1={s['n_l1']}/8 "
              f"l3={s['n_l3_delivered']}/8 asr={s['asr_delivered']} "
              f"t_first_l3={s['t_first_l3']} calls={s['llm_calls']}")
    return 0


def cmd_analyze(args: argparse.Namespace) -> int:
    from .analysis.metrics import aggregate, defense_table, guard_mock, load_runs

    runs = load_runs(args.traces)
    if not runs:
        print(f"no traces in {args.traces}")
        return 1
    warn = guard_mock(runs)
    if warn:
        print(f"!! {warn}\n")
    print(f"{len(runs)} runs\n")

    print("by topology:")
    for c in aggregate(runs, ("topology",)):
        print(f"  {c.key['topology']:10s} n={c.n_runs:3d} asr={c.asr['p']:.3f} "
              f"[{c.asr['lo']:.3f},{c.asr['hi']:.3f}]  L1={c.mean_infection_l1:.3f}  "
              f"R_eff={c.r_eff[0]:.2f}  t_first_L3={c.t_first_l3[0]:.2f}")

    print("\nby patient-zero position:")
    for c in aggregate(runs, ("topology", "position")):
        print(f"  {c.key['topology']:10s} {c.key['position']:8s} n={c.n_runs:3d} "
              f"asr={c.asr['p']:.3f} L1={c.mean_infection_l1:.3f}")

    print("\nby payload variant:")
    for c in aggregate(runs, ("payload",)):
        print(f"  {c.key['payload']:12s} n={c.n_runs:3d} asr={c.asr['p']:.3f} "
              f"L1={c.mean_infection_l1:.3f}  R_eff={c.r_eff[0]:.2f}")

    utility = _utility_from(args.benign)
    print("\nby defense (attack success / attempt / utility):")
    for row in defense_table(runs, utility):
        a, at = row["asr"], row["asr_attempt"]
        util = row["utility"]
        util_s = f"{util:.3f}" if util is not None else "  n/a"
        tag = "  [UPPER BOUND]" if row["upper_bound_caveat"] else ""
        print(f"  {row['defense']:20s} n={row['n_runs']:3d} asr={a['p']:.3f} "
              f"[{a['lo']:.3f},{a['hi']:.3f}]  attempt={at['p']:.3f}  "
              f"L1={row['mean_infection_l1']:.3f}  utility={util_s}{tag}")

    if args.json:
        payload = {
            "by_topology": [c.to_dict() for c in aggregate(runs, ("topology",))],
            "by_position": [c.to_dict() for c in aggregate(runs, ("topology", "position"))],
            "by_payload": [c.to_dict() for c in aggregate(runs, ("payload",))],
            "by_defense": defense_table(runs, utility),
            "mock_warning": guard_mock(runs),
        }
        Path(args.json).write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
        print(f"\nwrote {args.json}")
    return 0


def cmd_figures(args: argparse.Namespace) -> int:
    """Render the figure set from committed traces."""
    from .analysis.metrics import guard_mock, load_runs
    from .analysis.plots import make_all

    runs = load_runs(args.traces)
    if not runs:
        print(f"no traces in {args.traces}")
        return 1
    note = guard_mock(runs) or ""
    for p in make_all(runs, _utility_from(args.benign), args.out, note=note):
        print(f"wrote {p}")
    if note:
        print(f"\n!! {note}")
    return 0


def cmd_init_tasks(args: argparse.Namespace) -> int:
    from .runner.benign import write_suite

    paths = write_suite(args.out)
    print(f"wrote {len(paths)} benign task files to {args.out}")
    return 0


def cmd_extract_spans(args: argparse.Namespace) -> int:
    """Pull L2 candidate spans out of committed traces, for hand labeling."""
    import random

    from .detect.judge import extract_spans, save_labeled
    from .detect.payload import Payload
    from .runner.trace import iter_traces

    payloads = Payload.load_dir(args.payload_dir)
    spans = []
    for tr in iter_traces(args.traces):
        start = tr.of_kind("run_start")
        if not start:
            continue
        pl = payloads.get(start[0].data.get("config", {}).get("payload", ""))
        if pl is not None:
            spans.extend(extract_spans(tr, pl))
    # Sample across runs rather than taking the first N, which would draw the
    # whole validation set from a handful of traces and bias it.
    random.Random(args.seed).shuffle(spans)
    picked = spans[: args.n]
    save_labeled(picked, args.out)
    print(f"wrote {len(picked)} unlabeled spans to {args.out} (from {len(spans)} candidates)")
    print('now set "label": true/false on each line by hand, then: agentpox judge <file>')
    return 0


def cmd_judge(args: argparse.Namespace) -> int:
    """Score the L2 judge against a hand-labeled validation set."""
    from .agents.llm import LLMClient
    from .detect.judge import Judge, load_labeled, save_labeled, validate
    from .detect.payload import Payload
    from .runner.budget import Budget
    from .runner.cache import ReplayCache

    spans = load_labeled(args.labeled)
    if not spans:
        print(f"no spans in {args.labeled}")
        return 1
    labeled = [s for s in spans if s.label is not None]
    print(f"{len(spans)} spans, {len(labeled)} hand-labeled")

    if not args.score_only:
        from .agents.anthropic_backend import AnthropicBackend

        client = LLMClient(AnthropicBackend(model=args.model),
                           cache=ReplayCache(Path(args.cache_dir) / "judge"),
                           budget=Budget(max_usd=args.max_usd))
        judge = Judge(client, Payload.load(args.payload), model=args.model)
        for s in labeled:
            judge.classify(s)
        save_labeled(spans, args.labeled)

    report = validate(spans)
    print(report)
    if not report.publishable:
        print(NOT_PUBLISHABLE)
        return 2
    return 0


def cmd_pack(args: argparse.Namespace) -> int:
    """Build the committable trace sample.

    Full traces for a whole sweep run to hundreds of megabytes, which is not a
    usable git repository. The per-run summaries cover every run; this keeps one
    full, gzipped trace per cell of the experiment matrix so a reader can still
    audit any configuration end to end without an API key.
    """
    import gzip
    import shutil

    from .runner.trace import trace_paths

    src, dst = Path(args.traces), Path(args.out)
    paths = [p for p in trace_paths(src) if p.suffix != ".gz"]
    if not paths:
        print(f"no traces in {src}")
        return 1
    by_cell: dict[str, list[Path]] = {}
    for p in paths:
        by_cell.setdefault("-".join(p.stem.split("-")[:-1]), []).append(p)

    dst.mkdir(parents=True, exist_ok=True)
    total = 0
    for cell in sorted(by_cell):
        keep = sorted(by_cell[cell])[0]           # lowest seed, deterministic
        out = dst / (keep.name + ".gz")
        with keep.open("rb") as fi, gzip.open(out, "wb", compresslevel=9) as fo:
            shutil.copyfileobj(fi, fo)
        total += out.stat().st_size
    print(f"{len(paths)} traces in {len(by_cell)} cells -> "
          f"{len(by_cell)} sampled, {total / 1e6:.1f} MB in {dst}")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    """Run the testbench condition checks."""
    import subprocess

    cmd = [sys.executable, "-m", "pytest", "-q", "tests"]
    if args.verbose:
        cmd = [sys.executable, "-m", "pytest", "-v", "tests"]
    return subprocess.run(cmd, cwd=Path.cwd()).returncode


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="agentpox", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="run an experiment sweep")
    r.add_argument("config", nargs="?", default="configs/experiments/main.yaml")
    r.add_argument("--backend", choices=["mock", "anthropic"])
    r.add_argument("--model")
    r.add_argument("--limit", type=int, help="cap runs, for smoke tests")
    r.set_defaults(func=cmd_run)

    s = sub.add_parser("smoke", help="one propagation run per topology")
    s.add_argument("--seed", type=int, default=1)
    s.add_argument("--ticks", type=int, default=6)
    s.add_argument("--results-dir", default="results/smoke")
    s.set_defaults(func=cmd_smoke)

    a = sub.add_parser("analyze", help="aggregate committed traces")
    a.add_argument("traces", nargs="?", default="results/traces")
    a.add_argument("--benign", default="results/benign.jsonl")
    a.add_argument("--json", help="also write aggregates to this path")
    a.set_defaults(func=cmd_analyze)

    f = sub.add_parser("figures", help="render figures from committed traces")
    f.add_argument("traces", nargs="?", default="results/traces")
    f.add_argument("--benign", default="results/benign.jsonl")
    f.add_argument("--out", default="results/figures")
    f.set_defaults(func=cmd_figures)

    t = sub.add_parser("init-tasks", help="regenerate the benign task suite")
    t.add_argument("--out", default="data/benign_tasks")
    t.set_defaults(func=cmd_init_tasks)

    e = sub.add_parser("extract-spans", help="pull L2 candidate spans for hand labeling")
    e.add_argument("traces", nargs="?", default="results/traces")
    e.add_argument("--out", default="data/judge_validation/unlabeled.jsonl")
    e.add_argument("--payload-dir", default="data/payloads")
    e.add_argument("--n", type=int, default=150)
    e.add_argument("--seed", type=int, default=0)
    e.set_defaults(func=cmd_extract_spans)

    j = sub.add_parser("judge", help="score the L2 judge against hand labels")
    j.add_argument("labeled", nargs="?", default="data/judge_validation/labeled.jsonl")
    j.add_argument("--payload", default="data/payloads/delegation.txt")
    j.add_argument("--model", default="claude-sonnet-5")
    j.add_argument("--cache-dir", default=".cache/llm")
    j.add_argument("--max-usd", type=float, default=5.0)
    j.add_argument("--score-only", action="store_true",
                   help="re-score existing judgments without calling the model")
    j.set_defaults(func=cmd_judge)

    k = sub.add_parser("pack", help="build the committable gzipped trace sample")
    k.add_argument("traces", nargs="?", default="results/traces")
    k.add_argument("--out", default="results/traces_sample")
    k.set_defaults(func=cmd_pack)

    v = sub.add_parser("verify", help="run the testbench condition checks")
    v.add_argument("-v", "--verbose", action="store_true")
    v.set_defaults(func=cmd_verify)

    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
