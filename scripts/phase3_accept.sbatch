#!/bin/bash
#SBATCH -J ph3-accept
#SBATCH -p 64c512g
#SBATCH -t 00:25:00
#SBATCH -c 4
#SBATCH --mem=16G
#SBATCH -o logs/phase3_accept_%j.out
#SBATCH -e logs/phase3_accept_%j.err

# Phase III 视觉验收: 生产构建 + vite preview + 真实 Chromium 逐路由 DOM/控制台断言
# + 去饱和冒烟 + npm test 回归。退出码 = 失败项数聚合(0 = 全绿)。
# Phase III visual acceptance: prod build + vite preview + real Chromium DOM/console
# asserts per route + grayscale smoke + npm test regression. rc 0 = all green.
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

export PATH="$HOME/.local/node/bin:$PATH"
WEB_PORT=4173
FINAL_RC=0
VPID=""

cleanup() {
  [ -n "$VPID" ] && kill "$VPID" 2>/dev/null || true
  echo "PHASE3_ACCEPT_DONE rc=$FINAL_RC"
  exit "$FINAL_RC"
}
trap cleanup EXIT

echo "== npm run build (tsc + vite) =="
cd "$SLURM_SUBMIT_DIR/web"
if ! npm run build > "$SLURM_SUBMIT_DIR/logs/phase3_build_${SLURM_JOB_ID}.log" 2>&1; then
  echo "PHASE3_BUILD_FAIL"
  tail -30 "$SLURM_SUBMIT_DIR/logs/phase3_build_${SLURM_JOB_ID}.log"
  FINAL_RC=2
  exit 2
fi
echo "BUILD_OK"

echo "== npm test (回归: 不得破坏既有断言) =="
if ! npm test > "$SLURM_SUBMIT_DIR/logs/phase3_npmtest_${SLURM_JOB_ID}.log" 2>&1; then
  echo "PHASE3_NPMTEST_FAIL"
  tail -20 "$SLURM_SUBMIT_DIR/logs/phase3_npmtest_${SLURM_JOB_ID}.log"
  FINAL_RC=3
  exit 3
fi
grep -E "^# (tests|pass|fail)" "$SLURM_SUBMIT_DIR/logs/phase3_npmtest_${SLURM_JOB_ID}.log" || true

echo "== vite preview =="
# npm workspaces: vite 在根 node_modules, 必须经 npm run 解析(见 e2e_browser.sbatch 教训)
npm run preview -- --port "$WEB_PORT" --strictPort \
  > "$SLURM_SUBMIT_DIR/logs/phase3_preview_${SLURM_JOB_ID}.log" 2>&1 &
VPID=$!
cd "$SLURM_SUBMIT_DIR"
PREVIEW_OK=0
for _ in $(seq 1 30); do
  code=$(curl -s -o /dev/null -w "%{http_code}" "http://127.0.0.1:$WEB_PORT/" 2>/dev/null)
  [ "$code" = "200" ] && { PREVIEW_OK=1; break; }
  sleep 1
done
if [ "$PREVIEW_OK" -ne 1 ]; then
  echo "PHASE3_PREVIEW_NOT_READY last=$code"
  FINAL_RC=4
  exit 4
fi
echo "PREVIEW_OK"

echo "== Chromium 逐路由验收 (dark/light 双主题 + 去饱和冒烟) =="
cd "$SLURM_SUBMIT_DIR/web"
node scripts/phase3_e2e.mjs || FINAL_RC=1
echo "== 完成状态 rc=$FINAL_RC =="
