#!/bin/bash
#SBATCH -J vsalign-smoke
#SBATCH -p 64c512g
#SBATCH -t 00:15:00
#SBATCH -c 4
#SBATCH --mem=8G
#SBATCH -o logs/vs_align_smoke_%j.out
#SBATCH -e logs/vs_align_smoke_%j.err

# VS-Align V3 最小冒烟: AST 重复定义审计 + pyflakes + 严格测试套件
# Smoke job: static checks + strict test suite for align_v3 (tiny data)
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
FAIL=0

echo "=== Stage 1: AST 重复定义审计 (v3 files) ==="
"$PY" - <<'PYEOF' || FAIL=1
import ast
import sys

FILES = [
    "engines/score_following/align_v3.py",
    "benchmarks/align_benchmark_v3.py",
    "backend/tests/test_align_v3.py",
]
rc = 0
for f in FILES:
    try:
        tree = ast.parse(open(f).read(), f)
    except FileNotFoundError:
        print(f"AST_MISSING {f}")
        rc = 1
        continue
    except SyntaxError as e:
        print(f"AST_SYNTAX {f}: {e}")
        rc = 1
        continue
    names = [node.name for node in ast.walk(tree)
             if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                                  ast.ClassDef))]
    dup = {x for x in names if names.count(x) > 1}
    if dup:
        print(f"AST_DUP {f}: {sorted(dup)}")
        rc = 1
    else:
        print(f"AST_OK {f} ({len(names)} defs)")
sys.exit(rc)
PYEOF

echo "=== Stage 2: pytest backend/tests/test_align_v3.py ==="
"$PY" -m pytest backend/tests/test_align_v3.py -q --tb=short
PRC=$?
echo "pytest_rc=$PRC"
[ "$PRC" -ne 0 ] && FAIL=1

echo "=== Stage 3: benchmark end-to-end (私有输出目录) ==="
export VIOLINSENSE_BENCH_OUT=/tmp/vs_align_smoke_$SLURM_JOB_ID
"$PY" benchmarks/align_benchmark_v3.py 2>&1 | tail -40
BRC=${PIPESTATUS[0]}
echo "bench_rc=$BRC"
[ "$BRC" -ne 0 ] && FAIL=1

echo "=== SMOKE RESULT: FAIL=$FAIL ==="
exit $FAIL
