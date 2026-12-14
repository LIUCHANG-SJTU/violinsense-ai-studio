#!/bin/bash
#SBATCH -J vs-gpu
#SBATCH -p a100
#SBATCH --gres=gpu:NVlink_A100_40GB:1
#SBATCH -t 02:30:00
#SBATCH -c 8
#SBATCH --mem=64G
#SBATCH -o logs/gpu_%j.out
#SBATCH -e logs/gpu_%j.err

# P0 双基模真实 GPU 冒烟 (Qwen2.5-Omni + ACE-Step), 全部真实推理, 零伪造。
# Usage: sbatch scripts/gpu_smoke_models.sbatch  (from violinsense-v04-clean)

set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs runs

export PYTHONPATH="$SLURM_SUBMIT_DIR:$HOME/violinsense/external/extracted/ACE-Step-1.5-main/ACE-Step-1.5-main"
export QWEN_OMNI_MODEL_PATH="$HOME/violinsense/incoming/Qwen2.5-Omni-7B-AWQ"
export ACE_STEP_MODEL_PATH="$HOME/violinsense/incoming/Ace-Step1.5"
export HF_HUB_OFFLINE=1
export TRANSFORMERS_OFFLINE=1
export TOKENIZERS_PARALLELISM=false
PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsomni/bin/python

echo "== [1/2] Qwen2.5-Omni-7B-AWQ =="
"$PY" scripts/smoke_qwen_omni.py || echo "OMNI_FAILED (continue to ACE)"

echo "== [2/2] ACE-Step 1.5 =="
"$PY" scripts/smoke_ace_step.py || echo "ACE_FAILED"

echo "GPU_SMOKE_JOB_DONE"
