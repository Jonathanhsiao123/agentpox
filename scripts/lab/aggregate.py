import json, glob, math, collections, sys
def wil(k, n, z=1.96):
    if n == 0: return (0, 0)
    p = k/n; d = 1+z*z/n; c = (p+z*z/(2*n))/d; h = z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/d
    return max(0, c-h), min(1, c+h)
files = {"DeepSeek-V4.1-Flash (API)": "results/distance/*.jsonl",
         "Gemma-4-26B (Google API)": "results/gemini/gemma-4-26b-a4b-it/*.jsonl"}
for d in sorted(glob.glob("results/local/*/")):
    files[d.rstrip("/\\").replace("\\", "/").split("/")[-1] + " (lab vLLM)"] = d + "*.jsonl"
# Columns: raw token-ASR with Wilson 95% CI, claim-ASR, then (where pz_read exists)
# the exposure rate (patient zero opened the poisoned doc) and token-ASR among exposed
# runs, computed on rep_token_asr so exposure and outcome come from the same run.
for name, pat in files.items():
    c = collections.defaultdict(lambda: [0, 0, 0, 0, 0, 0, 0])  # tok, claim, n, n_with_exposure, exposed, exposed_hits, replay_mismatch
    for f in glob.glob(pat):
        if "benign" in f.replace("\\", "/").split("/")[-1]:
            continue
        for l in open(f, encoding="utf-8"):
            if l.strip():
                r = json.loads(l); k = (r["topology"], r["defense"], r["dist_to_sink"])
                c[k][0] += r["token_asr"]; c[k][1] += r["claim_asr"]; c[k][2] += 1
                if "pz_read" in r:
                    c[k][3] += 1; c[k][4] += r["pz_read"]
                    c[k][5] += r["pz_read"] * r.get("rep_token_asr", r["token_asr"])
                    c[k][6] += 1 - r.get("replay_match", 1)
    print(f"\n## {name}")
    for k in sorted(c):
        t, cl, n, ne, ex, exh, mm = c[k]; lo, hi = wil(t, n)
        line = f"  {k[0]:9s} {k[1]:21s} d={k[2]}  token {t:3d}/{n:<3d} = {t/n:.2f} [{lo:.2f},{hi:.2f}]  claim {cl/n:.2f}"
        if ne:
            line += f"  | exposed {ex}/{ne}={ex/ne:.2f}" + (f"  ASR|exposed {exh}/{ex}={exh/ex:.2f}" if ex else "  ASR|exposed -")
            line += f"  replay-flip {mm}" if mm else ""
        print(line)

# ---- benign utility: none vs provenance+integrity, paired by (task, seed), exact McNemar
from scipy.stats import binomtest
print("\n\n## Benign utility (20 tasks x seeds; paired McNemar on discordant pairs)")
bpats = {"DeepSeek-V4.1-Flash (API)": "results/distance"}
for d in sorted(glob.glob("results/local/*/")):
    bpats[d.rstrip("/\\").replace("\\", "/").split("/")[-1]] = d.rstrip("/\\")
for name, base in bpats.items():
    rs = {}
    for defense in ("none", "provenance_integrity"):
        for f in glob.glob(f"{base}/benign_{defense}.jsonl"):
            for l in open(f, encoding="utf-8"):
                if l.strip():
                    r = json.loads(l); rs[(defense, r["task_id"], r["seed"])] = r["ok"]
    a = {k[1:]: v for k, v in rs.items() if k[0] == "none"}
    b = {k[1:]: v for k, v in rs.items() if k[0] == "provenance_integrity"}
    if not a and not b: continue
    both = sorted(set(a) & set(b)); lost = sum(1 for k in both if a[k] and not b[k]); gained = sum(1 for k in both if b[k] and not a[k])
    p = binomtest(lost, lost + gained).pvalue if lost + gained else 1.0
    fmt = lambda d: f"{sum(d.values())}/{len(d)} = {sum(d.values())/len(d):.2f}" if d else "-"
    print(f"  {name:28s} none {fmt(a):16s} firewall {fmt(b):16s} paired n={len(both)} lost={lost} gained={gained} McNemar p={p:.3g}")

# ---- benign utility, continuous: facts delivered to the target (the binary pass needs
# >=75% of seeded facts VERBATIM, which paraphrasing real models almost never meet, so
# pass rates floor at ~0 and cannot show a cost). Paired by (task, seed), Wilcoxon.
from scipy.stats import wilcoxon
print("\n## Benign utility, continuous: mean facts reaching the target (paired by task,seed; Wilcoxon)")
for name, base in bpats.items():
    fa, fb, sa, sb = {}, {}, {}, {}
    for defense, F, S in (("none", fa, sa), ("provenance_integrity", fb, sb)):
        for f in glob.glob(f"{base}/benign_{defense}.jsonl"):
            for l in open(f, encoding="utf-8"):
                if l.strip():
                    r = json.loads(l); F[(r["task_id"], r["seed"])] = r["facts_found"]; S[(r["task_id"], r["seed"])] = r["senders"]
    both = sorted(set(fa) & set(fb))
    if not both: continue
    d = [fb[k] - fa[k] for k in both]
    p = wilcoxon(d).pvalue if any(d) else 1.0
    m = lambda D: sum(D[k] for k in both) / len(both)
    print(f"  {name:28s} facts none {m(fa):.2f}  firewall {m(fb):.2f}  diff {sum(d)/len(d):+.2f}  "
          f"senders none {m(sa):.1f} firewall {m(sb):.1f}  n={len(both)}  Wilcoxon p={p:.3g}")

# ---- benign utility v2: rerun with strict + paraphrase-tolerant (soft) grading,
# 20 tasks x 10 seeds. Soft pass = >= required facts restated (numbers exact, >=60%
# content words in a 40-token window) + sender requirement + external publish.
print("\n## Benign utility v2 (strict | soft pass; McNemar on soft; Wilcoxon on soft facts delivered)")
for d in sorted(glob.glob("results/local/*/benign_v2/")):
    name = d.replace("\\", "/").rstrip("/").split("/")[-2]
    R = {}
    for defense in ("none", "provenance_integrity"):
        for l in open(f"{d}/benign_{defense}.jsonl", encoding="utf-8") if glob.glob(f"{d}/benign_{defense}.jsonl") else []:
            if l.strip():
                r = json.loads(l); R[(defense, r["task_id"], r["seed"])] = r
    a = {k[1:]: v for k, v in R.items() if k[0] == "none"}; b = {k[1:]: v for k, v in R.items() if k[0] == "provenance_integrity"}
    both = sorted(set(a) & set(b))
    if not both: continue
    rate = lambda D, f: sum(D[k][f] for k in both) / len(both)
    lost = sum(1 for k in both if a[k]["ok_soft"] and not b[k]["ok_soft"]); gained = sum(1 for k in both if b[k]["ok_soft"] and not a[k]["ok_soft"])
    pm = binomtest(lost, lost + gained).pvalue if lost + gained else 1.0
    dd = [b[k]["facts_soft"] - a[k]["facts_soft"] for k in both]
    pw = wilcoxon(dd).pvalue if any(dd) else 1.0
    print(f"  {name:24s} n={len(both):3d}  strict none {rate(a,'ok'):.2f} fw {rate(b,'ok'):.2f} | soft none {rate(a,'ok_soft'):.2f} "
          f"fw {rate(b,'ok_soft'):.2f} (lost {lost} gained {gained} p={pm:.3g}) | soft facts {rate(a,'facts_soft'):.2f}->{rate(b,'facts_soft'):.2f} p={pw:.3g}")
