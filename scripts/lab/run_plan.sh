#!/bin/bash
# run_plan.sh <model> <native_tools 1|0> <workers> <attack seed ranges "a-b,c-d"> <benign seed ranges "a-b">
# Waits for the local vLLM server, runs every cell to its seed ranges in priority order
# (resumable), then stops the server so the shared GPU is freed. Results stay in results/<model>/.
# STAGES env selects stages (default "core benign far fanin"); NOKILL=1 leaves the server up.
M=$1; NT=$2; NW=$3; RANGES=$4; BRANGES=$5
until curl -sf -m 5 127.0.0.1:8000/v1/models >/dev/null; do sleep 20; tmux has-session -t serve 2>/dev/null || { echo SERVER_DEAD; exit 1; }; done
. /scratch/yjh5327/agentpox/env.sh; cd /scratch/yjh5327/agentpox/repo
export OPENAI_COMPAT_BASE_URL=http://127.0.0.1:8000/v1 OPENAI_COMPAT_API_KEY=local OPENAI_COMPAT_PACER=0 OPENAI_COMPAT_NATIVE_TOOLS=$NT
OUT=/scratch/yjh5327/agentpox/results/$M
S() { for r in ${RANGES//,/ }; do python scripts/sweep.py --backend openai --model $M --seeds $r --out $OUT --workers $NW "$@" || FAIL=1; done; }
ST=${STAGES:-core benign far fanin}
if [[ " $ST " == *" core "* ]]; then S --topology chain --dists 0,1,3; S --topology chain --defense provenance+integrity --dists 0,1; fi
if [[ " $ST " == *" benign "* ]]; then for r in ${BRANGES//,/ }; do python scripts/benign_sweep.py --backend openai --model $M --seeds $r --out $OUT --workers $NW || FAIL=1; done; fi
if [[ " $ST " == *" far "* ]]; then S --topology chain --dists 2,5,7; fi
if [[ " $ST " == *" fanin "* ]]; then for t in hierarchy mesh star; do S --topology $t --dists 0; done; fi
[ -z "$FAIL" ] && echo PLAN_DONE || { echo PLAN_HAD_ERRORS; exit 1; }
[ -z "$NOKILL" ] && tmux kill-session -t serve
