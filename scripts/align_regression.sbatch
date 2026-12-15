#!/bin/bash
#SBATCH -J align-reg
#SBATCH -p 64c512g
#SBATCH -t 00:20:00
#SBATCH -c 4
#SBATCH --mem=8G
#SBATCH -o logs/align_reg_%j.out
#SBATCH -e logs/align_reg_%j.err

# Align 统一回归入口(V2.2 轮):
#   Stage 1  AST 重复定义审计 + pyflakes 未定义名检查(有真实失败门槛)
#   Stage 2  pytest 全部 Align 回归(V2.1 + V2.2 行为锁定, Task 2 边界)
#   Stage 3  Benchmark V1.2(对照回归 — Task 2 修正不得破坏 V2.1 已有结果)
#   Stage 4  Benchmark V2(多乐面族 × 13 场景 × 7 臂, 曲目级划分)
# 任一阶段失败 → 作业退出码非 0(可靠退出码传播)。
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
FAIL=0

echo "=== Stage 1: AST 重复定义审计 + pyflakes ==="
"$PY" - <<'EOF' || FAIL=1
import ast
import glob
import io
import sys

FILES = [
    "engines/score_following/align_v2.py",
    "engines/score_following/align_v22.py",
    "engines/score_following/greedy_v04c.py",
    "benchmarks/align_benchmark_v2.py",
    "backend/tests/test_align_v2.py",
]
bad = 0
for f in FILES:
    tree = ast.parse(open(f).read(), f)
    names = [n.name for n in tree.body
             if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
    dup = sorted({x for x in names if names.count(x) > 1})
    print(f"{f}: {'DUP ' + str(dup) if dup else 'clean'}")
    bad |= bool(dup)
try:
    from pyflakes.api import checkRecursive
    from pyflakes.reporter import Reporter

    for f in FILES:
        out = io.StringIO()
        checkRecursive(Reporter(out, out), [f.rsplit('/', 1)[0]])
        hits = [ln for ln in out.getvalue().splitlines() if "undefined name" in ln]
        if hits:
            bad |= 1
            print(f"pyflakes({f}): 未定义名 —", *hits, sep="\n  ")
        else:
            print(f"pyflakes({f}): OK")
except ImportError:
    print("pyflakes 未安装 — 跳过未定义名检查(如实缺省)")
sys.exit(1 if bad else 0)
EOF

echo "=== Stage 2: pytest Align 回归 ==="
"$PY" -m pytest backend/tests/test_align_v2.py -v || FAIL=1

echo "=== Stage 3: Benchmark V1.2 对照回归 ==="
"$PY" benchmarks/align_benchmark.py || FAIL=1

echo "=== Stage 4: Benchmark V2(多乐面统一评测) ==="
"$PY" benchmarks/align_benchmark_v2.py || FAIL=1

echo "ALIGN_REG_ALL_DONE FAIL=$FAIL"
exit "$FAIL"
