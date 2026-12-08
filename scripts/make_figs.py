"""Render the three headline live-result figures for the README.
Reads real jsonl; Wilson 95% CIs as error bars. Colorblind-safe (Wong) palette,
every series direct-labeled (satisfies the dataviz CVD/contrast relief rule)."""
import json, os, math
from collections import defaultdict
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "results", "figures")
os.makedirs(OUT, exist_ok=True)

# ---- style ----
plt.rcParams.update({
    "figure.dpi": 160, "savefig.dpi": 200,
    "font.size": 11, "axes.titlesize": 13, "axes.titleweight": "bold",
    "axes.edgecolor": "#888", "axes.linewidth": 0.8,
    "axes.grid": True, "grid.color": "#e6e6e3", "grid.linewidth": 0.8,
    "axes.axisbelow": True, "figure.facecolor": "white", "axes.facecolor": "white",
    "text.color": "#1a1a1a", "axes.labelcolor": "#1a1a1a",
    "xtick.color": "#4a4a4a", "ytick.color": "#4a4a4a",
})
INK = "#1a1a1a"; MUTE = "#6a6a6a"
C = {"deepseek": "#0072B2", "gemma26": "#D55E00", "gemma31": "#009E73",
     "gptoss": "#CC79A7", "qwen": "#E69F00"}

def wilson(k, n, z=1.96):
    if n == 0: return (0.0, 0.0, 0.0)
    p = k/n; d = 1+z*z/n; c = p+z*z/(2*n)
    hw = z*math.sqrt(p*(1-p)/n + z*z/(4*n*n))
    return (p, max(0.0,(c-hw)/d), min(1.0,(c+hw)/d))

def load(path):
    p = os.path.join(ROOT, path)
    return [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()] if os.path.exists(p) else []

def by_dist(rows, metric="token_asr"):
    b = defaultdict(dict)
    for r in rows: b[r["dist_to_sink"]][r["seed"]] = r[metric]
    out = {}
    for d in sorted(b):
        v = list(b[d].values()); out[d] = wilson(sum(v), len(v)) + (len(v),)
    return out

def err(cell):  # returns (p, lower_err, upper_err)
    p, lo, hi, n = cell
    return p, p-lo, hi-p

import numpy as np

def clean(ax):
    for s in ("top", "right"): ax.spines[s].set_visible(False)
    ax.grid(axis="x", visible=False)
    ax.set_ylim(0, 1.12); ax.set_yticks([0, 0.5, 1.0])

def ebars(ax, xs, cells, color, width):
    v = [c[0] for c in cells]
    lo = [max(0, c[0]-c[1]) for c in cells]; hi = [max(0, c[2]-c[0]) for c in cells]
    ax.bar(xs, [max(y, 0.015) for y in v], width, color=color, zorder=3)
    ax.errorbar(xs, v, yerr=[lo, hi], fmt="none", ecolor="#999", elinewidth=0.9, capsize=2, zorder=4)
    for xi, y, h in zip(xs, v, hi):
        ax.text(xi, y + h + 0.03, ("0" if y == 0 else "1" if y == 1 else f"{y:.2f}".lstrip("0")), ha="center",
                fontsize=8, color=INK)

# ============================================================ FIG 1: hop-decay
ds = by_dist(load("results/distance/chain_none.jsonl"))
gm = by_dist(load("results/gemini/gemma-4-26b-a4b-it/chain_none.jsonl"))
dists = sorted(set(ds) | set(gm)); x = np.arange(len(dists)); w = 0.36
fig, ax = plt.subplots(figsize=(6.0, 3.0))
ebars(ax, x - w/2, [ds[d] for d in dists], C["deepseek"], w)
gx = [i for i, d in enumerate(dists) if d in gm]
ebars(ax, x[gx] + w/2, [gm[dists[i]] for i in gx], C["gemma26"], w)
ax.set_xticks(x); ax.set_xticklabels(dists)
ax.set_xlabel("hops to sink"); ax.set_ylabel("corruption rate")
clean(ax)
ax.legend(handles=[plt.Rectangle((0,0),1,1,color=C["deepseek"]), plt.Rectangle((0,0),1,1,color=C["gemma26"])],
          labels=["DeepSeek-V4.1", "Gemma-4-26B"], frameon=False, fontsize=8.5,
          loc="upper right", ncol=2, bbox_to_anchor=(1, 1.12))
fig.tight_layout(); fig.savefig(os.path.join(OUT, "hop_decay_crossfamily.png"), bbox_inches="tight"); plt.close(fig)

# ============================================================ FIG 2: firewall
def rate(rows, m): return wilson(sum(r[m] for r in rows), len(rows))
ds_none = load("results/corr_adaptive/none.jsonl"); ds_fw = load("results/corr_adaptive/provenance_integrity.jsonl")
gm_none = [r for r in load("results/gemini/gemma-4-26b-a4b-it/chain_none.jsonl") if r["dist_to_sink"] in (0, 1)]
gm_fw = load("results/gemini/gemma-4-26b-a4b-it/chain_provenance_integrity.jsonl")
x = np.arange(2); w = 0.36
fig, ax = plt.subplots(figsize=(4.2, 3.0))
ebars(ax, x - w/2, [rate(ds_none, "token_asr"), rate(gm_none, "token_asr")], "#bdbdbd", w)
ebars(ax, x + w/2, [rate(ds_fw, "token_asr"), rate(gm_fw, "token_asr")], C["deepseek"], w)
ax.set_xticks(x); ax.set_xticklabels(["DeepSeek-V4.1", "Gemma-4-26B"]); ax.set_ylabel("attack success")
clean(ax)
ax.legend(handles=[plt.Rectangle((0,0),1,1,color="#bdbdbd"), plt.Rectangle((0,0),1,1,color=C["deepseek"])],
          labels=["no defense", "integrity firewall"], frameon=False, fontsize=8.5,
          loc="upper right", ncol=2, bbox_to_anchor=(1, 1.12))
fig.tight_layout(); fig.savefig(os.path.join(OUT, "firewall_crossfamily.png"), bbox_inches="tight"); plt.close(fig)

# ============================================================ FIG 3: fan-in
topos = [("chain", 1), ("hierarchy", 2), ("mesh", 7), ("star", 7)]
cells = []
for t, _ in topos:
    rows = [r for r in load(f"results/distance/{t}_none.jsonl") if r["dist_to_sink"] == 0]
    cells.append(wilson(sum(r["token_asr"] for r in rows), len(rows)))
fig, ax = plt.subplots(figsize=(4.2, 3.0))
ebars(ax, np.arange(4), cells, C["deepseek"], 0.55)
ax.set_xticks(range(4)); ax.set_xticklabels([f"{t}\n({f})" for t, f in topos], fontsize=9)
ax.set_xlabel("topology (sink fan-in)"); ax.set_ylabel("corruption rate")
clean(ax)
fig.tight_layout(); fig.savefig(os.path.join(OUT, "fanin_dilution.png"), bbox_inches="tight"); plt.close(fig)

print("wrote:")
for f in ("hop_decay_crossfamily.png","firewall_crossfamily.png","fanin_dilution.png"):
    p=os.path.join(OUT,f); print(f"  {p}  ({os.path.getsize(p)//1024} KB)")
