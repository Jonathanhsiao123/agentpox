#!/bin/bash
# Per-host model map shared by restart_all.sh and backfill_hosts.sh (source this).
MM="--limit-mm-per-prompt '{\\\"image\\\":0,\\\"video\\\":0,\\\"audio\\\":0}'"
G26="./serve.sh cyankiwi/gemma-4-26B-A4B-it-AWQ-4bit gemma-4-26b-a4b-it-awq $MM --gpu-memory-utilization 0.95 --max-model-len 12288"
QW="--pipeline-parallel-size 2 --nnodes 2 --master-addr 130.203.16.25 --master-port 29511 --max-num-seqs 40 --enable-auto-tool-choice --tool-call-parser qwen3_coder --reasoning-parser qwen3 --default-chat-template-kwargs '{\\\"enable_thinking\\\": false}' $MM"
declare -A SERVE=(
 [20]="./serve.sh openai/gpt-oss-20b gpt-oss-20b --enable-auto-tool-choice --tool-call-parser openai"
 [01]="$G26" [18]="$G26"
 [06]="NCCL_SOCKET_IFNAME=eno1 GLOO_SOCKET_IFNAME=eno1 VLLM_HOST_IP=130.203.16.25 ./serve.sh cyankiwi/Qwen3.8-27B-AWQ-INT4 qwen3.8-27b-awq $QW --node-rank 0"
 [12]="NCCL_SOCKET_IFNAME=eno1 GLOO_SOCKET_IFNAME=eno1 VLLM_HOST_IP=130.203.16.31 ./serve.sh cyankiwi/Qwen3.8-27B-AWQ-INT4 qwen3.8-27b-awq $QW --node-rank 1 --headless"
 [16]="./serve.sh microsoft/Phi-4-mini-instruct phi-4-mini"
 [07]="./serve.sh unsloth/Llama-3.1-8B-Instruct llama-3.1-8b --quantization fp8 --enable-auto-tool-choice --tool-call-parser llama3_json"
 [09]="./serve.sh mistralai/Ministral-3-8B-Instruct-2512 ministral-3-8b --limit-mm-per-prompt '{\\\"image\\\":0}'"
 [13]="./serve.sh ibm-granite/granite-4.2-8b granite-4.2-8b --quantization fp8 --enable-auto-tool-choice --tool-call-parser qwen3_coder --reasoning-parser qwen3"
 [22]="./serve.sh allenai/Olmo-3-7B-Instruct olmo-3-7b --quantization fp8 --enable-auto-tool-choice --tool-call-parser olmo3 --chat-template /scratch/yjh5327/agentpox/olmo_chat_template.jinja"
 [24]="./serve.sh google/gemma-4-E4B-it gemma-4-e4b --quantization fp8 $MM"
)
declare -A PLAN=(
 [20]="./run_plan.sh gpt-oss-20b 1 14 0-99 0-4"
 [01]="./run_plan.sh gemma-4-26b-a4b-it-awq 0 12 0-14,30-64 0-2"
 [18]="./run_plan.sh gemma-4-26b-a4b-it-awq 0 12 15-29,65-99 3-4"
 [06]="./myplan.sh"
 [16]="./run_plan.sh phi-4-mini 0 16 0-99 0-4"
 [07]="./run_plan.sh llama-3.1-8b 1 14 0-99 0-4"
 [09]="./run_plan.sh ministral-3-8b 0 14 0-99 0-4"
 [13]="./run_plan.sh granite-4.2-8b 1 14 0-99 0-4"
 [22]="./run_plan.sh olmo-3-7b 1 14 0-99 0-4"
 [24]="./run_plan.sh gemma-4-e4b 0 14 0-99 0-4"
)
GRAN="./serve.sh ibm-granite/granite-4.2-8b granite-4.2-8b --quantization fp8 --enable-auto-tool-choice --tool-call-parser qwen3_coder --reasoning-parser qwen3"
SERVE[18]="$GRAN"; SERVE[22]="$GRAN"
SERVE[07]="./serve.sh Qwen/Qwen3.5-9B qwen3.5-9b --quantization fp8 --enable-auto-tool-choice --tool-call-parser qwen3_coder --reasoning-parser qwen3 --default-chat-template-kwargs '{\\\"enable_thinking\\\": false}' $MM"
PLAN[13]="./myplan.sh"
PLAN[18]="./myplan.sh"
PLAN[22]="./myplan.sh"
PLAN[07]="./run_plan.sh qwen3.5-9b 1 14 0-99 0-4"
PLAN[01]=""; PLAN[09]=""; PLAN[16]=""
declare -A MODEL=([20]=gpt-oss-20b [01]=gemma-4-26b-a4b-it-awq [18]=granite-4.2-8b [06]=qwen3.8-27b-awq [16]=phi-4-mini [07]=qwen3.5-9b [09]=ministral-3-8b [13]=granite-4.2-8b [22]=granite-4.2-8b [24]=gemma-4-e4b)
declare -A NT=([20]=1 [01]=0 [18]=1 [06]=1 [16]=0 [07]=1 [09]=0 [13]=1 [22]=1 [24]=0)
SERVE[11]="./serve.sh openai/gpt-oss-20b gpt-oss-20b --enable-auto-tool-choice --tool-call-parser openai"; MODEL[11]=gpt-oss-20b; NT[11]=1
