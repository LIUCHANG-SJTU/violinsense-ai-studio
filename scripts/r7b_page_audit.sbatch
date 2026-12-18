#!/bin/bash
#SBATCH -J r7b-page-audit
#SBATCH -p 64c512g
#SBATCH -t 00:40:00
#SBATCH -c 8
#SBATCH --mem=32G
#SBATCH -o logs/r7b_audit_%j.out
#SBATCH -e logs/r7b_audit_%j.err

# R7.0 B 线任务 2+4: 12 页面交互审计 + 无后端模式区分检查。
# dist 以 VITE_API_BASE_URL=''(浏览器本地缺省)构建, 连接态经 localStorage
# 注入 apiBase 覆盖 — 双通分别验证 honest 降级显示(probeBackendHealth null 链)。
# EN: R7.0 line-B 12-page interaction audit + mode-honesty check, job-private
# PG + loopback uvicorn + dist built with empty api base.
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

PORT=8925
BASE="http://127.0.0.1:${PORT}"
PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
NPM="$HOME/.local/node/bin/npm"
CHROME=$(ls -d ~/.cache/ms-playwright/chromium-1248/chrome-linux64/chrome 2>/dev/null | head -1)
PGDATA=""; PG_RUNNING=0; UVPID=""; FINAL_RC=1

export VIOLINSENSE_DATA_DIR="$SLURM_SUBMIT_DIR/r7b_data_audit_$SLURM_JOB_ID"
export VIOLINSENSE_SOUNDFONT_PATH="$HOME/violinsense/assets/soundfonts/GeneralUser-GS.sf2"
export VIOLINSENSE_SF2="$HOME/violinsense/assets/soundfonts/GeneralUser-GS.sf2"
export PYTHONPATH="$SLURM_SUBMIT_DIR"
# 关键: 编译期不注入后端 → 页面缺省进 Browser Local Mode; 连接态走 localStorage
export VITE_API_BASE_URL=""
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 TOKENIZERS_PARALLELISM=false OMP_NUM_THREADS=8

cleanup() {
  [ -n "$UVPID" ] && kill "$UVPID" 2>/dev/null || true
  [ "$PG_RUNNING" -eq 1 ] && "$HOME/miniconda3/envs/excn-pg/bin/pg_ctl" -D "$PGDATA" stop -m fast >/dev/null 2>&1 || true
  rm -rf "$PGDATA"
  echo "R7B_AUDIT_DONE rc=$FINAL_RC"
  exit "$FINAL_RC"
}
trap cleanup EXIT

echo "== 0) npm deps(root workspaces; 已存在则跳过) =="
if [ ! -d node_modules/playwright ]; then
  "$NPM" ci > logs/r7baudit_npm_$SLURM_JOB_ID.log 2>&1 || { echo "NPM_CI_FAIL"; tail -20 logs/r7baudit_npm_$SLURM_JOB_ID.log; exit 1; }
fi
echo "NPM_OK"

echo "== 1) frontend dist 构建(VITE_API_BASE_URL='') =="
export VIOLINSENSE_DIST_DIR="$SLURM_SUBMIT_DIR/web/dist"
cd web && "$NPM" run build > ../logs/r7baudit_build_$SLURM_JOB_ID.log 2>&1
BUILD_RC=$?
cd "$SLURM_SUBMIT_DIR"
[ $BUILD_RC -ne 0 ] && { echo "BUILD_FAIL"; tail -20 logs/r7baudit_build_$SLURM_JOB_ID.log; exit 1; }
echo "BUILD_OK"

echo "== 2) job-private PostgreSQL =="
PGDATA="$SLURM_SUBMIT_DIR/pgdata_r7baudit_$SLURM_JOB_ID"
PW="r7ba$RANDOM$RANDOM"
"$HOME/miniconda3/envs/excn-pg/bin/initdb" -D "$PGDATA" -U violinsense_test --pwfile=<(echo "$PW") >/dev/null 2>&1
"$HOME/miniconda3/envs/excn-pg/bin/pg_ctl" -D "$PGDATA" -o "-p 54335 -c listen_addresses=127.0.0.1" -l logs/r7baudit_pg_$SLURM_JOB_ID.log start >/dev/null 2>&1
PG_RUNNING=1
"$HOME/miniconda3/envs/excn-pg/bin/createdb" -h 127.0.0.1 -p 54335 -U violinsense_test violinsense_r7baudit 2>/dev/null
export DATABASE_URL="postgresql://violinsense_test:$PW@127.0.0.1:54335/violinsense_r7baudit"
"$PY" -m alembic -c backend/alembic.ini upgrade head >/dev/null 2>&1
echo "ALEMBIC_RC=$?"

echo "== 3) uvicorn(loopback) =="
"$PY" -m uvicorn backend.app.main:app --host 127.0.0.1 --port $PORT --log-level warning \
  > logs/r7baudit_uvicorn_$SLURM_JOB_ID.log 2>&1 &
UVPID=$!
for i in $(seq 1 30); do curl -s "$BASE/api/v1/health" >/dev/null 2>&1 && break; sleep 2; done
curl -s "$BASE/api/v1/health" >/dev/null || { echo "UVICORN_FAIL"; exit 1; }
echo "UVICORN_OK"

echo "== 4) 12 页面审计(双模式) =="
AUDIT_OUT="$SLURM_SUBMIT_DIR/r7b_audit_out_$SLURM_JOB_ID"
cd web
CHROMIUM_PATH="$CHROME" E2E_BASE="$BASE" AUDIT_OUT="$AUDIT_OUT" \
  node tests/e2e/r7b-page-audit.mjs
AUDIT_RC=$?
cd "$SLURM_SUBMIT_DIR"

echo "== 5) 汇总 docs/r7b_page_audit.md =="
"$PY" scripts/r7b/render_audit_doc.py "$AUDIT_OUT" "$SLURM_SUBMIT_DIR/docs/r7b_page_audit.md" "$SLURM_JOB_ID" || true
grep -c "PASS" docs/r7b_page_audit.md 2>/dev/null || true

exit "$AUDIT_RC"
