#!/bin/bash
#SBATCH -J vs-omnichk
#SBATCH -p 64c512g
#SBATCH -t 00:15:00
#SBATCH -c 4
#SBATCH --mem=16G
#SBATCH -o logs/omnichk_%j.out
#SBATCH -e logs/omnichk_%j.err

# vsomni Qwen 预验证(P0-3 修复版): 独立脚本 + 真实退出码传播。
# Usage: sbatch scripts/preflight_vsomni.sbatch
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 TOKENIZERS_PARALLELISM=false
/dssg/home/acct-lyannan/cyrus.liu/venvs/vsomni/bin/python scripts/preflight_vsomni.py
rc=$?
echo "VSOMNI_CHK_EXIT=$rc"
exit "$rc"
