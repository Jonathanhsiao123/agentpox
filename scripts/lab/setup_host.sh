#!/bin/bash
# one-time host setup, all under /scratch/yjh5327/agentpox (no system installs)
W=/scratch/yjh5327/agentpox; cd $W
mkdir -p repo && tar xzf agentpox_wt.tgz -C repo
. ./env.sh
python3.11 -m venv venv && . venv/bin/activate
pip install -q -U pip
pip install https://github.com/vllm-project/vllm/releases/download/v0.32.0/vllm-0.32.0+cu129-cp38-abi3-manylinux_2_28_x86_64.whl --extra-index-url https://download.pytorch.org/whl/cu129
pip uninstall -y torchcodec
pip install networkx pyyaml scipy matplotlib
python -c "import torch,vllm;print('SETUP_OK',torch.__version__,vllm.__version__,torch.cuda.is_available())"
