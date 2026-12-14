#!/bin/bash
#SBATCH -J vs-pg
#SBATCH -p 64c512g
#SBATCH -t 00:20:00
#SBATCH -c 4
#SBATCH --mem=16G
#SBATCH -o logs/pg_%j.out
#SBATCH -e logs/pg_%j.err

# PostgreSQL 真库验证作业 (P0-§6): initdb → schema → 队列全语义
# Real PostgreSQL persistence test; the in-memory fallback is NEVER used here.
# Usage: sbatch scripts/pg_verify.sbatch  (from violinsense-v04-clean)

set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
export VSAI_PGBIN="$HOME/miniconda3/envs/excn-pg/bin"
export VSAI_PGDATA="$HOME/violinsense/pgdata"
export VSAI_PGPORT=5433

"$PY" scripts/verify_postgres.py
rc=$?

echo "== alembic migration path (Option B, on second database) =="
export DATABASE_URL="postgresql://violinsense:violinsense_local@127.0.0.1:5433/violinsense_mig"
"$HOME/miniconda3/envs/excn-pg/bin/createdb" -h 127.0.0.1 -p 5433 -U violinsense violinsense_mig 2>/dev/null
# alembic.ini 的 script_location 相对仓库根 — 必须从根目录 -c 指定
"$HOME/venvs/vsai/bin/alembic" -c backend/alembic.ini upgrade head 2>&1 | head -15
echo "ALEMBIC_RC=${PIPESTATUS[0]}"

echo "== stop postgres =="
"$HOME/miniconda3/envs/excn-pg/bin/pg_ctl" -D "$HOME/violinsense/pgdata" stop 2>&1 | tail -1

echo "PG_JOB_DONE rc=$rc"
