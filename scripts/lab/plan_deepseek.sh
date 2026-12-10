#!/bin/bash
# DeepSeek (Luminal API) to n=100, highest-value cells first. Resumable: rerun to continue.
cd /c/Users/yunin/Downloads/Multi_agent_research
M=deepseek-ai/DeepSeek-V4.1-Flash; W=${W:-20}; S="python scripts/sweep.py --backend luminal --model $M --seeds 0-99 --out results/distance --workers $W"
$S --topology chain --dists 3
$S --topology chain --defense provenance+integrity --dists 0,1
$S --topology chain --dists 1,2
$S --topology star --dists 0
$S --topology mesh --dists 0
python scripts/benign_sweep.py --backend luminal --model $M --seeds 0-4 --out results/distance --workers $W
$S --topology hierarchy --dists 0
$S --topology chain --dists 0,5,7
echo PLAN_DONE
