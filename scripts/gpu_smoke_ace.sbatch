#!/bin/bash
#SBATCH -J vs-ace
#SBATCH -p a100
#SBATCH --gres=gpu:NVlink_A100_40GB:1
#SBATCH -t 01:30:00
#SBATCH -c 8
#SBATCH --mem=48G
#SBATCH -o logs/ace_%j.out
#SBATCH -e logs/ace_%j.err

# ACE-Step 1.5 独立 GPU 冒烟(V0.5 拆分版, 专用环境 vsace, py3.11)
# Usage: sbatch scripts/gpu_smoke_ace.sbatch

set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs runs

export PYTHONPATH="$HOME/violinsense/external/extracted/ACE-Step-1.5-main/ACE-Step-1.5-main"
export ACE_STEP_MODEL_PATH="$HOME/violinsense/incoming/Ace-Step1.5"
export SMOKE_OUT_DIR="$SLURM_SUBMIT_DIR/runs/ace_smoke_$(date +%H%M)"
export HF_HUB_OFFLINE=1
export TRANSFORMERS_OFFLINE=1
export TOKENIZERS_PARALLELISM=false
PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsace/bin/python

"$PY" scripts/smoke_ace_step.py
rc=$?
echo "ACE_JOB_EXIT=$rc"
exit "$rc"
