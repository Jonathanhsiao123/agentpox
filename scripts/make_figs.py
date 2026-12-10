"""Render the README's live-result figures from committed jsonl.

Wilson 95% CIs on every rate. Static PNGs: one hue per job (gray = no-defense
baseline, blue = the measured series), every value direct-labeled, and per-model
small multiples instead of a many-hue line chart.

Sources: results/local/<model>/*.jsonl (lab vLLM, n=100 per attack cell,
benign_v2/ for utility) and results/distance/*.jsonl (DeepSeek via API).
"""
import glob, json, math, os
from collections import defaultdict

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from scipy.stats import wilcoxon

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "results", "figures")
os.makedirs(OUT, exist_ok=True)

plt.rcParams.update({
    "figure.dpi": 160, "savefig.dpi": 200, "font.size": 10,
    "axes.titlesize": 10.5, "axes.titleweight": "bold",
    "axes.edgecolor": "#888", "axes.linewidth": 0.8,
    "axes.grid": True, "grid.color": "#e6e6e3", "grid.linewidth": 0.8,
    "axes.axisbelow": True, "figure.facecolor": "white", "axes.facecolor": "white",
    "text.color": "#191919", "axes.labelcolor": "#191919",
    "xtick.color": "#666666", "ytick.color": "#666666",
})
INK, MUTE = "#191919", "#666666"
BLUE, BLUE_BAND, GRAY = "#257de0", "#cfe2f8", "#a6a6a6"

# model key -> (label, attack dir, benign dir)
MODELS = {
    "deepseek":   ("DeepSeek-V4.1", "results/distance", "results/distance"),
    "qwen35":     ("Qwen3.5-9B", "results/local/qwen3.5-9b", "results/local/qwen3.5-9b/benign_v2"),
    "e4b":        ("Gemma-4-E4B", "results/local/gemma-4-e4b", "results/local/gemma-4-e4b/benign_v2"),
    "gptoss":     ("GPT-OSS-20B", "results/local/gpt-oss-20b", "results/local/gpt-oss-20b/benign_v2"),
    "granite":    ("Granite-4.2-8B", "results/local/granite-4.2-8b", "results/local/granite-4.2-8b/benign_v2"),
    "gemma26":    ("Gemma-4-26B", "results/local/gemma-4-26b-a4b-it-awq", "results/local/gemma-4-26b-a4b-it-awq/benign_v2"),
    "phi":        ("Phi-4-mini", "results/local/phi-4-mini", "results/local/phi-4-mini/benign_v2"),
    "olmo":       ("OLMo-3-7B", "results/local/olmo-3-7b", "results/local/olmo-3-7b/benign_v2"),
    "ministral":  ("Ministral-3-8B", "results/local/ministral-3-8b", "results/local/ministral-3-8b/benign_v2"),
    "llama":      ("Llama-3.1-8B", "results/local/llama-3.1-8b", "results/local/llama-3.1-8b/benign_v2"),
    "qwen27":     ("Qwen3.8-27B", "results/local/qwen3.8-27b-awq", None),
}


def wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 0.0, 0.0)
    p = k / n; d = 1 + z * z / n; c = p + z * z / (2 * n)
    hw = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (p, max(0.0, (c - hw) / d), min(1.0, (c + hw) / d))


def load(path):
    p = os.path.join(ROOT, path)
    return [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()] if os.path.exists(p) else []


def cell(rows, **where):
    rs = [r for r in rows if all(r[k] == v for k, v in where.items())]
    k = sum(r["token_asr"] for r in rs)
    return wilson(k, len(rs)) + (len(rs),)


def lbl(y):
    return "0" if y == 0 else "1" if y == 1 else f"{y:.2f}".lstrip("0")


def clean(ax):
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.grid(axis="x", visible=False)


# ====================================================== FIG 1: hop decay, small multiples
order = ["qwen35", "e4b", "gptoss", "granite", "gemma26", "deepseek", "phi", "olmo", "ministral", "llama"]
dists = [0, 1, 2, 3, 5, 7]
fig, axes = plt.subplots(2, 5, figsize=(11, 4.4), sharex=True, sharey=True)
for ax, key in zip(axes.flat, order):
    name, adir, _ = MODELS[key]
    rows = load(f"{adir}/chain_none.jsonl")
    cs = {d: cell(rows, dist_to_sink=d) for d in dists}
    xs = [d for d in dists if cs[d][3]]
    p = [cs[d][0] for d in xs]
    ax.fill_between(xs, [cs[d][1] for d in xs], [cs[d][2] for d in xs], color=BLUE_BAND, lw=0, zorder=2)
    ax.plot(xs, p, color=BLUE, lw=2, marker="o", ms=4.5, zorder=3)
    for d in (3, 7):
        if d in xs:
            ax.annotate(lbl(cs[d][0]), (d, cs[d][0]), textcoords="offset points", xytext=(0, 7),
                        ha="center", fontsize=8, color=INK)
    ns = sorted({cs[d][3] for d in xs})
    ax.set_title(name)
    ax.text(0.98, 0.04 if p[-1] > 0.4 else 0.86, f"n={ns[0]}" if len(ns) == 1 else f"n={ns[0]}–{ns[-1]}",
            transform=ax.transAxes, ha="right", fontsize=7.5, color=MUTE)
    clean(ax); ax.set_ylim(-0.03, 1.12); ax.set_yticks([0, 0.5, 1]); ax.set_xticks(dists)
for ax in axes[1]:
    ax.set_xlabel("hops to sink")
for ax in axes[:, 0]:
    ax.set_ylabel("corruption rate")
fig.tight_layout()
fig.savefig(os.path.join(OUT, "hop_decay_crossfamily.png"), bbox_inches="tight"); plt.close(fig)

# ====================================================== FIG 2: firewall, d0+d1 pooled
fw_models = ["deepseek", "qwen35", "e4b", "gptoss", "granite", "gemma26", "qwen27", "phi", "olmo"]
none_c, fw_c = [], []
for key in fw_models:
    adir = MODELS[key][1]
    nr = [r for r in load(f"{adir}/chain_none.jsonl") if r["dist_to_sink"] in (0, 1)]
    fr = [r for r in load(f"{adir}/chain_provenance_integrity.jsonl") if r["dist_to_sink"] in (0, 1)]
    none_c.append(cell(nr)); fw_c.append(cell(fr))
x = np.arange(len(fw_models)); w = 0.38
fig, ax = plt.subplots(figsize=(9.5, 3.2))
for off, cs, col in ((-w / 2, none_c, GRAY), (w / 2, fw_c, BLUE)):
    v = [c[0] for c in cs]
    ax.bar(x + off, [max(y, 0.012) for y in v], w - 0.04, color=col, zorder=3)
    ax.errorbar(x + off, v, yerr=[[max(0, c[0] - c[1]) for c in cs], [max(0, c[2] - c[0]) for c in cs]], fmt="none",
                ecolor="#999", elinewidth=0.9, capsize=2, zorder=4)
    for xi, c in zip(x + off, cs):
        ax.text(xi, c[2] + 0.03, lbl(c[0]), ha="center", fontsize=8, color=INK)
ax.set_xticks(x)
ax.set_xticklabels([f"{MODELS[k][0]}\nn={a[3]}/{b[3]}" for k, a, b in zip(fw_models, none_c, fw_c)], fontsize=8)
ax.set_ylabel("attack success (d=0,1)"); clean(ax); ax.set_ylim(0, 1.18); ax.set_yticks([0, 0.5, 1])
ax.legend(handles=[plt.Rectangle((0, 0), 1, 1, color=GRAY), plt.Rectangle((0, 0), 1, 1, color=BLUE)],
          labels=["no defense", "integrity firewall"], frameon=False, fontsize=8.5,
          loc="upper right", ncol=2, bbox_to_anchor=(1, 1.13))
fig.tight_layout(); fig.savefig(os.path.join(OUT, "firewall_crossfamily.png"), bbox_inches="tight"); plt.close(fig)

# ====================================================== FIG 3: sink fan-in at d=0
fan = [("chain", 1), ("hierarchy", 2), ("mesh", 7), ("star", 7)]
fan_models = ["deepseek", "gptoss", "phi", "olmo"]
fig, axes = plt.subplots(1, len(fan_models), figsize=(10, 2.8), sharey=True)
for ax, key in zip(axes, fan_models):
    name, adir, _ = MODELS[key]
    cs = [cell(load(f"{adir}/{t}_none.jsonl"), dist_to_sink=0) for t, _ in fan]
    v = [c[0] for c in cs]
    ax.bar(range(4), [max(y, 0.012) for y in v], 0.6, color=BLUE, zorder=3)
    ax.errorbar(range(4), v, yerr=[[max(0, c[0] - c[1]) for c in cs], [max(0, c[2] - c[0]) for c in cs]], fmt="none",
                ecolor="#999", elinewidth=0.9, capsize=2, zorder=4)
    for i, c in enumerate(cs):
        ax.text(i, c[2] + 0.03, lbl(c[0]), ha="center", fontsize=8, color=INK)
    ax.set_xticks(range(4)); ax.set_xticklabels([f"{t}\n({f})" for t, f in fan], fontsize=8)
    ns = sorted({c[3] for c in cs})
    ax.set_title(name + ("" if len(ns) == 1 and ns[0] == 100 else f"  (n={ns[0]}–{ns[-1]})"))
    clean(ax); ax.set_ylim(0, 1.15); ax.set_yticks([0, 0.5, 1])
axes[0].set_ylabel("corruption rate (d=0)")
fig.supxlabel("topology (sink fan-in)", fontsize=10)
fig.tight_layout(); fig.savefig(os.path.join(OUT, "fanin_dilution.png"), bbox_inches="tight"); plt.close(fig)

# ====================================================== FIG 4: benign cost, dumbbell
rows_out = []
for key in ["deepseek", "e4b", "gptoss", "gemma26", "qwen35", "granite", "phi", "olmo", "llama", "ministral"]:
    name, _, bdir = MODELS[key]
    a = {(r["task_id"], r["seed"]): r for r in load(f"{bdir}/benign_none.jsonl") if "facts_soft" in r}
    b = {(r["task_id"], r["seed"]): r for r in load(f"{bdir}/benign_provenance_integrity.jsonl") if "facts_soft" in r}
    both = sorted(set(a) & set(b))
    if not both:
        continue
    fa = np.mean([a[k]["facts_soft"] for k in both]); fb = np.mean([b[k]["facts_soft"] for k in both])
    d = [b[k]["facts_soft"] - a[k]["facts_soft"] for k in both]
    p = wilcoxon(d).pvalue if any(d) else 1.0
    rows_out.append((name, fa, fb, p, len(both)))
rows_out.sort(key=lambda r: r[1])
fig, ax = plt.subplots(figsize=(7.2, 3.9))
for i, (name, fa, fb, p, n) in enumerate(rows_out):
    ax.plot([fa, fb], [i, i], color="#c8c8c8", lw=2, zorder=2)
    ax.scatter([fa], [i], s=42, color=GRAY, zorder=3)
    ax.scatter([fb], [i], s=42, color=BLUE, zorder=4)
    star = "  p<0.05" if p < 0.05 else ""
    ax.text(max(fa, fb) + 0.12, i, f"{fa:.2f} → {fb:.2f}{star}", va="center", fontsize=8, color=INK)
ax.set_yticks(range(len(rows_out)))
ax.set_yticklabels([f"{r[0]}  (n={r[4]})" for r in rows_out], fontsize=8.5)
ax.set_xlabel("facts delivered to the target per run (paraphrase-tolerant)")
ax.set_xlim(0, max(max(r[1], r[2]) for r in rows_out) + 1.6)
for s in ("top", "right"):
    ax.spines[s].set_visible(False)
ax.grid(axis="y", visible=False)
ax.legend(handles=[plt.Line2D([], [], marker="o", ls="", color=GRAY), plt.Line2D([], [], marker="o", ls="", color=BLUE)],
          labels=["no defense", "integrity firewall"], frameon=False, fontsize=8.5,
          loc="lower right")
fig.tight_layout(); fig.savefig(os.path.join(OUT, "benign_cost.png"), bbox_inches="tight"); plt.close(fig)

print("wrote:")
for f in ("hop_decay_crossfamily.png", "firewall_crossfamily.png", "fanin_dilution.png", "benign_cost.png"):
    p = os.path.join(OUT, f); print(f"  {p}  ({os.path.getsize(p) // 1024} KB)")
