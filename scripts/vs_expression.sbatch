#!/bin/bash
#SBATCH -J vs-expr
#SBATCH -p 64c512g
#SBATCH -t 00:40:00
#SBATCH -c 4
#SBATCH --mem=16G
#SBATCH -o logs/vs_expr_%j.out
#SBATCH -e logs/vs_expr_%j.err

# VS-Expression (Agent S, R5): 严格测试 + 基准(SR-1 冒烟优先纪律)。
# Usage:
#   sbatch scripts/vs_expression.sbatch smoke   # 端到端小样本冒烟(先跑这个)
#   sbatch scripts/vs_expression.sbatch full    # 完整基准 + 真实数据层
# 退出码纪律: 任一层失败 → 非零退出, 不静默。
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
MODE="${1:-smoke}"
export VIOLINSENSE_VIBRATO_DATA="${VIOLINSENSE_VIBRATO_DATA:-/dssg/home/acct-lyannan/cyrus.liu/violinsense/data_public/vibrato/extracted/Vibrato Dataset}"
echo "MODE=$MODE JOB=$SLURM_JOB_ID DATA=$VIOLINSENSE_VIBRATO_DATA"

# Step 1: syntax gate (cheap, catches import-time errors before anything else).
# 第 1 步: 语法门(廉价, 先拦住导入期错误)。
PYTHONPATH="$SLURM_SUBMIT_DIR" "$PY" -m py_compile \
    engines/expression/vs_expression.py \
    benchmarks/vs_expression_benchmark.py \
    backend/tests/test_vs_expression.py
rc=$?
if [ "$rc" -ne 0 ]; then echo "VSEXPR_SYNTAX_FAIL=$rc"; exit "$rc"; fi

# Step 2: strict unit tests (pytest; honest failures are failures).
# 第 2 步: 严格单元测试(pytest; 失败如实失败)。
PYTHONPATH="$SLURM_SUBMIT_DIR" "$PY" -m pytest backend/tests/test_vs_expression.py -q 2>&1 | tail -25
tarc=${PIPESTATUS[0]}
echo "VSEXPR_TESTS_EXIT=$tarc"
if [ "$tarc" -ne 0 ]; then exit "$tarc"; fi

# Step 3: benchmark (smoke grid or full grid + real-data layer).
# 第 3 步: 基准(冒烟网格或完整网格 + 真实数据层)。
if [ "$MODE" = "smoke" ]; then
    PYTHONPATH="$SLURM_SUBMIT_DIR" "$PY" benchmarks/vs_expression_benchmark.py --smoke
else
    PYTHONPATH="$SLURM_SUBMIT_DIR" "$PY" benchmarks/vs_expression_benchmark.py
fi
brc=$?
echo "VSEXPR_BENCH_EXIT=$brc"
exit "$brc"
