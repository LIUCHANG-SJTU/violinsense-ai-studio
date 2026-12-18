#!/bin/bash
#SBATCH -J musicgen-cpu-e2e
#SBATCH -p 64c512g
#SBATCH -t 00:40:00
#SBATCH -c 8
#SBATCH --mem=64G
#SBATCH -o logs/mg_e2e_%j.out
#SBATCH -e logs/mg_e2e_%j.err

# R6.5 Task 1: AI Music Studio 真实模型产品闭环 E2E — CPU 异步模式。
# ACE-Step CPU Functional 六轮验证(rtf 3.15-5.30)→ 15s 音乐 ≈ 50s 生成,
# 异步队列 + 轮询 E2E 全链在 CPU 分区即可完成(PI R6.5 Task 1)。
# EN: CPU-async variant of the Music Studio product E2E — no GPU queue wait.
# 浏览器 → POST /musicgen/generate → PG 队列 → musicgen worker(真实
# ACE-Step, CUDA)→ WAV → 试听/字节校验 → 任务列表。作业私有 PG,
# loopback, trap 清理 — 不碰正式库/不公开暴露。
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
NPM="$HOME/.local/node/bin/npm"
CHROME=$(ls -d ~/.cache/ms-playwright/chromium-1248/chrome-linux64/chrome 2>/dev/null | head -1)
PORT=8908
BASE="http://127.0.0.1:${PORT}"
# 前端 apiBase 解析: localStorage > VITE_API_BASE_URL > ''(空=浏览器本地
# 模式, probeBackendHealth 对空 base 直接 null — 51544661 实证)。同源
# E2E 必须在构建期注入 base, 否则页面永远 browser_local。
export VITE_API_BASE_URL="$BASE"
UVPID=""; WGPID=""; PGDATA=""; PG_RUNNING=0; FINAL_RC=1

export LD_LIBRARY_PATH="$HOME/.local/lib64:${LD_LIBRARY_PATH:-}"
export VIOLINSENSE_SOUNDFONT_PATH="$HOME/violinsense/assets/soundfonts/GeneralUser-GS.sf2"
export VIOLINSENSE_SF2="$HOME/violinsense/assets/soundfonts/GeneralUser-GS.sf2"
export PYTHONPATH="$SLURM_SUBMIT_DIR"
export VIOLINSENSE_ACE_REPO="$HOME/violinsense/external/extracted/ACE-Step-1.5-main/ACE-Step-1.5-main"
export ACE_STEP_MODEL_PATH="$HOME/violinsense/incoming/Ace-Step1.5"
# capability 探针(ace_capability.py)读取的变量名 — 51544472 实证缺失即
# unavailable → submit 禁用 → E2E click 超时
export VIOLINSENSE_ACE_STEP_PATH="$HOME/violinsense/incoming/Ace-Step1.5"
export VIOLINSENSE_ACE_STEP_PYTHON="/dssg/home/acct-lyannan/cyrus.liu/venvs/vsace/bin/python"

export MUSICGEN_DEVICE="cpu"
export HF_HUB_OFFLINE=1
export TRANSFORMERS_OFFLINE=1
export TOKENIZERS_PARALLELISM=false
export OMP_NUM_THREADS=8

cleanup() {
  [ -n "$WGPID" ] && kill "$WGPID" 2>/dev/null || true
  [ -n "$UVPID" ] && kill "$UVPID" 2>/dev/null || true
  [ "$PG_RUNNING" -eq 1 ] && "$HOME/miniconda3/envs/excn-pg/bin/pg_ctl" -D "$PGDATA" stop -m fast >/dev/null 2>&1 || true
  rm -rf "$PGDATA"
  echo "MUSICGEN_E2E_DONE rc=$FINAL_RC"
  exit "$FINAL_RC"
}
trap cleanup EXIT

echo "== 1) frontend build(强制构建当前源码) =="
# dist 解析(与 main.py 一致): env 指向本作业 web/dist — 逐作业重建,
# 禁复用旧 dist(PI R6.4 D10 纪律); 误指空目录会使 SPA 整体不挂载
# (51545490 实证: /studio-music 返回 {"detail":"Not Found"})
export VIOLINSENSE_DIST_DIR="$SLURM_SUBMIT_DIR/web/dist"
cd web && "$NPM" run build > ../logs/mg_build_$SLURM_JOB_ID.log 2>&1
BUILD_RC=$?
cd "$SLURM_SUBMIT_DIR"
[ $BUILD_RC -ne 0 ] && { echo "BUILD_FAIL"; exit 1; }
echo "BUILD_OK"

echo "== 2) job-private PostgreSQL =="
PGDATA="$SLURM_SUBMIT_DIR/pgdata_mg_$SLURM_JOB_ID"
PW="mg$RANDOM$RANDOM"
"$HOME/miniconda3/envs/excn-pg/bin/initdb" -D "$PGDATA" -U violinsense_test --pwfile=<(echo "$PW") >/dev/null 2>&1
"$HOME/miniconda3/envs/excn-pg/bin/pg_ctl" -D "$PGDATA" -o "-p 54333 -c listen_addresses=127.0.0.1" -l logs/mg_pg_$SLURM_JOB_ID.log start >/dev/null 2>&1
PG_RUNNING=1
"$HOME/miniconda3/envs/excn-pg/bin/createdb" -h 127.0.0.1 -p 54333 -U violinsense_test violinsense_mg 2>/dev/null
export DATABASE_URL="postgresql://violinsense_test:$PW@127.0.0.1:54333/violinsense_mg"
cd "$SLURM_SUBMIT_DIR"
/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/alembic -c backend/alembic.ini upgrade head >/dev/null 2>&1
ALEMBIC_RC=$?
echo "ALEMBIC_RC=$ALEMBIC_RC"
[ "$ALEMBIC_RC" -ne 0 ] && { echo "ALEMBIC_FAIL — 迁移失败禁止继续(缺表即 500)"; exit 1; }

echo "== 3) uvicorn(loopback) =="
"$PY" -m uvicorn backend.app.main:app --host 127.0.0.1 --port $PORT --log-level warning \
  > logs/mg_e2e_uvicorn_$SLURM_JOB_ID.log 2>&1 &
UVPID=$!
for i in $(seq 1 30); do curl -s "$BASE/api/v1/health" >/dev/null 2>&1 && break; sleep 2; done
curl -s "$BASE/api/v1/health" >/dev/null || { echo "UVICORN_FAIL"; exit 1; }
echo "UVICORN_OK"

echo "== 4) musicgen worker(真实 ACE, MUSICGEN_DEVICE=$MUSICGEN_DEVICE) =="
# worker 需 acestep(vsace)+ psycopg(vsace 已补装) — 用 vsace 解释器
/dssg/home/acct-lyannan/cyrus.liu/venvs/vsace/bin/python -u backend/workers/musicgen_worker.py > logs/mg_worker_$SLURM_JOB_ID.log 2>&1 &
WGPID=$!
sleep 3
kill -0 "$WGPID" 2>/dev/null || { echo "WORKER_START_FAIL"; exit 1; }
echo "WORKER_STARTED"

echo "== 4b) worker 停滞看门狗(R6.6: 日志停滞>120s → SIGUSR1 栈转储 + pg_stat_activity) =="
(
  WLOG="$SLURM_SUBMIT_DIR/logs/mg_worker_$SLURM_JOB_ID.log"
  DLOG="$SLURM_SUBMIT_DIR/logs/mg_diag_$SLURM_JOB_ID.log"
  PSQL="$HOME/miniconda3/envs/excn-pg/bin/psql"
  LAST=0; STALE=0; DUMPED=0
  while kill -0 "$WGPID" 2>/dev/null; do
    sleep 30
    SZ=$(wc -l < "$WLOG" 2>/dev/null || echo 0)
    if [ "$SZ" -eq "$LAST" ]; then STALE=$((STALE+30)); else STALE=0; LAST=$SZ; fi
    if [ "$STALE" -ge 120 ] && [ "$DUMPED" -lt 4 ]; then
      {
        echo "=== WATCHDOG USR1 @ $(date +%T) log_stale=${STALE}s lines=$SZ ==="
        kill -USR1 "$WGPID" 2>/dev/null && echo "USR1 sent to worker $WGPID" || echo "USR1 failed"
        "$PSQL" -h 127.0.0.1 -p 54333 -U violinsense_test -d violinsense_mg \
          -c "SELECT pid, state, wait_event_type, wait_event, backend_start, left(query,60) AS q FROM pg_stat_activity WHERE datname IS NOT NULL;" 2>&1
        "$PSQL" -h 127.0.0.1 -p 54333 -U violinsense_test -d violinsense_mg \
          -c "SELECT count(*) AS conns, state FROM pg_stat_activity WHERE datname='violinsense_mg' GROUP BY state;" 2>&1
      } >> "$DLOG"
      DUMPED=$((DUMPED+1)); STALE=0
    fi
  done
  echo "=== WATCHDOG EXIT: worker $WGPID no longer running @ $(date +%T) ===" >> "$DLOG"
) &
WDOG=$!

echo "== 5) browser E2E =="
cd web
CHROMIUM_PATH="$CHROME" E2E_BASE="$BASE" \
  E2E_SHOT="/tmp/mg_failure_$SLURM_JOB_ID.png" \
  node tests/e2e/musicgen.mjs && FINAL_RC=0 || { FINAL_RC=1; echo "MG_FAILED"; }
cd "$SLURM_SUBMIT_DIR"

echo "== 6) worker 产物核查 =="
grep -E "\[musicgen\]" logs/mg_worker_$SLURM_JOB_ID.log | head -2
grep -qE "rtf=" logs/mg_worker_$SLURM_JOB_ID.log && echo "WORKER_RTF_RECORDED" || echo "WORKER_RTF_MISSING"
exit "$FINAL_RC"
