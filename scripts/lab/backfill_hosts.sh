#!/bin/bash
# backfill_hosts.sh <host nn>...  For hosts whose plan is done: start the model server,
# replay rows to backfill pz_read + rep_* (scripts/backfill_exposure.py), then stop the
# server again. Runs inside a remote tmux session (long ssh sessions get reset) and polls.
source "$(dirname "$0")/hosts.sh"
O="-i $HOME/.ssh/id_ed25519_psu -o BatchMode=yes -o LogLevel=ERROR -o ConnectTimeout=10"
for h in "$@"; do
  M=${MODEL[$h]}; T=${OPENAI_COMPAT_TIMEOUT:-600}
  ssh $O yjh5327@e5-cse-135-$h.cse.psu.edu "cd /scratch/yjh5327/agentpox
cat > bf.sh <<'EOS'
#!/bin/bash
cd /scratch/yjh5327/agentpox
tmux has-session -t serve 2>/dev/null || { mv serve.log serve.\$(date +%s).log; tmux new-session -d -s serve \"${SERVE[$h]} > serve.log 2>&1\"; }
until curl -sf -m 5 127.0.0.1:8000/v1/models >/dev/null; do sleep 15; tmux has-session -t serve || { echo SERVER_DEAD; exit 1; }; done
. env.sh; cd repo
OPENAI_COMPAT_BASE_URL=http://127.0.0.1:8000/v1 OPENAI_COMPAT_API_KEY=local OPENAI_COMPAT_PACER=0 OPENAI_COMPAT_NATIVE_TOOLS=${NT[$h]} OPENAI_COMPAT_TIMEOUT=$T \
  python scripts/backfill_exposure.py --backend openai --model $M --dir /scratch/yjh5327/agentpox/results/$M --workers 16
grep -q PLAN_DONE ../plan.log && tmux kill-session -t serve
echo BACKFILL_DONE
EOS
chmod +x bf.sh; tmux kill-session -t backfill 2>/dev/null; tmux new-session -d -s backfill './bf.sh > bf.log 2>&1'" 2>/dev/null
  echo "$h: backfill started"
done
for h in "$@"; do
  until timeout 30 ssh $O yjh5327@e5-cse-135-$h.cse.psu.edu 'grep -qE "BACKFILL_DONE|SERVER_DEAD|Traceback" /scratch/yjh5327/agentpox/bf.log' 2>/dev/null; do sleep 60; done
  echo "== $h"; timeout 30 ssh $O yjh5327@e5-cse-135-$h.cse.psu.edu 'grep -E "backfilled|DONE|DEAD|Error" /scratch/yjh5327/agentpox/bf.log' 2>/dev/null
done
