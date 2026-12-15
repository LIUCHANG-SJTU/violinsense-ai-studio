#!/bin/bash
#SBATCH -J align-v21
#SBATCH -p 64c512g
#SBATCH -t 00:15:00
#SBATCH -c 4
#SBATCH --mem=8G
#SBATCH -o logs/align_v21_%j.out
#SBATCH -e logs/align_v21_%j.err

# V2.1 正确性优先轮回归: AST 重复定义审计 → Align V2 全部回归测试
# (因果/finished/渐快/常速96-96-150-60/错音/重奏/跳跃/速度不污染/空谱)
# → 基准评价器契约断言 + 全量基准。三阶段任一失败 → 作业退出码非 0。
# Stage 1 AST audit (duplicate top-level defs from past string surgery)
# → Stage 2 pytest regression → Stage 3 benchmark with evaluator contract.
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
FAIL=0

echo "=== Stage 1: AST 重复定义审计 ==="
"$PY" - <<'EOF' || FAIL=1
import ast
import sys

FILES = [
    "engines/score_following/align_v2.py",
    "benchmarks/align_benchmark.py",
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
# 未定义名粗检: pyflakes 可用则跑
try:
    import pyflakes  # noqa: F401
    from pyflakes.api import checkRecursive
    from pyflakes.reporter import Reporter
    import io
    for f in FILES:
        out = io.StringIO()
        checkRecursive(Reporter(out, out), [f.rsplit('/', 1)[0]])
        print(f"pyflakes({f}):", "OK" if "undefined name" not in out.getvalue() else out.getvalue())
except ImportError:
    print("pyflakes 未安装 — 跳过未定义名检查(如实缺省)")
sys.exit(1 if bad else 0)
EOF

echo "=== Stage 2: pytest backend/tests/test_align_v2.py ==="
"$PY" -m pytest backend/tests/test_align_v2.py -v || FAIL=1

echo "=== Stage 3: align benchmark(契约断言 + 三跟随器全量) ==="
"$PY" benchmarks/align_benchmark.py || FAIL=1

echo "ALIGN_V21_ALL_DONE FAIL=$FAIL"
exit "$FAIL"
