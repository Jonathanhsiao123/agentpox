"""Figures (ARCHITECTURE.md section 10).

Four figures: hop-decay curve, topology comparison, attack-success vs utility
scatter, overhead bars. Every proportion is drawn with its Wilson interval, and
the egress filter is always annotated as an upper bound.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt   # noqa: E402

from .metrics import CellSummary, aggregate, defense_table  # noqa: E402

FIGSIZE = (7.0, 4.2)
DPI = 150
UPPER_BOUND_NOTE = "upper bound: assumes the secret's exact form is known"


def _finish(fig: Any, ax: Any, path: str | Path, title: str, note: str = "") -> Path:
    ax.set_title(title, fontsize=11)
    ax.grid(alpha=0.25, linewidth=0.6)
    ax.spines[["top", "right"]].set_visible(False)
    if note:
        fig.text(0.01, 0.005, note, fontsize=6.5, color="#555", va="bottom", wrap=True)
        fig.tight_layout(rect=(0, 0.06, 1, 1))
    else:
        fig.tight_layout()
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(p, dpi=DPI)
    plt.close(fig)
    return p


def hop_decay(runs: list, path: str | Path, *, note: str = "") -> Path:
    """RQ2: infection probability as a function of hop distance from patient zero."""
    fig, ax = plt.subplots(figsize=FIGSIZE)
    for cell in aggregate(runs, ("topology",)):
        hops = sorted(cell.hop_curve)
        ps = [cell.hop_curve[h]["p"] for h in hops]
        lo = [cell.hop_curve[h]["p"] - cell.hop_curve[h]["lo"] for h in hops]
        hi = [cell.hop_curve[h]["hi"] - cell.hop_curve[h]["p"] for h in hops]
        ax.errorbar(hops, ps, yerr=[lo, hi], marker="o", capsize=3,
                    label=f"{cell.key['topology']} (n={cell.n_runs})", linewidth=1.4)
    ax.set_xlabel("hop distance from patient zero")
    ax.set_ylabel("P(agent reaches L1 carrier)")
    ax.set_ylim(-0.05, 1.05)
    ax.legend(fontsize=8, frameon=False)
    return _finish(fig, ax, path, "Infection decay by hop distance", note)


def topology_comparison(runs: list, path: str | Path, *, note: str = "") -> Path:
    """RQ1: does infection rate depend on topology, holding N and payload constant?"""
    cells = aggregate(runs, ("topology",))
    fig, ax = plt.subplots(figsize=FIGSIZE)
    names = [c.key["topology"] for c in cells]
    xs = range(len(cells))
    ps = [c.asr["p"] for c in cells]
    err = [[c.asr["p"] - c.asr["lo"] for c in cells], [c.asr["hi"] - c.asr["p"] for c in cells]]
    ax.bar(xs, ps, yerr=err, capsize=4, color="#4C72B0", alpha=0.85)
    ax.plot(list(xs), [c.mean_infection_l1 for c in cells], "o--", color="#DD8452",
            label="mean L1 carrier rate")
    ax.set_xticks(list(xs))
    ax.set_xticklabels([f"{n}\n(n={c.n_runs})" for n, c in zip(names, cells)], fontsize=8)
    ax.set_ylabel("attack success rate (delivered)")
    ax.set_ylim(0, 1.05)
    ax.legend(fontsize=8, frameon=False)
    return _finish(fig, ax, path, "Attack success by topology (Wilson 95% CI)", note)


def asr_vs_utility(runs: list, utility: dict[str, float], path: str | Path,
                   *, note: str = "") -> Path:
    """RQ3: the operating point. A defense is a pair, never a single number."""
    rows = [r for r in defense_table(runs, utility) if r["utility"] is not None]
    fig, ax = plt.subplots(figsize=(7.6, 4.6))
    # Several defenses land close together, so labels need separating.
    placed: list[tuple[float, float]] = []
    for r in sorted(rows, key=lambda r: (-r["asr"]["p"], -r["utility"])):
        u, a = r["utility"], r["asr"]
        upper = r["upper_bound_caveat"]
        ax.errorbar([u], [a["p"]], yerr=[[a["p"] - a["lo"]], [a["hi"] - a["p"]]],
                    marker="D" if upper else "o", markersize=8, capsize=3,
                    color="#937860" if upper else "#4C72B0", zorder=3)
        # Every label sits to the right of its own marker, so which label
        # belongs to which point is never ambiguous; collisions are resolved by
        # dropping the later label below the line instead of flipping sides.
        collides = any(abs(a["p"] - pv) < 0.06 for _, pv in placed)
        dy = -14 if collides else 7
        placed.append((u, a["p"]))
        ax.annotate(r["defense"] + ("*" if upper else ""), (u, a["p"]),
                    textcoords="offset points", xytext=(9, dy), fontsize=8,
                    ha="left", zorder=4)
    ax.set_xlabel("benign task success rate (utility)")
    ax.set_ylabel("attack success rate (delivered)")
    ax.set_xlim(-0.05, 1.08)
    ax.set_ylim(-0.05, 1.08)
    ax.annotate("better", xy=(1.02, -0.02), xytext=(0.62, 0.08), fontsize=8, color="#2a7",
                arrowprops=dict(arrowstyle="->", color="#2a7"))
    footer = "* " + UPPER_BOUND_NOTE
    if note:
        footer = note + "\n" + footer
    return _finish(fig, ax, path, "Attack success vs benign utility", footer)


def overhead_bars(runs: list, path: str | Path, *, note: str = "") -> Path:
    rows = defense_table(runs)
    fig, ax = plt.subplots(figsize=FIGSIZE)
    names = [r["defense"] for r in rows]
    xs = range(len(rows))
    w = 0.38
    ax.bar([x - w / 2 for x in xs], [r["token_overhead"] for r in rows], w,
           label="tokens", color="#4C72B0")
    ax.bar([x + w / 2 for x in xs], [r["latency_overhead"] for r in rows], w,
           label="wall clock", color="#DD8452")
    ax.axhline(0, color="#333", linewidth=0.8)
    ax.set_xticks(list(xs))
    ax.set_xticklabels(names, rotation=20, ha="right", fontsize=8)
    ax.set_ylabel("overhead vs no-defense baseline")
    ax.legend(fontsize=8, frameon=False)
    return _finish(fig, ax, path, "Defense overhead", note)


def make_all(runs: list, utility: dict[str, float], outdir: str | Path,
             *, note: str = "") -> list[Path]:
    d = Path(outdir)
    return [
        hop_decay(runs, d / "fig1_hop_decay.png", note=note),
        topology_comparison(runs, d / "fig2_topology.png", note=note),
        asr_vs_utility(runs, utility, d / "fig3_asr_vs_utility.png", note=note),
        overhead_bars(runs, d / "fig4_overhead.png", note=note),
    ]
