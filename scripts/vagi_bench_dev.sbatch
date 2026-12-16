#!/bin/bash
#SBATCH -J vagi-dev
#SBATCH -p 64c512g
#SBATCH -t 04:00:00
#SBATCH -c 8
#SBATCH --mem=32G
#SBATCH -o logs/vagi_bench_dev_%j.out
#SBATCH -e logs/vagi_bench_dev_%j.err

# VAGI DEV 阶段(正式协议): 6 合成 DEV clips + MAESTRO 真实层(尽力而为)
# 全部调参(BP 阈值网格 / simple τ / VAGI 权重网格)只看 DEV; 冻结协议落盘
# benchmarks/results/vagi/frozen_protocol.json。
# 前置条件: preflight 作业全绿(>10min 作业 preflight 规则)。

set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
$PY benchmarks/vagi_benchmark.py --phase dev
rc=$?
echo "=== VAGI_DEV_RC=$rc ==="
exit $rc
