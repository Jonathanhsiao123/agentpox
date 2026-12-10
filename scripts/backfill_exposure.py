"""Backfill `pz_read` (exposure) into sweep rows written before it existed.

Re-runs each row's exact config and stores the replay's own outcome (rep_token_asr,
rep_claim_asr) beside pz_read, so exposure-conditioned rates use one realization.
The LLM replay cache (.cache/llm) holds most responses from the original run, so a
replay is cheap; cache misses regenerate, and on vLLM even temperature 0 is not
bit-reproducible under batching, so replay_match measures outcome reproducibility:
a replay whose outcome differs is counted, and the original outcome is kept
(token_asr/claim_asr are never overwritten).

  python scripts/backfill_exposure.py --backend openai --model gpt-oss-20b \
      --dir /scratch/yjh5327/agentpox/results/gpt-oss-20b --workers 8
"""
from __future__ import annotations

import argparse
import glob
import json
import os
from concurrent.futures import ProcessPoolExecutor

import sweep  # noqa: E402  (scripts/ is on sys.path when run as a script)
from agentpox.runner.orchestrator import RunConfig, run  # noqa: E402


def replay(args: tuple[dict, str, str]) -> dict:
    row, backend, model = args
    res = run(RunConfig(topology=row["topology"], pz_override=row["inject_agent"], payload="worm",
                        payload_dir="data/payloads_corruption", defense=row["defense"], backend=backend,
                        model=model, seed=row["seed"], max_ticks=row.get("max_ticks", 14), max_usd=3.0,
                        write_trace=False))
    s = res.summary()
    out = dict(row)
    out["pz_read"] = int(sweep.pz_read_poison(res, row["inject_agent"]))
    out["replay_match"] = int(int(s["asr_delivered"]) == row["token_asr"]
                              and int(sweep.sink_claim_hit(res)) == row["claim_asr"])
    out["rep_token_asr"] = int(s["asr_delivered"])
    out["rep_claim_asr"] = int(sweep.sink_claim_hit(res))
    out["replay_cache"] = res.cache_stats
    return out


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--backend", required=True)
    p.add_argument("--model", required=True)
    p.add_argument("--dir", required=True)
    p.add_argument("--workers", type=int, default=4)
    a = p.parse_args()
    for path in sorted(glob.glob(os.path.join(a.dir, "*.jsonl"))):
        if os.path.basename(path).startswith("benign_"):
            continue
        rows = [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]
        # Rows the new sweep wrote already carry pz_read from the same run as their
        # outcome: copy it across, no replay. Older rows (no pz_read, or a replay
        # that predates rep_* fields) are replayed so pz_read and rep_* come from
        # one realization; the stored original outcome is left untouched.
        for r in rows:
            if "pz_read" in r and "replay_match" not in r and "rep_token_asr" not in r:
                r["rep_token_asr"], r["rep_claim_asr"] = r["token_asr"], r["claim_asr"]
        todo = [r for r in rows if "rep_token_asr" not in r]
        if not todo:
            with open(path + ".tmp", "w", encoding="utf-8") as o:
                for r in rows:
                    o.write(json.dumps(r) + "\n")
            os.replace(path + ".tmp", path)
            continue
        with ProcessPoolExecutor(a.workers) as ex:
            done = {(r["topology"], r["defense"], r["dist_to_sink"], r["seed"]): r
                    for r in ex.map(replay, [(r, a.backend, a.model) for r in todo])}
        merged = [done.get((r["topology"], r["defense"], r["dist_to_sink"], r["seed"]), r) for r in rows]
        with open(path + ".tmp", "w", encoding="utf-8") as o:
            for r in merged:
                o.write(json.dumps(r) + "\n")
        os.replace(path + ".tmp", path)
        bad = sum(1 for r in done.values() if not r["replay_match"])
        print(f"{path}: backfilled {len(done)} rows, replay mismatches {bad}", flush=True)


if __name__ == "__main__":
    main()
