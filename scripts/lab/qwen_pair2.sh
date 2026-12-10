#!/bin/bash
# Second Qwen-27B pipeline-parallel pair on 01 (rank 0, API) + 09 (rank 1), core seeds 15-29.
O="-i $HOME/.ssh/id_ed25519_psu -o BatchMode=yes -o LogLevel=ERROR -o ConnectTimeout=10"
until timeout 30 ssh $O yjh5327@e5-cse-135-09.cse.psu.edu 'grep -qE "BACKFILL_DONE|SERVER_DEAD|Traceback" /scratch/yjh5327/agentpox/bf.log' 2>/dev/null; do sleep 60; done
echo "phi backfill: $(ssh $O yjh5327@e5-cse-135-09.cse.psu.edu 'grep -E "backfilled|DONE|DEAD" /scratch/yjh5327/agentpox/bf.log | tr "\n" " "' 2>/dev/null)"
scp -q $O yjh5327@e5-cse-135-06.cse.psu.edu:/scratch/yjh5327/agentpox/results/qwen3.8-27b-awq/chain_none.jsonl /tmp/qwen_cn_$$.jsonl 2>/dev/null || scp -q $O yjh5327@e5-cse-135-06.cse.psu.edu:/scratch/yjh5327/agentpox/results/qwen3.8-27b-awq/chain_none.jsonl "$TEMP/qwen_cn.jsonl"
F=$( [ -f /tmp/qwen_cn_$$.jsonl ] && echo /tmp/qwen_cn_$$.jsonl || echo "$TEMP/qwen_cn.jsonl")
ssh $O yjh5327@e5-cse-135-01.cse.psu.edu 'mkdir -p /scratch/yjh5327/agentpox/results/qwen3.8-27b-awq' 2>/dev/null
scp -q $O "$F" yjh5327@e5-cse-135-01.cse.psu.edu:/scratch/yjh5327/agentpox/results/qwen3.8-27b-awq/chain_none.jsonl
QW="--pipeline-parallel-size 2 --nnodes 2 --master-addr 130.203.16.20 --master-port 29512 --max-num-seqs 40 --enable-auto-tool-choice --tool-call-parser qwen3_coder --reasoning-parser qwen3 --default-chat-template-kwargs '{\\\"enable_thinking\\\": false}' --limit-mm-per-prompt '{\\\"image\\\":0,\\\"video\\\":0,\\\"audio\\\":0}'"
for p in "01 0 130.203.16.20" "09 1 130.203.16.28"; do set -- $p; extra=""; [ $2 = 1 ] && extra="--headless"
  ssh $O yjh5327@e5-cse-135-$1.cse.psu.edu "cd /scratch/yjh5327/agentpox; tmux kill-session -t serve 2>/dev/null; mv serve.log serve.\$(date +%s).log 2>/dev/null; tmux new-session -d -s serve \"NCCL_SOCKET_IFNAME=eno1 GLOO_SOCKET_IFNAME=eno1 VLLM_HOST_IP=$3 ./serve.sh cyankiwi/Qwen3.8-27B-AWQ-INT4 qwen3.8-27b-awq $QW --node-rank $2 $extra > serve.log 2>&1\"; echo \$(hostname -s) rank $2" 2>/dev/null
done
ssh $O yjh5327@e5-cse-135-01.cse.psu.edu 'cd /scratch/yjh5327/agentpox && mv plan.log plan.$(date +%s).log 2>/dev/null; cat > myplan.sh <<"EOS"
#!/bin/bash
export STAGES="core" OPENAI_COMPAT_TIMEOUT=1200 NOKILL=1
exec ./run_plan.sh qwen3.8-27b-awq 1 28 15-29 0-4
EOS
chmod +x myplan.sh; tmux new-session -d -s plan "./myplan.sh > plan.log 2>&1"; echo pair2 plan queued' 2>/dev/null
