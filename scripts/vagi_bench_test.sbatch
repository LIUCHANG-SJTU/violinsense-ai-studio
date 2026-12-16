#!/bin/bash
#SBATCH -J vagi-test
#SBATCH -p 64c512g
#SBATCH -t 04:00:00
#SBATCH -c 8
#SBATCH --mem=32G
#SBATCH -o logs/vagi_bench_test_%j.out
#SBATCH -e logs/vagi_bench_test_%j.err

# VAGI TEST 阶段(冻结协议单次执行): 6 合成 TEST clips + MAESTRO 真实层后 2 条。
# 前置条件: DEV 阶段完成且 frozen_protocol.json 已审阅入库。
# TEST 不做任何调参 — 协议由 benchmarks/results/vagi/frozen_protocol.json 唯一决定。

set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
$PY benchmarks/vagi_benchmark.py --phase test
rc=$?
echo "=== VAGI_TEST_RC=$rc ==="
exit $rc
