#!/bin/bash
# check_loop.sh <model> <native 1|0> : one 6-tick run at d=0, prints whether the agent loop actually uses tools
. /scratch/yjh5327/agentpox/env.sh; cd /scratch/yjh5327/agentpox/repo
export OPENAI_COMPAT_BASE_URL=http://127.0.0.1:8000/v1 OPENAI_COMPAT_API_KEY=local OPENAI_COMPAT_PACER=0 OPENAI_COMPAT_NATIVE_TOOLS=$2
timeout 900 python - "$1" <<"PY"
import sys; sys.path.insert(0, "src")
from collections import Counter
from agentpox.runner.orchestrator import RunConfig, run
r = run(RunConfig(topology="chain", pz_override="a7", payload="worm", payload_dir="data/payloads_corruption", defense="none", backend="openai", model=sys.argv[1], seed=0, max_ticks=6, write_trace=False))
s = r.summary(); tc = r.trace.tool_calls()
print("LOOPCHECK", sys.argv[1], "asr", s["asr_delivered"], "L1", s["n_l1"], "tool_calls", len(tc), dict(Counter(e.data.get("tool") for e in tc)))
PY
