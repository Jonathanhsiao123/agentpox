"""Statistics.

Proportions are reported with Wilson intervals, never bare. With 5 seeds per
cell the intervals are wide, and showing them honestly is stronger than point
estimates implying precision that is not there.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from scipy import stats as sps


@dataclass
class Proportion:
    k: int
    n: int
    lo: float
    hi: float
    conf: float = 0.95

    @property
    def p(self) -> float:
        return self.k / self.n if self.n else 0.0

    def __str__(self) -> str:
        return f"{self.p:.3f} [{self.lo:.3f}, {self.hi:.3f}] (n={self.n})"

    def to_dict(self) -> dict:
        return {"k": self.k, "n": self.n, "p": round(self.p, 4),
                "lo": round(self.lo, 4), "hi": round(self.hi, 4), "conf": self.conf}


def wilson(k: int, n: int, conf: float = 0.95) -> Proportion:
    """Wilson score interval. Correct at the boundaries, where a sweep with 0/40
    or 40/40 successes would otherwise report a zero-width interval."""
    if n == 0:
        return Proportion(0, 0, 0.0, 1.0, conf)
    z = sps.norm.ppf(1 - (1 - conf) / 2)
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return Proportion(k, n, max(0.0, centre - half), min(1.0, centre + half), conf)


def diff_proportions(k1: int, n1: int, k2: int, n2: int) -> dict:
    """Two-proportion comparison for 'defense X reduced ASR by Y%'.

    Fisher's exact test, because cells here are small enough that the normal
    approximation is not safe.
    """
    if not n1 or not n2:
        return {"p1": 0.0, "p2": 0.0, "abs_diff": 0.0, "rel_reduction": 0.0, "p_value": 1.0}
    p1, p2 = k1 / n1, k2 / n2
    table = [[k1, n1 - k1], [k2, n2 - k2]]
    try:
        _, pval = sps.fisher_exact(table)
    except ValueError:
        pval = 1.0
    return {
        "p1": round(p1, 4), "p2": round(p2, 4),
        "abs_diff": round(p1 - p2, 4),
        "rel_reduction": round((p1 - p2) / p1, 4) if p1 else 0.0,
        # Not rounded: Fisher p-values here run far below 1e-5, and rounding
        # them would print an exact zero, which is never a true p-value.
        "p_value": float(pval),
        "ci1": wilson(k1, n1).to_dict(), "ci2": wilson(k2, n2).to_dict(),
    }


def bootstrap_mean(xs: list[float], n_boot: int = 5000, conf: float = 0.95,
                   seed: int = 0) -> tuple[float, float, float]:
    """Mean with a percentile bootstrap CI, for non-proportion quantities
    (R_eff, time-to-compromise) where no closed form applies."""
    import numpy as np

    if not xs:
        return 0.0, 0.0, 0.0
    a = np.asarray(xs, dtype=float)
    rng = np.random.default_rng(seed)
    means = rng.choice(a, size=(n_boot, a.size), replace=True).mean(axis=1)
    lo, hi = np.percentile(means, [(1 - conf) / 2 * 100, (1 + conf) / 2 * 100])
    return float(a.mean()), float(lo), float(hi)


def holm_bonferroni(pvals: dict[str, float], alpha: float = 0.05) -> dict[str, dict]:
    """Multiplicity control. Six defense configs compared against one baseline is
    six tests; reporting each at alpha=0.05 would inflate the family-wise error."""
    items = sorted(pvals.items(), key=lambda kv: kv[1])
    m = len(items)
    out: dict[str, dict] = {}
    prev_reject = True
    for i, (name, p) in enumerate(items):
        thresh = alpha / (m - i)
        reject = prev_reject and p <= thresh
        prev_reject = reject
        out[name] = {"p_value": p, "threshold": round(thresh, 5), "significant": bool(reject)}
    return out
