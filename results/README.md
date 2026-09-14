# Results

> **These were produced by the mock backend and are not findings.** They exist
> to demonstrate that the pipeline runs end to end and that the analysis layer
> produces the right shapes. Mock infection rates are simulator parameters. See
> the status note at the top of the repository README.

## What is committed

| Path | What it is |
|---|---|
| `summary.jsonl` | One row per attack run — all 720. Every headline number is derivable from this file. |
| `benign.jsonl` | One row per benign run — all 360, with the deterministic grading detail. |
| `aggregates.json` | Aggregates by topology, patient-zero position, payload variant, and defense. |
| `figures/` | The four figures: hop decay, topology comparison, operating point, overhead. |
| `traces_sample/` | One **full** gzipped trace per cell of the experiment matrix (144 of 720, 2.5 MB). |

## What is not committed, and why

Full traces for a complete sweep are about 245 MB, which does not belong in a
git repository. The per-run summaries above cover **every** run, and the sample
keeps one complete trace per matrix cell so any configuration can still be
audited event by event without an API key.

Rebuild the sample after a sweep:

```bash
python -m agentpox pack results/traces --out results/traces_sample
```

The sample is chosen deterministically (lowest seed in each cell), so it is
stable across rebuilds. Analysis reads gzipped traces directly:

```bash
python -m agentpox analyze results/traces_sample --benign results/benign.jsonl
python -m agentpox figures results/traces_sample --benign results/benign.jsonl
```

Note that aggregates over the sample have one seed per cell rather than five, so
its confidence intervals are correspondingly wider than those computed over the
full sweep.
