#!/bin/bash
#SBATCH -J vs-acad-e2e
#SBATCH -p 64c512g
#SBATCH -t 00:20:00
#SBATCH -c 4
#SBATCH --mem=8G
#SBATCH -o logs/academy_e2e_%j.out
#SBATCH -e logs/academy_e2e_%j.err

# Agent AA 浏览器冒烟: 每次验收强制构建当前源码 → loopback uvicorn(后端直接
# 服务 SPA, 同源相对 API) → Playwright chromium 真实渲染/交互:
#   /exam  录入6项→保存报告→诚实标注+趋势空态;
#   /performance 面板渲染+无测量提示; API 建计划(带测量)→任务证据→导出MD
#   →保存报告→趋势真实数据点。
# Agent AA browser smoke: fresh build each run → loopback uvicorn (backend
# serves the SPA, same-origin relative API) → Playwright chromium real
# render/interaction (see web/tests/e2e/academy.mjs). Loopback only.
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs
PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
NPM="$HOME/.local/node/bin/npm"
FAIL=0
PORT=8907

# 1) 每次验收强制构建当前源码(禁止复用旧 dist — 评审 P0)
(cd web && "$NPM" run build) >/dev/null 2>&1 || { echo "WEB_BUILD_FAIL"; exit 1; }

# 2) 后端 loopback(同源, 空基址=相对路径 fetch)。main.py 归集成者所有:
#    用 E2E 专用驱动在运行时按集成顺序挂载 academy 路由(catch-all 之前),
#    不改任何源文件。
#    Backend loopback (same-origin, empty base = relative fetch). main.py is
#    integrator-owned: the E2E-only driver mounts the academy router at
#    runtime in the integrator's order (before the SPA catch-all); no source
#    file is modified.
PYTHONPATH="$SLURM_SUBMIT_DIR" ACADEMY_E2E_PORT="$PORT" \
  "$PY" scripts/academy_e2e_uvicorn.py \
  > "logs/academy_e2e_uvicorn_${SLURM_JOB_ID}.log" 2>&1 &
UVI_PID=$!
UP=0
for _ in $(seq 1 40); do
  if curl -sf "http://127.0.0.1:$PORT/api/v1/health" >/dev/null 2>&1; then UP=1; break; fi
  sleep 1
done
if [ "$UP" != "1" ]; then
  echo "BACKEND_NOT_UP"; tail -20 "logs/academy_e2e_uvicorn_${SLURM_JOB_ID}.log"
  kill "$UVI_PID" 2>/dev/null; exit 1
fi

# 3) Playwright chromium(缓存二进制)
CHROMIUM=$(ls -d "$HOME"/.cache/ms-playwright/chromium-*/chrome-linux*/chrome 2>/dev/null | sort | tail -1)
[ -x "$CHROMIUM" ] || { echo "NO_CHROMIUM_BINARY"; kill "$UVI_PID" 2>/dev/null; exit 2; }
cd web
E2E_BASE="http://127.0.0.1:$PORT" CHROMIUM_PATH="$CHROMIUM" \
  node tests/e2e/academy.mjs 2>&1 | tail -25 || FAIL=1

kill "$UVI_PID" 2>/dev/null || true
echo "ACADEMY_E2E_JOB_DONE FAIL=$FAIL"
exit "$FAIL"
