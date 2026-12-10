#!/bin/bash
# usage: serve.sh <hf_repo> <served_name> [extra vllm args...]  -> OpenAI API on 127.0.0.1:8000
. /scratch/yjh5327/agentpox/env.sh
REPO=$1; NAME=$2; shift 2
exec vllm serve "$REPO" --served-model-name "$NAME" --host 127.0.0.1 --port 8000 \
  --max-model-len 16384 --gpu-memory-utilization 0.90 --max-num-seqs 16 "$@"
