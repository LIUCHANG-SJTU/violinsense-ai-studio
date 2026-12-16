#!/bin/bash
#SBATCH -J arrange-h
#SBATCH -p 64c512g
#SBATCH -t 00:10:00
#SBATCH -c 2
#SBATCH --mem=4G
#SBATCH -o logs/arrange_h_%j.out
#SBATCH -e logs/arrange_h_%j.err

# [V1.0][H] Arrange 智能编配自验作业: py_compile + 三方法基线对照 + 聚焦测试。
# 遵守登录节点纪律: 所有 python 计算一律经 sbatch(含快速诊断)。
# [V1.0][H] Arrange self-verification job: py_compile + 3-method baseline
# comparison + focused tests. Login-node discipline: every python run goes
# through sbatch, quick diagnostics included.
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
FAIL=0

echo "=== Stage H1: py_compile(新文件) ==="
"$PY" -m py_compile \
    engines/arrange/__init__.py \
    engines/arrange/instruments.py \
    engines/arrange/arranger.py \
    backend/app/api/arrange.py \
    backend/tests/test_arrange.py \
    benchmarks/arrange_baselines.py || FAIL=1
echo "py_compile rc=$?"

echo "=== Stage H2: 三方法基线对照(20 音样例 → arrange_baselines.json) ==="
"$PY" benchmarks/arrange_baselines.py || FAIL=1

echo "=== Stage H3: 聚焦测试 backend/tests/test_arrange.py ==="
"$PY" -m pytest backend/tests/test_arrange.py -q --tb=short || FAIL=1

echo "=== benchmarks/results/arrange_baselines.json ==="
cat benchmarks/results/arrange_baselines.json

echo "=== arrange_h done FAIL=$FAIL ==="
exit "$FAIL"
