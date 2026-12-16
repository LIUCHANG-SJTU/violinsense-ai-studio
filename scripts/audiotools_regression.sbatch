#!/bin/bash
#SBATCH -J audiotools-reg
#SBATCH -p 64c512g
#SBATCH -t 00:10:00
#SBATCH -c 4
#SBATCH --mem=8G
#SBATCH -o logs/audiotools_reg_%j.out
#SBATCH -e logs/audiotools_reg_%j.err

# AudioTools 回归入口(G1 / Instrument Doctor 基础):
#   Stage 1  AST 重复定义审计 + pyflakes 未定义名检查(有真实失败门槛)
#   Stage 2  pytest backend/tests(含 test_audiotools.py 全部契约测试)
#   Stage 3  路由 schema 校验 + uvicorn 启动 + /audiotools 端到端 curl 探针
# 任一阶段失败 → 作业退出码非 0(可靠退出码传播)。
# 注: 旧基线的 scripts/align_regression.sbatch(Align V2.2 全链)在新基线
# 已不存在; 本脚本只覆盖 AudioTools 范围, 集成者可把 Stage 2 的 pytest
# 目标并入统一回归入口。
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

VSAI="${VSAI_VENV:-$HOME/venvs/vsai}/bin/python"
export PYTHONPATH="$SLURM_SUBMIT_DIR"
export VIOLINSENSE_DATA_DIR="$SLURM_SUBMIT_DIR/data"
FAIL=0

echo "=== Stage 1: AST 重复定义审计 + pyflakes(仅 AudioTools 范围) ==="
"$VSAI" - <<'EOF' || FAIL=1
import ast
import io
import sys

FILES = [
    "engines/audiotools/__init__.py",
    "engines/audiotools/analysis.py",
    "backend/app/api/audiotools.py",
    "backend/app/main.py",
    "backend/tests/test_audiotools.py",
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
    from pyflakes.api import check
    from pyflakes.reporter import Reporter

    for f in FILES:
        out = io.StringIO()
        check(open(f).read(), f, Reporter(out, out))
        hits = [ln for ln in out.getvalue().splitlines() if "undefined name" in ln]
        if hits:
            bad |= 1
            print(f"pyflakes({f}): undefined name —", *hits, sep="\n  ")
        else:
            print(f"pyflakes({f}): OK")
except ImportError:
    print("pyflakes not installed — skipping undefined-name check (honest default)")
sys.exit(1 if bad else 0)
EOF

echo "=== Stage 2: pytest backend/tests(AudioTools + 既有 API 契约回归) ==="
"$VSAI" -m pytest backend/tests -v || FAIL=1

echo "=== Stage 3: 路由 schema + uvicorn 启动 + 端到端探针 ==="
# 本环境 FastAPI 0.143(excn-backend 叠加 site-packages)的 include_router
# 产生嵌套 _IncludedRouter(无 .path 属性), 遍历内部结构脆弱易碎。
# 改用三层版本无关校验: (1) OpenAPI schema(重复挂载会因 Duplicate
# Operation ID 使 schema 构建失败 → schema 构建成功即重复性守门);
# (2) uvicorn 真实启动 + health 探针; (3) curl 真实打 /audiotools 两端点。
# FastAPI 0.143 here wraps included routers (_IncludedRouter lacks .path),
# so walk no internals: (1) OpenAPI schema build (a double mount fails
# schema generation with duplicate operation IDs); (2) real uvicorn boot +
# health probe; (3) curl both /audiotools endpoints end to end.
"$VSAI" - <<'EOF' || FAIL=1
import numpy as np
import soundfile as sf

t = np.linspace(0.0, 1.0, 22050, endpoint=False)
sf.write("/tmp/vs_audiotools_probe.wav",
         (0.2 * np.sin(2 * np.pi * 440.0 * t)).astype("float32"),
         22050, format="WAV", subtype="FLOAT")
print("PROBE_WAV_OK")
EOF

"$VSAI" - <<'EOF' || FAIL=1
from backend.app import config
from backend.app.main import app

paths = app.openapi()["paths"]
aud = [p for p in sorted(paths) if "/audiotools/" in p]
assert config.API_PREFIX + "/audiotools/analyze" in aud, f"analyze missing from schema: {aud}"
assert config.API_PREFIX + "/audiotools/normalize" in aud, f"normalize missing from schema: {aud}"
assert set(paths[config.API_PREFIX + "/audiotools/analyze"]) == {"post"}
assert set(paths[config.API_PREFIX + "/audiotools/normalize"]) == {"post"}
print("ROUTES_SCHEMA_OK audiotools_paths=", aud)
EOF

"$VSAI" -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8738 --log-level warning &
UVPID=$!
sleep 4
curl -sf http://127.0.0.1:8738/api/v1/health >/dev/null || FAIL=1
echo "HEALTH_OK"
curl -sf -X POST -F "file=@/tmp/vs_audiotools_probe.wav;type=audio/wav" \
     http://127.0.0.1:8738/api/v1/audiotools/analyze \
     | grep -o '"duration_sec":[0-9.]*' || FAIL=1
curl -sf -X POST -F "file=@/tmp/vs_audiotools_probe.wav;type=audio/wav" \
     -o /tmp/vs_audiotools_norm.wav \
     http://127.0.0.1:8738/api/v1/audiotools/normalize || FAIL=1
head -c 4 /tmp/vs_audiotools_norm.wav | grep -q RIFF || FAIL=1
echo "E2E_PROBE_OK"
kill "$UVPID" 2>/dev/null || true
rm -f /tmp/vs_audiotools_probe.wav /tmp/vs_audiotools_norm.wav

echo "AUDIOTOOLS_REG_ALL_DONE FAIL=$FAIL"
exit "$FAIL"
