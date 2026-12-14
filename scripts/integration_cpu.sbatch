#!/bin/bash
#SBATCH -J vs-int
#SBATCH -p 64c512g
#SBATCH -t 00:20:00
#SBATCH -c 4
#SBATCH --mem=16G
#SBATCH -o logs/int_%j.out
#SBATCH -e logs/int_%j.err

# P0-§8 CPU 全链路联调: 真 PostgreSQL + 真 FastAPI + 全 API 面。
# Full-stack integration on a compute node; no GPU worker required.
# Usage: sbatch scripts/integration_cpu.sbatch

set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

PGBIN="$HOME/miniconda3/envs/excn-pg/bin"
PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
export VSAI_PGBIN="$PGBIN"
export VSAI_PGDATA="$HOME/violinsense/pgdata"
export VSAI_PGPORT=5433
export PYTHONPATH="$SLURM_SUBMIT_DIR"

echo "== start postgres =="
"$PGBIN/pg_ctl" -D "$VSAI_PGDATA" -o "-p $VSAI_PGPORT -c listen_addresses=127.0.0.1" \
  -l "$VSAI_PGDATA/server.log" start 2>&1 | tail -1
sleep 2
"$PGBIN/psql" -h 127.0.0.1 -p "$VSAI_PGPORT" -U violinsense -d postgres \
  -c "DROP DATABASE IF EXISTS violinsense WITH (FORCE);" -c "CREATE DATABASE violinsense;" 2>&1 | tail -1
export DATABASE_URL="postgresql://violinsense:violinsense_local@127.0.0.1:$VSAI_PGPORT/violinsense"

echo "== alembic migration =="
"$HOME/venvs/vsai/bin/alembic" -c backend/alembic.ini upgrade head 2>&1 | tail -2
echo "ALEMBIC_RC=${PIPESTATUS[0]}"

echo "== launch backend =="
"$PY" -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --log-level warning &
UVPID=$!
for i in $(seq 1 20); do
  curl -sf http://127.0.0.1:8000/api/v1/health > /dev/null 2>&1 && break
  sleep 1
done

echo "== run integration checks =="
"$PY" scripts/integration_cpu.py
rc=$?

echo "== persistence evidence (psql) =="
"$PGBIN/psql" -h 127.0.0.1 -p "$VSAI_PGPORT" -U violinsense -d violinsense \
  -c "SELECT status, count(*) FROM inference_jobs GROUP BY status ORDER BY status;" \
  -c "SELECT count(*) AS analyses FROM score_versions;" 2>&1 | head -12

kill $UVPID 2>/dev/null
"$PGBIN/pg_ctl" -D "$VSAI_PGDATA" stop 2>&1 | tail -1
echo "INTEGRATION_JOB_DONE rc=$rc"
