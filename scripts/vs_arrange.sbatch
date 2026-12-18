#!/bin/bash
#SBATCH -J vs-arrange
#SBATCH -p 64c512g
#SBATCH -t 00:45:00
#SBATCH -c 4
#SBATCH --mem=16G
#SBATCH -o logs/vs_arrange_%j.out
#SBATCH -e logs/vs_arrange_%j.err

# [V1.0][R5][VS-Arrange] 多目标编配引擎自验作业: py_compile + 严格测试 +
# 基准(求解器对照/消融/Pareto) + 小 JSON 归档 benchmarks/results/vs_arrange/。
# 登录节点纪律: 一切 python 计算经 sbatch。
# [V1.0][R5][VS-Arrange] Multi-objective arrangement self-verification job:
# py_compile + strict tests + benchmark (solver comparison / ablations / Pareto)
# + small-JSON archival into benchmarks/results/vs_arrange/. Login-node
# discipline: every python run goes through sbatch.
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs benchmarks/results/vs_arrange

PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
FAIL=0
OUT_DIR="$PWD/vs_arrange_out_$SLURM_JOB_ID"

echo "=== Stage 1: py_compile(VS-Arrange 新文件) ==="
"$PY" -m py_compile \
    engines/arrange/__init__.py \
    engines/arrange/instruments.py \
    engines/arrange/arranger.py \
    engines/arrange/multi_objective.py \
    engines/arrange/export.py \
    backend/tests/test_vs_arrange.py \
    benchmarks/vs_arrange_benchmark.py || FAIL=1
echo "py_compile rc=$?"

echo "=== Stage 2: 严格测试 backend/tests/test_vs_arrange.py ==="
"$PY" -m pytest backend/tests/test_vs_arrange.py -q --tb=short || FAIL=1

echo "=== Stage 3: 既有 arrange 回归(向后兼容) backend/tests/test_arrange.py ==="
"$PY" -m pytest backend/tests/test_arrange.py -q --tb=short || FAIL=1

echo "=== Stage 4: 基准(求解器对照 + 消融 + Pareto) ==="
VIOLINSENSE_BENCH_OUT="$OUT_DIR" "$PY" benchmarks/vs_arrange_benchmark.py || FAIL=1

echo "=== Stage 5: 归档的小 JSON ==="
for f in benchmarks/results/vs_arrange/*.json; do
    echo "--- $f ($(wc -c < "$f") bytes)"
done

echo "=== 作业产物目录: $OUT_DIR ==="
ls -la "$OUT_DIR" 2>/dev/null

echo "=== vs_arrange done FAIL=$FAIL (job=$SLURM_JOB_ID) ==="
exit "$FAIL"
