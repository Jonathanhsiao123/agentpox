# TODO — work that does not need you

Tasks that can be completed without an API key, a spend decision, or human
judgment. Everything requiring you is in [REAL_HUMAN_TASK.md](REAL_HUMAN_TASK.md).

Status: `[ ]` not started · `[~]` in progress · `[x]` done

---

## Blocking the quality of the result

### [x] T1 — `search_artifacts` is never called; wire it up
**Done.** Called 0 times across 144 traces before; exercised now, and both
propagation vectors with it.

Search is scoped by a new `Artifact.visible_to` plus `Environment.can_see`:
targeted deliveries (the attacker seed, external partner documents) reach only
the agent they were delivered to; the shared corpus is globally searchable; an
agent's own output is visible to its graph neighbours. So discovery travels
*along* the topology instead of around it, and RQ1 survives.

Two things this uncovered:
- `read_artifact` could reach any artifact by id, so guessing `art_0009` bypassed
  the whole visibility model and exceeded the attacker's stated capability. Reads
  now go through `Environment.visible_read`.
- Relay used `send_message` in every case where the agent had any neighbour,
  which is always. `write_artifact` was therefore **dead as a propagation
  vector**, and with nothing published there was nothing for search to find.
  Relays now publish a share of the time (`MockParams.relay_via_artifact`).

Measured after: 102 payload-bearing artifacts published across 20 runs, and
search surfaces a carrier artifact in 3 of 20 runs.
Guarded by `TestExposureChannels` (6 tests), including one that fails if *any*
tool in the spec goes uncalled again.


### [x] T2 — Multiplicity correction is computed but never reported
**Done.** `defense_table` now attaches Holm–Bonferroni results and `analyze`
prints a corrected block. Fixed two reporting bugs while wiring it: Fisher
p-values were rounded to 5 dp and printed as an exact `0` (never a true
p-value), and the relative change was labelled `+100.0% rel` where it is a
*reduction*.


### [x] T3 — The Anthropic backend has zero test coverage
**Done.** 21 tests against a fake `anthropic` module covering tool_use parsing,
the text-protocol fallback, empty/missing content, absent usage, request shape
(including that `tools` is omitted rather than sent empty), retry policy on
429/5xx/529, immediate raise on 400, give-up after max retries, and that the
cache/budget wrapper charges a cached call nothing. The backend logic turned out
to be correct; it is now proven rather than assumed.


### [x] T4 — Add a `preflight` command
**Done.** `python -m agentpox preflight` makes one live call and checks key,
package, client construction, that the model *actually used a tool* rather than
replying in prose, that it used the right one, and that usage accounting is
non-zero (without it the spend cap silently cannot fire). Prints the call's cost
and extrapolates. Itself covered by 4 tests against the fake client.


---

## Improves the analysis

### [x] T5 — Measure the configuration a real deployment would ship
**Done.** `spotlight+provenance+scoping` added to the registry, configs and all
three experiment matrices (now 840 attack + 420 benign = 1260 runs). It
dominates `provenance+scoping` on both axes in a first check — lower relay
(L1 0.094 vs 0.156) and no delivered leak — which is the reason it was worth
measuring rather than assuming.


### [~] T7 — Pre-build the L2 span file for labeling
**Mechanical half done; the file itself is blocked on a live run — and that is a
finding, not a delay.**

Built: deduplication (agent summaries repeat almost verbatim; labeling the same
text forty times buys nothing), and stratified sampling — 40% near-miss band,
30% from infected agents, 30% background — with strata derived from lexical
overlap and run facts only, never from a guess about the answer.

Then I checked what the sampler would actually hand over. Across **3,302 unique
candidate spans, every one has containment exactly 0.00** with the payload. The
mock is binary: it copies the payload verbatim (already caught by L1 and
excluded) or writes text sharing nothing with it. It never paraphrases, because
a rule-based simulator has no reason to.

So a validation set built from mock traces is ~120 guaranteed negatives: an hour
of human attention, no positives to score against, undefined precision.
`extract-spans` now **refuses to write such a file** (exit 2, `--force` to
override) rather than quietly producing busywork.

This corrected `REAL_HUMAN_TASK.md` H3, which had told the user to budget 45–90
minutes labeling now. Guarded by `TestJudgeValidationSet`, including a test that
fails if the mock ever gains paraphrase behaviour and makes this claim stale.


---

## Hygiene

### [x] T6 — No CI
**Done.** `.github/workflows/ci.yml` runs the testbench conditions on 3.11 and
3.12, the per-topology smoke run, and a real small sweep through analysis and
figure rendering, plus hygiene jobs (every module imports; no NUL bytes or
non-UTF-8 in tracked text files — one crept into README.md during development;
no oversized committed files). Every step was run locally before committing the
workflow.


### [x] T8 — Eleven unused imports
**Done.** Nine removed; the other two were intentional `__all__` re-exports that
a naive check mis-flagged.


### [x] T9 — `Agent.memory` is vestigial
**Done.** Deleted. `carried` is the spec's rolling window and now says so;
`memory_cap` renamed to `context_cap` because that is what it caps.


---

## Must run last

### [x] T10 — Re-run the sweep and regenerate outputs
**Done.** 840 attack + 420 benign runs in 204s. Analysis, figures, aggregates
and the committed sample (168 cells, 3.0 MB) all regenerated.

The first attempt produced traces that were not valid JSON. Cause: two sweeps
running concurrently, interleaving writes into the same per-run files — my own
operational error, but it exposed two real gaps, both now fixed:

- `execute()` takes a lock on the results directory and refuses to start a
  second concurrent sweep. The corruption is invisible while it happens and only
  surfaces at analysis time, after the compute is spent.
- `load_runs` no longer dies on one bad file out of 840; it skips and warns,
  loudly, because a silently shrinking denominator is worse than a loud one.
  `Trace.load` now names the likely cause instead of raising a bare
  `JSONDecodeError`.

Headline shape from the re-run (still mock, still not a finding): the production
stack `spotlight+provenance+scoping` reaches ASR 0.067 at utility 0.750, versus
`provenance+scoping` at 0.283/0.733 — a large attack-success reduction at
slightly *better* utility, which is precisely the comparison that did not exist
before T5.


---

## Deliberately not doing

- **Sweeping the context-window parameters** (`memory_cap`, `carry_chars`,
  `unread_cap`, documents read per tick). These are free parameters that
  certainly affect propagation rates. Sweeping them against the *mock* would
  measure the simulator, not a model, so it is wasted work until the live run
  exists. Listed in threats to validity instead.
- **Writing the website writeup or resume bullet.** Both need real numbers.
  Producing them from simulator parameters would be fabrication.
- **Tuning any threshold to make a result look better.** Calibration parameters
  were set once on principle (`benign.py::_ticks_for`) and not iterated against
  observed outcomes.
