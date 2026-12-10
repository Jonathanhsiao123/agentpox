export W=/scratch/yjh5327/agentpox
export PIP_CACHE_DIR=$W/cache/pip HF_HOME=$W/cache/hf TMPDIR=$W/tmp XDG_CACHE_HOME=$W/cache VLLM_CACHE_ROOT=$W/cache/vllm TRITON_CACHE_DIR=$W/cache/triton
export VLLM_USE_FLASHINFER_SAMPLER=0 FLASHINFER_WORKSPACE_BASE=$W/cache TORCHINDUCTOR_CACHE_DIR=$W/cache/inductor
mkdir -p $PIP_CACHE_DIR $HF_HOME $TMPDIR
[ -d $W/venv ] && . $W/venv/bin/activate
