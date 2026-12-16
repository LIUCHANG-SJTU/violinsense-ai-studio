#!/bin/bash
#SBATCH -J vagi-preflight
#SBATCH -p 64c512g
#SBATCH -t 00:40:00
#SBATCH -c 4
#SBATCH --mem=16G
#SBATCH -o logs/vagi_preflight_%j.out
#SBATCH -e logs/vagi_preflight_%j.err

# VAGI 基准预检(>10min 作业强制 preflight 规则):
#   1) 单测复跑(26 个, 需全绿)
#   2) 基准脚本端到端连通性冒烟: 1 条 DEV clip + 跳过真实数据层下载
#      (VAGI_DEV_CLIPS=1 VAGI_SKIP_REAL=1 — 冒烟专用, 不进正式协议)
#   3) BP/Transkun 真实推理连通(冒烟含完整引擎路径)

set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
FAIL=0

echo "=== 1. 语法检查 ==="
$PY -m py_compile engines/transcribe/vagi.py backend/tests/test_vagi.py \
  benchmarks/vagi_benchmark.py || FAIL=1

echo "=== 2. VAGI 单测(需 26/26) ==="
$PY -m pytest backend/tests/test_vagi.py -q --tb=short || FAIL=1

echo "=== 3. 基准冒烟(1 DEV clip, 无真实数据层) ==="
export VAGI_DEV_CLIPS=1
export VAGI_SKIP_REAL=1
$PY benchmarks/vagi_benchmark.py --phase dev || FAIL=1

echo "=== PREFLIGHT_RC=$FAIL ==="
exit $FAIL
