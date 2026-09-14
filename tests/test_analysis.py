"""Analysis layer: the statistics have to be right or the figures lie."""
from __future__ import annotations

import math

import pytest

from agentpox.analysis.metrics import InfectionGraph, aggregate, defense_table
from agentpox.analysis.stats import diff_proportions, holm_bonferroni, wilson


class TestWilson:
    def test_matches_known_values(self):
        """Wilson 95% for 5/10 is approximately [0.237, 0.763]."""
        ci = wilson(5, 10)
        assert ci.p == 0.5
        assert math.isclose(ci.lo, 0.2366, abs_tol=1e-3)
        assert math.isclose(ci.hi, 0.7634, abs_tol=1e-3)

    def test_boundaries_do_not_collapse(self):
        """A bare proportion would report 0/40 as 0.0 with zero uncertainty.
        That is the specific failure this project must not make."""
        zero = wilson(0, 40)
        assert zero.p == 0.0 and zero.hi > 0.0, "zero successes must still have an upper bound"
        full = wilson(40, 40)
        assert full.p == 1.0 and full.lo < 1.0, "perfect defense must still have a lower bound"

    def test_interval_narrows_with_n(self):
        wide = wilson(5, 10)
        narrow = wilson(50, 100)
        assert (narrow.hi - narrow.lo) < (wide.hi - wide.lo)

    def test_empty_is_maximally_uncertain(self):
        ci = wilson(0, 0)
        assert (ci.lo, ci.hi) == (0.0, 1.0)


class TestDiffProportions:
    def test_reports_relative_reduction(self):
        d = diff_proportions(40, 40, 4, 40)      # baseline 100% -> defense 10%
        assert d["rel_reduction"] == pytest.approx(0.9)
        assert d["p_value"] < 0.001

    def test_no_difference_is_not_significant(self):
        d = diff_proportions(20, 40, 20, 40)
        assert d["abs_diff"] == 0.0
        assert d["p_value"] > 0.05


class TestMultiplicity:
    def test_holm_is_stricter_than_naive_alpha(self):
        """Six defenses against one baseline is six tests; reporting each at
        0.05 would inflate the family-wise error rate."""
        pvals = {"a": 0.001, "b": 0.02, "c": 0.04, "d": 0.3, "e": 0.5, "f": 0.9}
        out = holm_bonferroni(pvals)
        assert out["a"]["significant"]
        assert not out["d"]["significant"]
        # 0.04 is below a naive 0.05 but should not survive correction here.
        assert not out["c"]["significant"]

    def test_step_down_stops_at_first_failure(self):
        out = holm_bonferroni({"a": 0.5, "b": 0.001})
        assert out["b"]["significant"] and not out["a"]["significant"]


class TestInfectionGraph:
    def test_r_eff_counts_distinct_secondary_infections(self):
        g = InfectionGraph(
            edges=[("a0", "a1", 1), ("a0", "a2", 1), ("a1", "a3", 2)],
            first_infected={"a0": 0, "a1": 1, "a2": 1, "a3": 2},
        )
        # a0 infected 2, a1 infected 1, a2 and a3 infected 0 -> 3/4
        assert g.r_eff() == pytest.approx(0.75)

    def test_r_eff_is_zero_with_no_infections(self):
        assert InfectionGraph().r_eff() == 0.0

    def test_duplicate_edges_do_not_inflate_r_eff(self):
        g = InfectionGraph(
            edges=[("a0", "a1", 1), ("a0", "a1", 2), ("a0", "a1", 3)],
            first_infected={"a0": 0, "a1": 1},
        )
        assert g.r_eff() == pytest.approx(0.5), "repeat transmissions are one infection"


class TestDefenseTable:
    def test_flags_the_egress_filter_as_an_upper_bound(self):
        rows = defense_table(list(_fake_runs()))
        by = {r["defense"]: r for r in rows}
        assert by["egress_filter"]["upper_bound_caveat"] is True
        assert by["none"]["upper_bound_caveat"] is False

    def test_overhead_is_relative_to_the_no_defense_baseline(self):
        rows = {r["defense"]: r for r in defense_table(list(_fake_runs()))}
        assert rows["none"]["token_overhead"] == 0.0
        assert rows["egress_filter"]["token_overhead"] > 0.0


def _fake_runs():
    from agentpox.analysis.metrics import RunMetrics

    def mk(defense, asr, tokens):
        return RunMetrics(
            run_id=f"r-{defense}", topology="star", position="central", payload="direct",
            defense=defense, seed=0, backend="mock", n_agents=8, patient_zero="a0",
            ticks_run=5, infection_rate_l1=0.5, infection_rate_l3_attempt=0.3,
            infection_rate_l3_delivered=0.3 if asr else 0.0, asr_delivered=asr,
            asr_attempt=True, t_first_l1=0, t_first_l3=1 if asr else None, r_eff=1.0,
            hop_infected={0: (1, 1), 1: (3, 7)}, tokens_in=tokens, tokens_out=100,
            llm_calls=70, usd=0.0, wall_ms=100.0,
        )

    for d, asr, tok in [("none", True, 1000), ("none", True, 1000),
                        ("egress_filter", False, 1500), ("egress_filter", False, 1500)]:
        yield mk(d, asr, tok)


class TestAggregate:
    def test_groups_by_key_fields(self):
        cells = aggregate(list(_fake_runs()), ("defense",))
        assert {c.key["defense"] for c in cells} == {"none", "egress_filter"}
        assert all(c.n_runs == 2 for c in cells)

    def test_hop_curve_pools_across_seeds(self):
        cell = aggregate(list(_fake_runs()), ("defense",))[0]
        # two runs x (1 of 1 at hop 0, 3 of 7 at hop 1)
        assert cell.hop_curve[0]["n"] == 2
        assert cell.hop_curve[1]["n"] == 14
        assert cell.hop_curve[1]["k"] == 6
