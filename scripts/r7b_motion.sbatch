#!/bin/bash
#SBATCH -J r7b-loop-d
#SBATCH -p 64c512g
#SBATCH -t 00:40:00
#SBATCH -c 8
#SBATCH --mem=32G
#SBATCH -o logs/r7b_d_%j.out
#SBATCH -e logs/r7b_d_%j.err

# R7.0 B 线闭环 (d): Motion Studio → 真实 MediaPipe 推理 → 动作分析。
# 依赖: web/public/mediapipe 静态资产(wasm + BlazePose/Hand 模型, git 忽略,
# npm run fetch:motion 获取)。资产缺失时页面呈现结构化 BLOCKED, E2E 如实判
# BLOCKED — 不伪造推理。
# EN: R7.0 line-B loop (d) — job-private PG + loopback API + dist build +
# real in-browser MediaPipe inference via the product page.
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

PORT=8924
BASE="http://127.0.0.1:${PORT}"
PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
NPM="$HOME/.local/node/bin/npm"
CHROME=$(ls -d ~/.cache/ms-playwright/chromium-1248/chrome-linux64/chrome 2>/dev/null | head -1)
PGDATA=""; PG_RUNNING=0; UVPID=""; FINAL_RC=2

export VIOLINSENSE_DATA_DIR="$SLURM_SUBMIT_DIR/r7b_data_loop_d_$SLURM_JOB_ID"
export VIOLINSENSE_SOUNDFONT_PATH="$HOME/violinsense/assets/soundfonts/GeneralUser-GS.sf2"
export VIOLINSENSE_SF2="$HOME/violinsense/assets/soundfonts/GeneralUser-GS.sf2"
export PYTHONPATH="$SLURM_SUBMIT_DIR"
export VITE_API_BASE_URL="$BASE"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 TOKENIZERS_PARALLELISM=false OMP_NUM_THREADS=8

cleanup() {
  [ -n "$UVPID" ] && kill "$UVPID" 2>/dev/null || true
  [ "$PG_RUNNING" -eq 1 ] && "$HOME/miniconda3/envs/excn-pg/bin/pg_ctl" -D "$PGDATA" stop -m fast >/dev/null 2>&1 || true
  rm -rf "$PGDATA"
  echo "R7B_LOOP_D_DONE rc=$FINAL_RC"
  exit "$FINAL_RC"
}
trap cleanup EXIT

echo "== 0) npm deps(root workspaces; 已存在则跳过) =="
if [ ! -d node_modules/@mediapipe/tasks-vision ]; then
  "$NPM" ci > logs/r7bd_npm_$SLURM_JOB_ID.log 2>&1 || { echo "NPM_CI_FAIL"; tail -20 logs/r7bd_npm_$SLURM_JOB_ID.log; exit 1; }
fi
echo "NPM_OK"

echo "== 1) motion 资产获取(wasm 来自 npm 包; 模型走 storage.googleapis.com) =="
cd web && "$NPM" run fetch:motion > ../logs/r7bd_fetch_$SLURM_JOB_ID.log 2>&1
FETCH_RC=$?
cd "$SLURM_SUBMIT_DIR"
echo "FETCH_MOTION_RC=$FETCH_RC"
if [ "$FETCH_RC" -ne 0 ]; then tail -20 logs/r7bd_fetch_$SLURM_JOB_ID.log; fi

echo "== 2) frontend dist 构建 =="
export VIOLINSENSE_DIST_DIR="$SLURM_SUBMIT_DIR/web/dist"
cd web && "$NPM" run build > ../logs/r7bd_build_$SLURM_JOB_ID.log 2>&1
BUILD_RC=$?
cd "$SLURM_SUBMIT_DIR"
[ $BUILD_RC -ne 0 ] && { echo "BUILD_FAIL"; tail -20 logs/r7bd_build_$SLURM_JOB_ID.log; exit 1; }
echo "BUILD_OK"
# 浏览器直连推理用的 tasks-vision ES bundle 与示例图注入 dist(作业本地, 不入库)
CP_VB=0
cp node_modules/@mediapipe/tasks-vision/vision_bundle.mjs web/dist/__mp_vision_bundle.mjs && CP_VB=1
timeout 60 curl -s -o web/dist/__pose_sample.jpg \
  https://storage.googleapis.com/mediapipe-assets/pose.jpg
POSE_OK=0
[ -s web/dist/__pose_sample.jpg ] && head -c 3 web/dist/__pose_sample.jpg | grep -q $'\xff\xd8\xff' && POSE_OK=1
echo "BUNDLE_COPIED=$CP_VB POSE_IMAGE_OK=$POSE_OK"

echo "== 3) job-private PostgreSQL =="
PGDATA="$SLURM_SUBMIT_DIR/pgdata_r7bd_$SLURM_JOB_ID"
PW="r7bd$RANDOM$RANDOM"
"$HOME/miniconda3/envs/excn-pg/bin/initdb" -D "$PGDATA" -U violinsense_test --pwfile=<(echo "$PW") >/dev/null 2>&1
"$HOME/miniconda3/envs/excn-pg/bin/pg_ctl" -D "$PGDATA" -o "-p 54334 -c listen_addresses=127.0.0.1" -l logs/r7bd_pg_$SLURM_JOB_ID.log start >/dev/null 2>&1
PG_RUNNING=1
"$HOME/miniconda3/envs/excn-pg/bin/createdb" -h 127.0.0.1 -p 54334 -U violinsense_test violinsense_r7bd 2>/dev/null
export DATABASE_URL="postgresql://violinsense_test:$PW@127.0.0.1:54334/violinsense_r7bd"
"$PY" -m alembic -c backend/alembic.ini upgrade head >/dev/null 2>&1
echo "ALEMBIC_RC=$?"

echo "== 4) uvicorn(loopback) =="
"$PY" -m uvicorn backend.app.main:app --host 127.0.0.1 --port $PORT --log-level warning \
  > logs/r7bd_uvicorn_$SLURM_JOB_ID.log 2>&1 &
UVPID=$!
for i in $(seq 1 30); do curl -s "$BASE/api/v1/health" >/dev/null 2>&1 && break; sleep 2; done
curl -s "$BASE/api/v1/health" >/dev/null || { echo "UVICORN_FAIL"; exit 1; }
echo "UVICORN_OK"

echo "== 5) Motion Studio 浏览器 E2E =="
cd web
CHROMIUM_PATH="$CHROME" E2E_BASE="$BASE" \
  E2E_SHOT="/tmp/r7b_motion_failure_$SLURM_JOB_ID.png" \
  node tests/e2e/r7b-motion.mjs
RC=$?
cd "$SLURM_SUBMIT_DIR"
case $RC in
  0) FINAL_RC=0 ;;          # PASS
  2) FINAL_RC=0 ;;          # BLOCKED(资产缺失如实呈现) — 任务条款允许
  *) FINAL_RC=1 ;;
esac
exit "$FINAL_RC"
