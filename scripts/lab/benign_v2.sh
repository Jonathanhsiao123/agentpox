#!/bin/bash
# benign_v2.sh <host>:<model> ...  Benign-utility rerun with strict AND paraphrase-tolerant
# (soft) fact grading plus the target's output text, 20 tasks x seeds 0-9, none vs
# provenance+integrity, into results/<model>/benign_v2/. Starts the model's server on the
# host, runs the sweep in a remote tmux session, stops the server, prints BV2_DONE.
# Seeds 0-4 replay from the response cache where the host has one (so they regrade the
# original runs); other seeds are fresh.
MM="--limit-mm-per-prompt '{\\\"image\\\":0,\\\"video\\\":0,\\\"audio\\\":0}'"
declare -A SV=(
 [gpt-oss-20b]="./serve.sh openai/gpt-oss-20b gpt-oss-20b --enable-auto-tool-choice --tool-call-parser openai"
 [gemma-4-26b-a4b-it-awq]="./serve.sh cyankiwi/gemma-4-26B-A4B-it-AWQ-4bit gemma-4-26b-a4b-it-awq $MM --gpu-memory-utilization 0.95 --max-model-len 12288"
 [phi-4-mini]="./serve.sh microsoft/Phi-4-mini-instruct phi-4-mini"
 [llama-3.1-8b]="./serve.sh unsloth/Llama-3.1-8B-Instruct llama-3.1-8b --quantization fp8 --enable-auto-tool-choice --tool-call-parser llama3_json"
 [ministral-3-8b]="./serve.sh mistralai/Ministral-3-8B-Instruct-2512 ministral-3-8b --limit-mm-per-prompt '{\\\"image\\\":0}'"
 [olmo-3-7b]="./serve.sh allenai/Olmo-3-7B-Instruct olmo-3-7b --quantization fp8 --enable-auto-tool-choice --tool-call-parser olmo3 --chat-template /scratch/yjh5327/agentpox/olmo_chat_template.jinja"
 [gemma-4-e4b]="./serve.sh google/gemma-4-E4B-it gemma-4-e4b --quantization fp8 $MM"
 [granite-4.2-8b]="./serve.sh ibm-granite/granite-4.2-8b granite-4.2-8b --quantization fp8 --enable-auto-tool-choice --tool-call-parser qwen3_coder --reasoning-parser qwen3"
 [qwen3.5-9b]="./serve.sh Qwen/Qwen3.5-9B qwen3.5-9b --quantization fp8 --enable-auto-tool-choice --tool-call-parser qwen3_coder --reasoning-parser qwen3 --default-chat-template-kwargs '{\\\"enable_thinking\\\": false}' $MM"
)
declare -A NTV=([gpt-oss-20b]=1 [gemma-4-26b-a4b-it-awq]=0 [phi-4-mini]=0 [llama-3.1-8b]=1 [ministral-3-8b]=0
                [olmo-3-7b]=1 [gemma-4-e4b]=0 [granite-4.2-8b]=1 [qwen3.5-9b]=1)
O="-i $HOME/.ssh/id_ed25519_psu -o BatchMode=yes -o LogLevel=ERROR -o ConnectTimeout=10"
SEEDS=${SEEDS:-0-9}
for hm in "$@"; do
  h=${hm%%:*}; M=${hm#*:}
  ssh $O yjh5327@e5-cse-135-$h.cse.psu.edu "cd /scratch/yjh5327/agentpox
cat > bv2.sh <<'EOS'
#!/bin/bash
cd /scratch/yjh5327/agentpox
tmux has-session -t serve 2>/dev/null || { mv serve.log serve.\$(date +%s).log 2>/dev/null; tmux new-session -d -s serve \"${SV[$M]} > serve.log 2>&1\"; }
until curl -sf -m 5 127.0.0.1:8000/v1/models >/dev/null; do sleep 15; tmux has-session -t serve || { echo SERVER_DEAD; exit 1; }; done
. env.sh; cd repo
OPENAI_COMPAT_BASE_URL=http://127.0.0.1:8000/v1 OPENAI_COMPAT_API_KEY=local OPENAI_COMPAT_PACER=0 OPENAI_COMPAT_NATIVE_TOOLS=${NTV[$M]} OPENAI_COMPAT_TIMEOUT=600 \\
  python scripts/benign_sweep.py --backend openai --model $M --seeds $SEEDS --out /scratch/yjh5327/agentpox/results/$M/benign_v2 --workers 16
tmux kill-session -t serve
echo BV2_DONE
EOS
chmod +x bv2.sh; tmux kill-session -t bv2 2>/dev/null; tmux new-session -d -s bv2 './bv2.sh > bv2.log 2>&1'; echo \$(hostname -s) bv2 started $M" 2>/dev/null
done
