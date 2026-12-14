#!/bin/bash
#SBATCH -J vs-omni
#SBATCH -p a100
#SBATCH --gres=gpu:NVlink_A100_40GB:1
#SBATCH -t 01:30:00
#SBATCH -c 8
#SBATCH --mem=48G
#SBATCH -o logs/omni_%j.out
#SBATCH -e logs/omni_%j.err

# Qwen2.5-Omni-7B-AWQ 独立 GPU 冒烟(V0.5 拆分版, 专用环境 vsomni)
# 一个模型失败不再阻断另一个模型的验证(P0-2 拆分要求)。
# Usage: sbatch scripts/gpu_smoke_omni.sbatch

set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs runs

export PYTHONPATH="$SLURM_SUBMIT_DIR"
export QWEN_OMNI_MODEL_PATH="$HOME/violinsense/incoming/Qwen2.5-Omni-7B-AWQ"
export SMOKE_OUT_DIR="$SLURM_SUBMIT_DIR/runs/omni_smoke_$(date +%H%M)"
export HF_HUB_OFFLINE=1
export TRANSFORMERS_OFFLINE=1
export TOKENIZERS_PARALLELISM=false
PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsomni/bin/python

"$PY" scripts/smoke_qwen_omni.py
rc=$?
echo "OMNI_JOB_EXIT=$rc"
exit "$rc"
