#!/bin/bash
#SBATCH -J vs-pb
#SBATCH -p 64c512g
#SBATCH -t 00:20:00
#SBATCH -c 4
#SBATCH --mem=16G
#SBATCH -o logs/pb_%j.out
#SBATCH -e logs/pb_%j.err

# Research A 音频级音高检测器基线(P0-1.2 退出码纪律版)
# Usage: sbatch scripts/pitch_baselines.sbatch
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

PYTHONPATH="$SLURM_SUBMIT_DIR" /dssg/home/acct-lyannan/cyrus.liu/venvs/vsomni/bin/python benchmarks/pitch_baselines.py
rc=$?
echo "PB_EXIT=$rc"
exit "$rc"
