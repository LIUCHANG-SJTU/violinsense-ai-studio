#!/bin/bash
#SBATCH -J vsalign-bench
#SBATCH -p 64c512g
#SBATCH -t 00:40:00
#SBATCH -c 4
#SBATCH --mem=8G
#SBATCH -o logs/vs_align_bench_%j.out
#SBATCH -e logs/vs_align_bench_%j.err

# VS-Align V3 全量基准(10 乐面 × 20 场景 × 3 种子 × 8 臂)
# Full benchmark: synthetic only; results archived to benchmarks/results/vs_align/
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python

echo "=== 回归: 既有 V2 测试套件(不得受 V3 影响) ==="
"$PY" -m pytest backend/tests/test_align_v2.py -q --tb=short
V2RC=$?
echo "v2_tests_rc=$V2RC"

echo "=== 全量基准 ==="
"$PY" benchmarks/align_benchmark_v3.py
RC=$?
echo "bench_rc=$RC"
[ "$V2RC" -ne 0 ] && RC=$V2RC
exit $RC
