#!/bin/bash
#SBATCH -J r6-pilot
#SBATCH -p 64c512g
#SBATCH -t 00:25:00
#SBATCH -c 4
#SBATCH --mem=16G
#SBATCH -o logs/r6_pilot_%j.out
#SBATCH -e logs/r6_pilot_%j.err

# R6 视觉验收 harness 的 PILOT 冒烟(>10min 作业前置冒烟纪律)。
# Pilot smoke for the R6 visual harness (long-job preflight discipline).
# 验证: 符号链接 node_modules 可构建 / alembic -c 正确姿势 / schema 兜底 /
#   uvicorn+worker 起 / 快速页(landing,exam)跑通 / 清理顺序无 AdminShutdown。
# 一次性脚本, 全量作业绿灯后删除。One-off; delete once the full job is green.
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
NPM="$HOME/.local/node/bin/npm"
PGBIN="$HOME/miniconda3/envs/excn-pg/bin"
CHROME=$(ls -d ~/.cache/ms-playwright/chromium-1248/chrome-linux64/chrome 2>/dev/null | head -1)
PORT=8918
BASE="http://127.0.0.1:${PORT}"
UVPID=""; PG_RUNNING=0; FINAL_RC=1

export LD_LIBRARY_PATH="$HOME/.local/lib64:${LD_LIBRARY_PATH:-}"
export VIOLINSENSE_SOUNDFONT_PATH="$HOME/violinsense/assets/soundfonts/GeneralUser-GS.sf2"
export VIOLINSENSE_SF2="$HOME/violinsense/assets/soundfonts/GeneralUser-GS.sf2"
export PYTHONPATH="$SLURM_SUBMIT_DIR"

cleanup() {
  if [ -n "$UVPID" ]; then
    kill "$UVPID" 2>/dev/null || true
    for _ in $(seq 1 40); do kill -0 "$UVPID" 2>/dev/null || break; sleep 0.5; done
    kill -9 "$UVPID" 2>/dev/null || true
  fi
  [ "$PG_RUNNING" -eq 1 ] && "$PGBIN/pg_ctl" -D "$PGDATA" stop -m fast >/dev/null 2>&1 || true
  [ -n "${PGDATA:-}" ] && rm -rf "$PGDATA"
  echo "R6_PILOT_DONE rc=$FINAL_RC"
  exit "$FINAL_RC"
}
trap cleanup EXIT INT TERM

echo "== pilot 1) build =="
export VITE_API_BASE_URL="$BASE"
export VITE_FONT_CDN=off
(cd web && "$NPM" run build -- --outDir "dist_pilot_$SLURM_JOB_ID" --emptyOutDir) \
  > logs/r6_pilot_fe_$SLURM_JOB_ID.log 2>&1
FE_RC=$?
tail -3 logs/r6_pilot_fe_$SLURM_JOB_ID.log
[ "$FE_RC" = "0" ] || { echo "FRONTEND_BUILD_FAILED rc=$FE_RC"; exit 1; }
export VIOLINSENSE_DIST_DIR="$SLURM_SUBMIT_DIR/web/dist_pilot_$SLURM_JOB_ID"

echo "== pilot 2) PG + schema =="
PGDATA="$HOME/violinsense/r6c/pgdata_pilot_$SLURM_JOB_ID"
PGPORT=$((32000 + SLURM_JOB_ID % 3000))
DBNAME="vs_pilot_$SLURM_JOB_ID"
PW="pilot_${SLURM_JOB_ID}_pw"
PWFILE="/tmp/.r6pw-pilot-$SLURM_JOB_ID"
mkdir -p "$PGDATA"; echo "$PW" > "$PWFILE"
"$PGBIN/initdb" -D "$PGDATA" -U violinsense_test --auth=md5 --pwfile="$PWFILE" -E UTF8 >/dev/null
rm -f "$PWFILE"
"$PGBIN/pg_ctl" -D "$PGDATA" -o "-p $PGPORT -c listen_addresses=127.0.0.1" \
  -l "$PGDATA/server.log" start >/dev/null && PG_RUNNING=1
sleep 2
export PGPASSWORD="$PW"
"$PGBIN/createdb" -h 127.0.0.1 -p "$PGPORT" -U violinsense_test "$DBNAME"
export DATABASE_URL="postgresql://violinsense_test:$PW@127.0.0.1:$PGPORT/$DBNAME"
(cd "$SLURM_SUBMIT_DIR" && "$PY" -m alembic -c backend/alembic.ini upgrade head) \
  > logs/r6_pilot_alembic_$SLURM_JOB_ID.log 2>&1
ALEM_RC=$?
echo "ALEMBIC_RC=$ALEM_RC"
if [ "$ALEM_RC" != "0" ]; then
  tail -5 logs/r6_pilot_alembic_$SLURM_JOB_ID.log
  "$PGBIN/psql" -h 127.0.0.1 -p "$PGPORT" -U violinsense_test -d "$DBNAME" \
    -v ON_ERROR_STOP=0 -q -f "$SLURM_SUBMIT_DIR/backend/app/database/schema.sql" \
    > logs/r6_pilot_schema_$SLURM_JOB_ID.log 2>&1
  echo "SCHEMA_SQL_RC=$?"
fi
TBL=$("$PGBIN/psql" -h 127.0.0.1 -p "$PGPORT" -U violinsense_test -d "$DBNAME" -tAc \
  "SELECT count(*) FROM information_schema.tables WHERE table_schema='public';")
echo "TABLES_CREATED=${TBL:-0}"
[ "${TBL:-0}" -ge 20 ] || { echo "SCHEMA_BOOTSTRAP_FAILED"; exit 1; }

echo "== pilot 3) uvicorn =="
(cd "$SLURM_SUBMIT_DIR" && "$PY" -m uvicorn backend.app.main:app --host 127.0.0.1 --port $PORT \
  --log-level warning) > logs/r6_pilot_uvicorn_$SLURM_JOB_ID.log 2>&1 &
UVPID=$!
UP=0
for _ in $(seq 1 40); do
  curl -sf "$BASE/api/v1/health" >/dev/null 2>&1 && { UP=1; break; }
  sleep 1
done
[ "$UP" = "1" ] || { echo "BACKEND_NOT_UP"; tail -20 logs/r6_pilot_uvicorn_$SLURM_JOB_ID.log; exit 1; }
echo "BACKEND_UP"

echo "== pilot 4) 快速页冒烟(landing + exam, 无重转录) =="
export CHROMIUM_PATH="$CHROME" E2E_BASE="$BASE"
export E2E_WAV="$SLURM_SUBMIT_DIR/backend/tests/fixtures/a4_440_sine.wav"
head -c 4096 /dev/urandom > /tmp/r6_pilot_garbage_$SLURM_JOB_ID.wav
export R6_GARBAGE="/tmp/r6_pilot_garbage_$SLURM_JOB_ID.wav"
export R6_SHOT="$HOME/violinsense/r6c/pilot_shots_$SLURM_JOB_ID"
# JSON 落 GPFS 工作树(登录节点可读, 便于诊断)
# JSON to the GPFS worktree (readable from the login node for diagnosis).
export R6_JSON="$SLURM_SUBMIT_DIR/benchmarks/results/r6_visual"
export R6_PAGES="landing,exam"
mkdir -p "$R6_SHOT" "$R6_JSON"
(cd web && node tests/e2e/r6-pages.mjs) 2>&1 | tail -40
VIS_RC=${PIPESTATUS[0]}
echo "PILOT_VISUAL_RC=$VIS_RC"
UVERR=$(grep -c -E "AdminShutdown|UndefinedTable|Exception in ASGI" logs/r6_pilot_uvicorn_$SLURM_JOB_ID.log || true)
echo "UVICORN_ERR_LINES=${UVERR:-0}"
[ "$VIS_RC" = "0" ] && [ "${UVERR:-1}" = "0" ] && FINAL_RC=0
exit "$FINAL_RC"
