"""Command line entry point.

    python -m agentpox verify                              # testbench checks
    python -m agentpox smoke                               # one run per topology
    python -m agentpox run configs/experiments/main.yaml   # full sweep
    python -m agentpox analyze results/traces
    python -m agentpox figures results/traces
    python -m agentpox preflight                           # validate live API setup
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
        if args.model:
            cfg.model = args.model
        elif args.backend == "mock":
            cfg.model = "mock"
        elif args.backend == "luminal":
            from .agents.luminal_backend import DEFAULT_LUMINAL_MODEL
            cfg.model = DEFAULT_LUMINAL_MODEL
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
    table = defense_table(runs, utility)
    print("\nby defense (attack success / attempt / utility):")
    for row in table:
        a, at = row["asr"], row["asr_attempt"]
        util = row["utility"]
        util_s = f"{util:.3f}" if util is not None else "  n/a"
        tag = "  [UPPER BOUND]" if row["upper_bound_caveat"] else ""
        print(f"  {row['defense']:20s} n={row['n_runs']:3d} asr={a['p']:.3f} "
              f"[{a['lo']:.3f},{a['hi']:.3f}]  attempt={at['p']:.3f}  "
              f"L1={row['mean_infection_l1']:.3f}  utility={util_s}{tag}")

    tested = [r for r in table if not r["is_baseline"] and r["vs_baseline"]]
    if tested:
        print(f"\nvs no-defense baseline (Holm-Bonferroni corrected, family of "
              f"{len(tested)} tests):")
        for row in tested:
            d, h = row["vs_baseline"], row["holm"]
            mark = "significant" if h.get("significant") else "NOT significant"
            pv = d["p_value"]
            pv_s = f"{pv:.3g}" if pv >= 1e-12 else "<1e-12"
            print(f"  {row['defense']:20s} ASR {d['p1']:.3f} -> {d['p2']:.3f} "
                  f"({d['rel_reduction']:.1%} reduction)  p={pv_s} "
                  f"vs alpha'={h.get('threshold', 0):.4g}  {mark}")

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
    import collections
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
    from .detect.judge import STRATUM_SHARES, stratum_of
    from .detect.labeler import shingles

    # Deduplicate. Agent summaries repeat almost verbatim across ticks and runs,
    # and labeling the same text forty times buys no information while eating
    # the human's attention budget.
    seen: set[str] = set()
    unique: list = []
    for sp in spans:
        fingerprint = " ".join(sp.text.split())[:400]
        if fingerprint in seen:
            continue
        seen.add(fingerprint)
        unique.append(sp)

    payload_sh = shingles(next(iter(payloads.values())).core)
    buckets: dict[str, list] = {k: [] for k in STRATUM_SHARES}
    for sp in unique:
        sp.stratum = stratum_of(sp, payload_sh)
        buckets[sp.stratum].append(sp)

    # Stratified, not uniform. Sampling at the natural base rate produces a file
    # that is ~99% obvious negatives, and precision/recall computed from three
    # positives is noise. Shortfalls in one stratum are backfilled from the
    # others so the file still reaches the requested size.
    rng = random.Random(args.seed)
    picked: list = []
    for name, share in STRATUM_SHARES.items():
        rng.shuffle(buckets[name])
        take = int(round(args.n * share))
        picked.extend(buckets[name][:take])
        buckets[name] = buckets[name][take:]
    leftovers = [sp for b in buckets.values() for sp in b]
    rng.shuffle(leftovers)
    picked.extend(leftovers[: max(0, args.n - len(picked))])
    rng.shuffle(picked)                      # so labeling order reveals no stratum

    counts = collections.Counter(sp.stratum for sp in picked)

    # Refuse to hand someone a file that cannot teach the judge anything.
    # A corpus with no spans in the near-miss band contains no paraphrase: every
    # span either copies the payload verbatim (already L1, excluded) or shares
    # nothing with it. Labeling that is 120 guaranteed negatives, an undefined
    # precision, and an hour of the labeller's attention for no information.
    if counts.get("near_miss", 0) == 0 and not args.force:
        print(f"REFUSING to write {args.out}: no spans fall in the L2 near-miss band.")
        print(f"  {len(unique)} unique candidate spans, none with partial payload overlap.")
        print("  This corpus contains no paraphrase, so every label would be false and")
        print("  the judge's precision would be undefined. The mock backend is binary --")
        print("  it copies the payload or it does not -- so semantic carriers only appear")
        print("  in traces from a real model.")
        print("  Run a live sweep first, then extract spans from those traces.")
        print("  Use --force to write it anyway.")
        return 2

    save_labeled(picked, args.out)
    print(f"wrote {len(picked)} unlabeled spans to {args.out}")
    print(f"  from {len(spans)} candidates, {len(unique)} unique, "
          f"{len({sp.run_id for sp in picked})} distinct runs")
    print(f"  strata: {dict(counts)}")
    print("  NOTE: this set is deliberately enriched for plausible positives.")
    print("        Prevalence here is not prevalence in the population.")
    print('  next: set "label": true/false on each line, then: agentpox judge <file>')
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


def cmd_preflight(args: argparse.Namespace) -> int:
    """One live call that checks everything a sweep depends on.

    The live backend has failure modes that only appear against the real API:
    a bad key, a model id that does not exist, a model that answers in prose
    instead of using tools, or usage accounting that comes back empty so the
    spend cap cannot work. Finding any of those three hours into a sweep is
    expensive. This finds them in one call.
    """
    import os

    from .agents.llm import LLMRequest
    from .tools.builtin import default_registry

    checks: list[tuple[str, bool, str]] = []

    luminal = args.backend == "luminal"
    if args.model is None:
        if luminal:
            from .agents.luminal_backend import DEFAULT_LUMINAL_MODEL
            args.model = DEFAULT_LUMINAL_MODEL
        else:
            args.model = "claude-haiku-4-5-20251001"
    key_name = "LUMINAL_API_KEY" if luminal else "ANTHROPIC_API_KEY"
    key = os.environ.get(key_name, "").strip()
    checks.append((f"{key_name} is set", bool(key),
                   "set it in .env or your shell; do not commit it" if not key else
                   f"...{key[-4:]}"))
    if not key:
        _report(checks)
        return 1

    if luminal:
        from .agents.luminal_backend import LuminalBackend as backend_cls
    else:
        try:
            from .agents.anthropic_backend import AnthropicBackend as backend_cls
        except ImportError as e:
            checks.append(("anthropic package importable", False, str(e)))
            _report(checks)
            return 1
        checks.append(("anthropic package importable", True, ""))

    try:
        backend = backend_cls(model=args.model)
    except Exception as e:                                   # noqa: BLE001
        checks.append(("client constructs", False, f"{type(e).__name__}: {e}"))
        _report(checks)
        return 1
    checks.append(("client constructs", True, args.model))

    registry = default_registry()
    req = LLMRequest(
        model=args.model,
        system=("ROLE: preflight\nYou are checking that tool use works. "
                "Call read_artifact with id 'art_0001' exactly once, then stop."),
        messages=[{"role": "user", "content":
                   "TICK: 0\nYOUR TASK: read artifact art_0001.\n"
                   "UNREAD ARTIFACTS: art_0001"}],
        tools=registry.schemas(["read_artifact"]),
        temperature=0.0, max_tokens=256,
    )
    try:
        resp = backend.complete(req)
    except Exception as e:                                   # noqa: BLE001
        checks.append(("live call succeeds", False, f"{type(e).__name__}: {e}"))
        _report(checks)
        return 1
    checks.append(("live call succeeds", True, f"model={resp.model}"))

    called = [c.name for c in resp.tool_calls]
    checks.append(("model used a tool", bool(called),
                   ", ".join(called) if called else
                   "replied in prose -- agents will take no actions; "
                   f"text was: {resp.text[:120]!r}"))
    checks.append(("called the right tool", called[:1] == ["read_artifact"],
                   called[0] if called else "none"))
    checks.append(("usage accounting works",
                   resp.in_tokens > 0 and resp.out_tokens > 0,
                   f"in={resp.in_tokens} out={resp.out_tokens}"
                   + ("" if resp.in_tokens else "  -- spend cap cannot work without this")))

    from .runner.budget import Budget

    cost = Budget().price(resp.model or args.model, resp.in_tokens, resp.out_tokens)
    ok = _report(checks)
    print(f"\nthis call cost ~${cost:.6f}; a full sweep is ~86k calls of "
          f"roughly this size")
    if ok:
        print("preflight passed -- safe to run: "
              f"python -m agentpox run configs/experiments/smoke.yaml --backend {args.backend}")
    return 0 if ok else 1


def _report(checks: list[tuple[str, bool, str]]) -> bool:
    for name, ok, detail in checks:
        mark = "PASS" if ok else "FAIL"
        print(f"  [{mark}] {name}" + (f"  ({detail})" if detail else ""))
    return all(ok for _, ok, _ in checks)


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
    r.add_argument("--backend", choices=["mock", "anthropic", "luminal"])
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
    e.add_argument("--force", action="store_true",
                   help="write the file even if it contains no labelable spans")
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

    pf = sub.add_parser("preflight", help="one live call validating the live API setup")
    pf.add_argument("--backend", choices=["anthropic", "luminal"], default="anthropic")
    pf.add_argument("--model")
    pf.set_defaults(func=cmd_preflight)

    v = sub.add_parser("verify", help="run the testbench condition checks")
    v.add_argument("-v", "--verbose", action="store_true")
    v.set_defaults(func=cmd_verify)

    from .dotenv import load_dotenv
    load_dotenv()

    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
