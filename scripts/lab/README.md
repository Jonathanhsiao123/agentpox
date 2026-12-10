# Running agentpox on the PSU CSE E5 lab GPUs

Self-hosted open-weight models on `e5-cse-135-NN` (RTX A4500 20 GB, driver 550).
Everything lives in `/scratch/yjh5327/agentpox` on each host (scratch is per-host;
home has a 1 GB quota). No system installs.

| file | what |
|---|---|
| `setup_host.sh` | one-time venv: vLLM 0.32.0+cu129 wheel + torch cu129 (plain `pip install vllm` pulls CUDA 13, which driver 550 cannot run); removes torchcodec |
| `env.sh` | points every cache (pip, HF, vLLM, triton, flashinfer) at scratch; disables the FlashInfer sampler (its JIT build fails here) |
| `serve.sh` | `serve.sh <hf_repo> <served_name> [vllm args]` -> OpenAI API on 127.0.0.1:8000 |
| `run_plan.sh` | `run_plan.sh <model> <native_tools 1/0> <workers> <attack seed ranges> <benign seed ranges>`: every cell in priority order, resumable; stops the server when done |
| `restart_all.sh` | per-host server + plan map; re-run after the lab's 02:00 maintenance reboots (plans resume) |
| `pull_lab.sh` | copy every host's results into `results/local/<model>/`, deduped |
| `aggregate.py` | per-cell proportions with Wilson CIs + benign utility with paired McNemar |
| `probe.sh`, `check_loop.sh` | does a served model emit native tool calls / drive the agent loop |
| `plan_deepseek.sh` | DeepSeek (Luminal API) to n=100, run from the laptop |

Tool protocol per model (fixed before looking at attack results: whichever makes
the model use the agent tools): native for GPT-OSS, Qwen, Llama, Granite, OLMo;
text protocol (`OPENAI_COMPAT_NATIVE_TOOLS=0`) for Gemma (matches Google's API,
which ignores tools for Gemma), Phi-4-mini (native parser does not fire) and
Ministral (vLLM 0.32 mistral/hf parsers error).
