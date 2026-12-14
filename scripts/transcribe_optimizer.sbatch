#!/bin/bash
#SBATCH -J vs-txo
#SBATCH -p 64c512g
#SBATCH -t 00:20:00
#SBATCH -c 4
#SBATCH --mem=16G
#SBATCH -o logs/txo_%j.out
#SBATCH -e logs/txo_%j.err

# ViolinSense-Transcribe 对照实验(V1.2 协议)
# 退出码纪律: tee 全量落盘(stdout+stderr 分离保留), PIPESTATUS[0] 真实传播。
# Usage: sbatch scripts/transcribe_optimizer.sbatch
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs benchmarks/results/transcribe_optimizer

export PYTHONPATH="$SLURM_SUBMIT_DIR" PYTHONUNBUFFERED=1 OMP_NUM_THREADS=4
/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python -u benchmarks/transcribe_optimizer.py \
  2> logs/txo_stderr_$SLURM_JOB_ID.txt | tee logs/txo_stdout_$SLURM_JOB_ID.txt
rc=${PIPESTATUS[0]}
echo "TXO_PROGRAM_EXIT=$rc"
exit "$rc"
