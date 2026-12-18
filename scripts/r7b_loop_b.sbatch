#!/bin/bash
#SBATCH -J r7b-loop-b
#SBATCH -p 64c512g
#SBATCH -t 00:20:00
#SBATCH -c 8
#SBATCH --mem=32G
#SBATCH -o logs/r7b_b_%j.out
#SBATCH -e logs/r7b_b_%j.err

# R7.0 B 线闭环 (b): AI Maestro → 真实录音分析 → /maestro/feedback → Workspace 归档。
# 纯 API 闭环(无 worker): 作业私有 PG + loopback uvicorn + 真实 DSP 分析引擎。
# EN: R7.0 line-B cross-module loop (b) — job-private PG + loopback API, no workers.
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

PORT=8922
BASE="http://127.0.0.1:${PORT}"
PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
PGDATA=""; PG_RUNNING=0; UVPID=""; FINAL_RC=1

export VIOLINSENSE_DATA_DIR="$SLURM_SUBMIT_DIR/r7b_data_loop_b_$SLURM_JOB_ID"
export VIOLINSENSE_SOUNDFONT_PATH="$HOME/violinsense/assets/soundfonts/GeneralUser-GS.sf2"
export VIOLINSENSE_SF2="$HOME/violinsense/assets/soundfonts/GeneralUser-GS.sf2"
export PYTHONPATH="$SLURM_SUBMIT_DIR"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 TOKENIZERS_PARALLELISM=false OMP_NUM_THREADS=8

cleanup() {
  [ -n "$UVPID" ] && kill "$UVPID" 2>/dev/null || true
  [ "$PG_RUNNING" -eq 1 ] && "$HOME/miniconda3/envs/excn-pg/bin/pg_ctl" -D "$PGDATA" stop -m fast >/dev/null 2>&1 || true
  rm -rf "$PGDATA"
  echo "R7B_LOOP_B_DONE rc=$FINAL_RC"
  exit "$FINAL_RC"
}
trap cleanup EXIT

echo "== 1) job-private PostgreSQL =="
PGDATA="$SLURM_SUBMIT_DIR/pgdata_r7bb_$SLURM_JOB_ID"
PW="r7bb$RANDOM$RANDOM"
"$HOME/miniconda3/envs/excn-pg/bin/initdb" -D "$PGDATA" -U violinsense_test --pwfile=<(echo "$PW") >/dev/null 2>&1
"$HOME/miniconda3/envs/excn-pg/bin/pg_ctl" -D "$PGDATA" -o "-p 54332 -c listen_addresses=127.0.0.1" -l logs/r7bb_pg_$SLURM_JOB_ID.log start >/dev/null 2>&1
PG_RUNNING=1
"$HOME/miniconda3/envs/excn-pg/bin/createdb" -h 127.0.0.1 -p 54332 -U violinsense_test violinsense_r7bb 2>/dev/null
export DATABASE_URL="postgresql://violinsense_test:$PW@127.0.0.1:54332/violinsense_r7bb"
"$PY" -m alembic -c backend/alembic.ini upgrade head
ALEMBIC_RC=$?
echo "ALEMBIC_RC=$ALEMBIC_RC"
[ "$ALEMBIC_RC" -ne 0 ] && { echo "ALEMBIC_FAIL — 缺表即 500, 禁止继续"; exit 1; }

echo "== 2) uvicorn(loopback) =="
"$PY" -m uvicorn backend.app.main:app --host 127.0.0.1 --port $PORT --log-level warning \
  > logs/r7bb_uvicorn_$SLURM_JOB_ID.log 2>&1 &
UVPID=$!
for i in $(seq 1 30); do curl -s "$BASE/api/v1/health" >/dev/null 2>&1 && break; sleep 2; done
curl -s "$BASE/api/v1/health" >/dev/null || { echo "UVICORN_FAIL"; exit 1; }
echo "UVICORN_OK"

echo "== 3) loop (b) API E2E =="
"$PY" scripts/r7b/loop_b_maestro_e2e.py "$BASE" \
  /dssg/home/acct-lyannan/cyrus.liu/violinsense/r6_integ2/data/omni_solo_audio.wav \
  && FINAL_RC=0 || FINAL_RC=1

exit "$FINAL_RC"
