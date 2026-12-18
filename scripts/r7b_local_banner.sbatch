#!/bin/bash
#SBATCH -J r7b-banner
#SBATCH -p 64c512g
#SBATCH -t 00:15:00
#SBATCH -c 4
#SBATCH --mem=16G
#SBATCH -o logs/r7b_banner_%j.out
#SBATCH -e logs/r7b_banner_%j.err
# 聚焦核查: 无后端构建(VITE_API_BASE_URL='')下 /studio-music 本地横幅诚实性。
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs
PORT=8926
BASE="http://127.0.0.1:${PORT}"
PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
NPM="$HOME/.local/node/bin/npm"
CHROME=$(ls -d ~/.cache/ms-playwright/chromium-1248/chrome-linux64/chrome 2>/dev/null | head -1)
export VITE_API_BASE_URL=""
export PYTHONPATH="$SLURM_SUBMIT_DIR" VIOLINSENSE_DATA_DIR="$SLURM_SUBMIT_DIR/r7b_data_banner_$SLURM_JOB_ID"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OMP_NUM_THREADS=4
UVPID=""; FINAL_RC=1
cleanup() {
  [ -n "$UVPID" ] && kill "$UVPID" 2>/dev/null || true
  rm -rf "$VIOLINSENSE_DATA_DIR"
  echo "R7B_BANNER_DONE rc=$FINAL_RC"
  exit "$FINAL_RC"
}
trap cleanup EXIT
if [ ! -d node_modules/playwright ]; then "$NPM" ci >/dev/null 2>&1 || { echo NPM_CI_FAIL; exit 1; }; fi
export VIOLINSENSE_DIST_DIR="$SLURM_SUBMIT_DIR/web/dist"
(cd web && "$NPM" run build > ../logs/r7bbanner_build_$SLURM_JOB_ID.log 2>&1) || { echo BUILD_FAIL; tail -10 logs/r7bbanner_build_$SLURM_JOB_ID.log; exit 1; }
echo BUILD_OK
"$PY" -m uvicorn backend.app.main:app --host 127.0.0.1 --port $PORT --log-level warning > logs/r7bbanner_uv_$SLURM_JOB_ID.log 2>&1 &
UVPID=$!
for i in $(seq 1 30); do curl -s "$BASE/api/v1/health" >/dev/null 2>&1 && break; sleep 2; done
cd web
CHROMIUM_PATH="$CHROME" E2E_BASE="$BASE" node tests/e2e/r7b-local-banner.mjs && FINAL_RC=0 || FINAL_RC=1
