#!/bin/bash
#SBATCH -J ae-e2e
#SBATCH -p 64c512g
#SBATCH -t 00:15:00
#SBATCH -c 4
#SBATCH --mem=8G
#SBATCH -o logs/ae_e2e_%j.out
#SBATCH -e logs/ae_e2e_%j.err

# Adaptive Ensemble 浏览器 E2E(loopback only, 不公开暴露)
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs
PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
NPM="$HOME/.local/node/bin/npm"
FAIL=0

# 1) 前端构建产物(若缺失则构建)
if [ ! -f web/dist/index.html ]; then
  (cd web && "$NPM" run build) || exit 1
fi

# 2) 后端(loopback)+ 前端静态由后端服务
export VIOLINSENSE_SOUNDFONT_PATH="$HOME/violinsense/assets/soundfonts/GeneralUser-GS.sf2"
export LD_LIBRARY_PATH="$HOME/.local/lib64:${LD_LIBRARY_PATH:-}"
"$PY" -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8901 \
  > logs/ae_e2e_uvicorn_$SLURM_JOB_ID.log 2>&1 &
UVI_PID=$!
UP=0
for i in $(seq 1 30); do
  if curl -sf http://127.0.0.1:8901/api/v1/health >/dev/null 2>&1; then UP=1; break; fi
  sleep 1
done
if [ "$UP" != "1" ]; then
  echo "backend not up after 30s:"; tail -20 "logs/ae_e2e_uvicorn_$SLURM_JOB_ID.log"
  kill $UVI_PID 2>/dev/null; exit 1
fi

# 3) Playwright(现有 chromium-1248 executablePath)
CHROMIUM=$(ls -d ~/.cache/ms-playwright/chromium-1248/chrome-linux/chrome 2>/dev/null | head -1)
cd web
"$NPM" install -D @playwright/test@1.66.0 --no-audit --no-fund >/dev/null 2>&1 || true
CHROMIUM_PATH="$CHROMIUM" E2E_BASE="http://127.0.0.1:8901" \
  "$NPM" exec playwright test --config tests/e2e/playwright.config.ts 2>&1 | tail -30 || FAIL=1

kill $UVI_PID 2>/dev/null || true
echo "AE_E2E_DONE FAIL=$FAIL"
exit $FAIL
