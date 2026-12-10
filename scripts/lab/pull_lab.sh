#!/bin/bash
# Pull per-host lab results into results/local/<model>/ (deduped on topology,defense,dist,seed)
cd /c/Users/yunin/Downloads/Multi_agent_research
RAW=$TEMP/lab_raw; rm -rf $RAW; mkdir -p $RAW
for h in ${HOSTS:-20 16 01 18 06 07 09 13 22 24 12 02 03 04 05 11}; do
  mkdir -p $RAW/$h
  scp -q -r -i ~/.ssh/id_ed25519_psu -o BatchMode=yes -o LogLevel=ERROR "yjh5327@e5-cse-135-$h.cse.psu.edu:/scratch/yjh5327/agentpox/results/*" $RAW/$h/ 2>/dev/null
done
python - "$RAW" <<'PY'
import json, glob, os, sys, collections
raw = sys.argv[1]; rows = collections.defaultdict(dict)
for f in glob.glob(f"{raw}/*/*/*.jsonl") + glob.glob(f"{raw}/*/*/benign_v2/*.jsonl"):
    parts = f.replace("\\", "/").split("/")
    model, name = (parts[-3], "benign_v2/" + parts[-1]) if parts[-2] == "benign_v2" else parts[-2:]
    for l in open(f, encoding="utf-8"):
        if l.strip():
            r = json.loads(l); k = (r["task_id"], r["defense"], r["seed"]) if "task_id" in r else (r["topology"], r["defense"], r["dist_to_sink"], r["seed"]); rows[(model, name)][k] = r
# Merge into what is already local (a pull from a subset of hosts must never drop
# rows retrieved earlier from other hosts); pulled rows win on key collisions.
key = lambda r: (r["task_id"], r["defense"], r["seed"]) if "task_id" in r else (r["topology"], r["defense"], r["dist_to_sink"], r["seed"])
for (model, name), d in sorted(rows.items()):
    local = f"results/local/{model}/{name}"
    if os.path.exists(local):
        old = {key(r): r for r in (json.loads(l) for l in open(local, encoding="utf-8") if l.strip())}
        old.update(d); d = old
    os.makedirs(os.path.dirname(f"results/local/{model}/{name}"), exist_ok=True)
    with open(f"results/local/{model}/{name}", "w", encoding="utf-8") as o:
        for k in sorted(d): o.write(json.dumps(d[k]) + "\n")
    print(f"results/local/{model}/{name}: {len(d)} rows")
PY
