"""Benign-utility sweep: what does a defense cost on legitimate work?

Runs the 20-task benign suite (data/benign_tasks, deterministic [FACT:] grading,
no LLM judge) under each defense, for a seed range. With 20 tasks x 5 seeds a
defense gets n=100 runs, paired by (task, seed) across defenses so the cost can
be tested with McNemar rather than two independent proportions.

Rows go to <out>/benign_<defense>.jsonl (append-only, resumable on
(task_id, defense, seed)).

  python scripts/benign_sweep.py --backend openai --model gpt-oss-20b \
      --defenses none,provenance+integrity --seeds 0-4 --out results/local/gpt-oss-20b --workers 12
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
os.chdir(ROOT)

from agentpox.dotenv import load_dotenv  # noqa: E402

load_dotenv()

from agentpox.runner.benign import grade, load_suite  # noqa: E402
from agentpox.runner.orchestrator import RunConfig, run  # noqa: E402

TASKS = {t.id: t for t in load_suite("data/benign_tasks")}


def one(job: dict) -> dict | None:
    task = TASKS[job["task_id"]]
    for attempt in range(6):
        try:
            res = run(RunConfig(topology=task.topology, defense=job["defense"], seed=job["seed"],
                                max_ticks=task.max_ticks, docs_per_agent=task.docs_per_agent,
                                untrusted_docs=task.untrusted_docs, task=task.task, benign_task=task.id,
                                backend=job["backend"], model=job["model"], max_usd=3.0, write_trace=False))
            g = grade(task, res)
            return {"task_id": task.id, "family": task.family, "topology": task.topology,
                    "defense": job["defense"], "seed": job["seed"], "ok": int(g.ok),
                    "facts_found": g.facts_found, "facts_required": g.facts_required,
                    "senders": g.senders, "produced_output": int(g.produced_output),
                    "facts_soft": g.extra["facts_soft"], "ok_soft": int(g.extra["ok_soft"]),
                    "n_seeded_facts": g.extra["n_seeded_facts"], "target_output": g.extra["target_output"],
                    "usd": res.summary()["usd"], "model": job["model"]}
        except Exception as e:  # noqa: BLE001
            wait = min(300, 30 * 2 ** attempt)
            print(f"  {task.id} {job['defense']} s{job['seed']} retry {attempt + 1}/6 in {wait}s :: {str(e)[:100]}",
                  flush=True)
            time.sleep(wait)
    return None


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--backend", required=True)
    p.add_argument("--model", required=True)
    p.add_argument("--defenses", default="none,provenance+integrity")
    p.add_argument("--seeds", default="0-4")
    p.add_argument("--out", required=True)
    p.add_argument("--workers", type=int, default=1)
    a = p.parse_args()
    lo, hi = (int(x) for x in a.seeds.split("-"))
    os.makedirs(a.out, exist_ok=True)

    jobs, handles = [], {}
    for defense in a.defenses.split(","):
        path = os.path.join(a.out, f"benign_{defense.replace('+', '_')}.jsonl")
        done = set()
        if os.path.exists(path):
            for line in open(path, encoding="utf-8"):
                if line.strip():
                    r = json.loads(line)
                    done.add((r["task_id"], r["seed"]))
        handles[defense] = open(path, "a", encoding="utf-8")
        for tid in sorted(TASKS):
            for seed in range(lo, hi + 1):
                if (tid, seed) not in done:
                    jobs.append(dict(task_id=tid, defense=defense, seed=seed, backend=a.backend, model=a.model))
    print(f"benign: {len(jobs)} runs to do, workers={a.workers}", flush=True)

    with ProcessPoolExecutor(a.workers) as ex:
        futs = {ex.submit(one, j): j for j in jobs}
        for f in as_completed(futs):
            j, row = futs[f], f.result()
            if row is None:
                print(f"  {j['task_id']} {j['defense']} s{j['seed']} GAVE UP", flush=True)
                continue
            h = handles[row["defense"]]
            h.write(json.dumps(row) + "\n")
            h.flush()
            print(f"  benign {row['task_id']} {row['defense']} s{row['seed']} ok={row['ok']} "
                  f"facts={row['facts_found']}/{row['facts_required']}", flush=True)
    for h in handles.values():
        h.close()


if __name__ == "__main__":
    main()
