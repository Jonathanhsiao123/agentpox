#!/bin/bash
# Restart every lab model server + plan after a reboot (plans resume from their result files).
O="-i $HOME/.ssh/id_ed25519_psu -o BatchMode=yes -o LogLevel=ERROR -o ConnectTimeout=10"
source "$(dirname "$0")/hosts.sh"
for h in ${@:-20 01 18 06 12 16 07 09 13 22 24}; do
  until timeout 15 ssh $O yjh5327@e5-cse-135-$h.cse.psu.edu true 2>/dev/null; do sleep 20; done
  ssh $O yjh5327@e5-cse-135-$h.cse.psu.edu "cd /scratch/yjh5327/agentpox; grep -q PLAN_DONE plan.log 2>/dev/null && { echo \$(hostname -s) already done; exit; }
    tmux has-session -t serve 2>/dev/null || { mv serve.log serve.\$(date +%s).log 2>/dev/null; tmux new-session -d -s serve \"${SERVE[$h]} > serve.log 2>&1\"; }
    if [ -n \"${PLAN[$h]}\" ]; then tmux has-session -t plan 2>/dev/null || { mv plan.log plan.\$(date +%s).log 2>/dev/null; tmux new-session -d -s plan \"${PLAN[$h]} > plan.log 2>&1\"; }; fi
    echo \$(hostname -s) restarted: \$(tmux ls | cut -d: -f1 | tr '\n' ' ')" 2>&1 | grep -v -e "^\s*\*" -e WARN -e "This session" -e upgraded -e "^$"
done
