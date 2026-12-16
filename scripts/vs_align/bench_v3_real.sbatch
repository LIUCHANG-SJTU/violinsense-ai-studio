#!/bin/bash
#SBATCH -J vsalign-real
#SBATCH -p 64c512g
#SBATCH -t 00:20:00
#SBATCH -c 4
#SBATCH --mem=8G
#SBATCH -o logs/vs_align_real_%j.out
#SBATCH -e logs/vs_align_real_%j.err

# 实验 B: Matchmaker valid 子集真实数据基准(真实演奏 MIDI + .match 对齐真值)
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python

"$PY" benchmarks/align_benchmark_v3_real.py
RC=$?
echo "real_bench_rc=$RC"
exit $RC
