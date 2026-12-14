#!/bin/bash
#SBATCH -J vs-vfy
#SBATCH -p 64c512g
#SBATCH -t 00:30:00
#SBATCH -c 4
#SBATCH --mem=8G
#SBATCH -o logs/vfy_%j.out
#SBATCH -e logs/vfy_%j.err

# 独立复核作业: 对已下载模型逐文件 SHA256 对照官方清单
# Standalone re-verification: per-file SHA256 vs official manifest.
# Usage: sbatch scripts/verify_downloaded_models.sbatch

set -euo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

V="${VSDL_VENV:-$HOME/venvs/vsdl}/bin/python"
INCOMING="${MODELS_INCOMING_DIR:-$HOME/violinsense/incoming}"

"$V" scripts/verify_model_download.py \
  --repo-id Qwen/Qwen2.5-Omni-7B-AWQ \
  --local-dir "$INCOMING/Qwen2.5-Omni-7B-AWQ" \
  --report "$INCOMING/verify_qwen_omni_7b_awq.json"

"$V" scripts/verify_model_download.py \
  --repo-id ACE-Step/Ace-Step1.5 \
  --local-dir "$INCOMING/Ace-Step1.5" \
  --report "$INCOMING/verify_ace_step_1_5.json"

echo "VERIFY_ALL_OK"
