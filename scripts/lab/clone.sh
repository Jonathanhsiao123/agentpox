#!/bin/bash
# clone.sh <src_nn> <dst_nn> <hf_model_dir_glob>  -- copy venv+repo+scripts+one model's weights over the lab LAN
SRC=$1; DST=$2; MODEL=$3
eval $(ssh-agent -s) >/dev/null; ssh-add -q ~/.ssh/id_ed25519_psu
ssh -A -o ServerAliveInterval=30 -o BatchMode=yes -o LogLevel=ERROR yjh5327@e5-cse-135-$SRC.cse.psu.edu "
  ssh -o BatchMode=yes -o LogLevel=ERROR -o StrictHostKeyChecking=accept-new e5-cse-135-$DST 'mkdir -p /scratch/yjh5327/agentpox && chmod 700 /scratch/yjh5327/agentpox'
  cd /scratch/yjh5327/agentpox && tar cf - venv repo env.sh serve.sh run_sweeps.sh cache/hf 2>/dev/null | ssh -o ServerAliveInterval=30 -o BatchMode=yes -o LogLevel=ERROR e5-cse-135-$DST 'cd /scratch/yjh5327/agentpox && tar xf - && du -sh . && hostname -s'
" 2>&1 | grep -v -e WARN -e "This session" -e upgraded
ssh-agent -k >/dev/null
