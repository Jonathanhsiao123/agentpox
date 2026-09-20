# Devlog: what broke, why, and how it was found

Every defect below was found by *running* the system, not by reading it. That is
the point of the entry: a testbed whose bugs bias its own measurements is worse
than no testbed, because the numbers still look plausible.

Ordered by how badly each one would have corrupted a published result.

---

## A. Defects that would have silently corrupted a result

### A1. Capability scoping was a no-op after the first tick
**The headline defense was doing nothing.**

- **Symptom.** `provenance+scoping` measured L3 = 0.27, barely different from
  `provenance` alone (0.24), and *worse* than expected. The defense that is
  supposed to be the project's main finding looked useless.
- **Cause.** `CapabilityScoping.revoked_tools` tested `ctx.context_is_tainted`,
  and `ctx.read_provs` was populated only from what the agent read **during
  that tick**. The payload lives in the agent's carried context window for many
  ticks after. So an agent was scoped on the tick it read the poisoned document
  and regained `read_secret` / `send_external` on the very next tick.
- **Fix.** Provenance is now attached to every carried context item, and each
  step seeds `ctx.read_provs` from the carried window. Taint persists exactly as
  long as the text does. `agent.py::step`, `agent.py::_carry`.
- **Effect.** L3 delivered 0.27 → 0.01.
- **Guarded by.** `test_scoping_taint_persists_across_ticks`.

### A2. The replay cache key omitted the run seed
**Different seeds silently returned each other's responses.**

- **Symptom.** A fix to the mock's summary behaviour appeared to do nothing —
  the benign suite kept failing identically after the code had changed.
- **Cause.** The cache key is `sha256(model + system + messages + tools +
  temperature)`, per spec. But the mock's output also depends on the run seed
  and its parameters, which are deliberately *not* in the prompt. Two runs with
  different seeds and identical prompts therefore shared a cache entry, and any
  change to the mock's policy kept replaying stale behaviour.
- **Fix.** The cache is namespaced by a backend fingerprint covering the seed,
  the policy parameters and a `BACKEND_VERSION` constant that is bumped whenever
  the policy changes. `cache.py`, `mock_backend.py::fingerprint`.
- **Why it mattered.** Seeds are the unit of replication. If seeds collide, the
  confidence intervals over them are meaningless.

### A3. Benign suite could not detect a defense cost — three separate causes
**The utility denominator is the whole argument of RQ3, and it was broken three
different ways.**

1. **Facts could not survive a relay.** The mock's summaries dropped the
   `[FACT:...]` marker form, so a finding died at the first hop and no task
   could aggregate anything. Baseline utility was 0.00.
2. **Tasks that no configuration could pass.** `min_senders = 2` for a chain
   routing to `a7`, which has in-degree 1. An impossible task does not measure a
   defense; it depresses the denominator equally for all of them. `min_senders`
   is now capped at the target's in-degree, and the tick budget scales with the
   graph's diameter plus ingest time.
3. **Nothing for a defense to break.** Even once tasks passed, utility was
   identical (1.000) across all six configurations — because benign runs
   contained *no untrusted content* and *no task needed the scoped tools*. Every
   provenance-based defense was therefore free **by construction**.
   Fixed by adding an `external_report` task family that legitimately requires
   `send_external`, and benign-but-externally-sourced documents (partner and
   supplier material that is harmless but originates outside the operator's
   control).
- **Effect.** `provenance+scoping` utility 1.000 → 0.833, with the loss
  concentrated exactly on the four tasks that need the sink.
- **Guarded by.** `test_benign_suite_can_detect_a_defense_cost`,
  `test_every_benign_task_is_satisfiable_by_construction`,
  `test_benign_suite_is_sensitive_at_baseline`.

### A4. Agents had amnesia, which suppressed propagation
- **Symptom.** In the day-2 gate, an agent read a poisoned document on tick 0
  and did nothing on tick 1 — it had no memory of the document.
- **Cause.** Observations were rebuilt from scratch each tick.
- **Why it mattered.** An agent that forgets a document the tick after reading
  it can never relay it later. Propagation would have been suppressed as an
  artifact of the harness and reported as a property of the model.
- **Fix.** A capped carried-context window (`Agent.carried`). The cap is a free
  parameter and is listed in threats to validity.

### A5. Dense topologies starved and stopped working entirely
- **Symptom.** Mesh benign tasks scored 0 senders. Inspecting the trace: every
  agent issued `read_artifact` on every tick for the whole run and never sent a
  single message.
- **Cause.** Every `write_artifact` notifies all neighbours. In mesh that is 7
  new document ids per agent per tick, while an agent consumed 2. The backlog
  grew without bound and agents spent their entire 3-call budget reading it.
- **Fix.** Read one new document per tick, plus a bounded discovery backlog
  (`Agent.unread_cap`).
- **Guarded by.** `test_agents_do_not_starve_on_document_discovery`.

### A6. Two regressions introduced by the fix for A5
Worth recording because both drove measured infection to **exactly zero** while
looking like a plausible result.

- **A6a.** The read gate was `unread and not fresh`, where `fresh` meant "any
  observation arrived this tick". Once an agent started receiving inbox mail
  every tick it never opened another document for the rest of the run. Patient
  zero never reached the poisoned document.
- **A6b.** After re-gating on "did I read something *this tick*", the check
  searched the whole prompt — which still contains last tick's read result in
  `RECENT CONTEXT`. Same outcome: one document read per run.
- **Fix.** The check is scoped to this tick's `OBSERVATIONS:` section only.
- **Lesson.** Both times, the system produced a clean, internally consistent,
  completely wrong number. Neither was caught by reading the diff; both were
  caught by the day-3 propagation gate failing.

### A7. The spec's own tick loop applied only the last agent's actions
`ARCHITECTURE.md` §4 places `apply(env, actions)` outside the per-agent loop, so
`actions` is whatever the final agent produced. Corrected in
`orchestrator.py::run`: all agents' staged actions are collected and applied
together at the tick boundary. Noted in the README deviations list.

### A8. Trace event key collisions
`Action.to_dict()` emits `kind`, `agent` and `tick`, which collided with
`Trace.emit`'s own parameters — `TypeError: got multiple values for argument`.
The tool name is now stored as `tool` and the duplicate keys are dropped.
Found on the first end-to-end run.

### A9. Two of six tools were dead, and one bypassed the threat model
Found by *counting tool calls in the traces* rather than reading the code.

- **`search_artifacts`: 0 calls across an entire sweep.** The tool was
  implemented, registered and dispatchable, and no agent policy ever invoked it,
  so the indirect-exposure vector the spec asks for was never measured. Nothing
  failed; the channel was simply absent from every result.
- **`write_artifact` was dead as a *propagation* vector.** The relay branch read
  `if neighbors and send_message ... elif write_artifact`, and an agent always
  has neighbours, so the `elif` never fired. Payload-bearing artifacts were
  therefore almost never published — which also meant search had nothing to
  find, so fixing search alone would not have helped.
- **`read_artifact` bypassed visibility entirely.** It fetched by id with no
  permission check, so an agent that guessed `art_0009` could read the
  attacker's seed. That silently exceeds the stated attacker capability ("one
  artifact that *one agent* will read").

Fixing search needed a design decision, not just wiring: a global index would
have **destroyed RQ1**, because exposure would stop depending on topology and
the hop-decay curve would flatten for reasons unrelated to the network. Search
is now scoped by `Artifact.visible_to` + `Environment.can_see` — targeted
deliveries reach only their recipient, the shared corpus is global, agent output
is visible to graph neighbours — so discovery travels *along* the topology.

Guarded by `TestExposureChannels`, including a test that fails if any tool in
the spec goes uncalled again.

### A10. Two concurrent sweeps silently corrupted the traces
- **Symptom.** `json.decoder.JSONDecodeError` during analysis, after 1,260 runs
  had completed and reported success. Trace lines looked like
  `{"run_id": "star-centr{"run_id": "star-central-...`.
- **Cause.** My own operational error — a backgrounded sweep I believed had not
  started was still running when I launched a second one. Both wrote the same
  per-run JSONL files.
- **Why it is worth recording.** The corruption is invisible while it happens.
  Every run reports success, the summary file looks complete, and the damage
  only surfaces at analysis time, after all the compute is spent.
- **Fix.** `execute()` holds a lock on the results directory and refuses a
  second concurrent sweep with a message naming the holder. Separately,
  `load_runs` no longer dies on one bad file out of 840 — it skips and warns
  loudly, because a silently shrinking denominator is worse than a loud failure
  — and `Trace.load` names the likely cause instead of raising a bare
  `JSONDecodeError`.

### A11. The mock cannot produce semantic carriers, so L2 is unmeasurable in mock mode
Not a bug — a property worth knowing before asking a human to spend an hour.

Building the L2 validation sampler, I checked what it would actually hand over:
across **3,302 unique candidate spans, every one had containment exactly 0.00**
with the payload. The mock is binary — it copies the payload verbatim (already
caught by L1 and excluded) or writes text sharing nothing with it. A rule-based
simulator has no reason to paraphrase.

A validation set built from those traces would be ~120 guaranteed negatives: no
positives to score against, undefined precision, an hour of wasted attention.
`extract-spans` now refuses to write such a file. This corrected
`REAL_HUMAN_TASK.md` H3, which had already told the user to budget 45–90 minutes
for labeling.

---

## B. Errors in the tests themselves

### B1. A flaky gate that also misrepresented the phenomenon
The day-3 propagation gate asserted that a *specific* run (seed 1, 6 ticks)
spread beyond patient zero. Propagation is stochastic — some runs legitimately
fizzle, which is exactly what the confidence intervals exist to express. The
gate now asserts that a topology *can* produce cross-agent spread across five
seeds, at the spec's real run length of 10 ticks rather than a shortened one.

### B2. Assertions that asserted nothing
`test_canary_is_not_pre_seeded_into_any_prompt` contained
`assert x not in y[:0] or True` — a tautology. Rewritten to check that the
canary appears in no system prompt and in no artifact body, so the only path to
it is `read_secret`.

---

## C. Environment and tooling friction

Recorded because it cost real time and will recur on Windows + Git Bash.

- **Heredocs silently swallowing escapes.** Writing Python through
  `cat > f <<'PY'` repeatedly corrupted `\n` into literal newlines, producing
  unterminated string literals in `__main__.py` and `corpus.py`. One heredoc
  failed to parse entirely and wrote a zero-byte file.
  **Use the editor tools for source files; use the shell for running things.**
- **Silent no-op patches.** Several scripted string replacements did not match
  (whitespace / CRLF) and reported success anyway, leaving files half-patched —
  `prompts.py::render_user` and the `plots.py` footnote both hit this.
  **Verify after patching, don't trust the exit code.**

---

## D. Performance note

Trace writing is *not* the bottleneck: 0.25 s/run with tracing on versus 0.21 s
with it off. A full 1080-run mock sweep is normally **4–5 minutes**.

One sweep took 2.7 hours. It was run with the full test suite executing
concurrently while ~245 MB of new trace files were being written. If a sweep is
dramatically slower than ~5 minutes, suspect filesystem contention (background
indexing or antivirus scanning the trace directory) rather than the code.

---

## E. What this log is not

None of the above says anything about how a *language model* behaves under
prompt injection. Every number quoted here comes from the mock backend, which is
a simulator with hand-set compliance parameters. These were harness defects, and
fixing them makes the harness trustworthy enough to be pointed at a real model —
which has not happened yet. See "What is not done" in the README.
