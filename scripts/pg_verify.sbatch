#!/bin/bash
#SBATCH -J vs-pg
#SBATCH -p 64c512g
#SBATCH -t 00:25:00
#SBATCH -c 4
#SBATCH --mem=16G
#SBATCH -o logs/pg_%j.out
#SBATCH -e logs/pg_%j.err

# PostgreSQL 真库验证作业 (V0.5 加固版)
# P0-1.2 退出码纪律: 每阶段真实 rc 都被保留, 任何关键阶段失败 → 作业非零退出;
# tail/grep 只用于展示, 绝不掩盖退出码; trap 负责清理。
# P0-1.3 隔离纪律: PGDATA/库名/socket 按 SLURM_JOB_ID 隔离, 与任何正式数据库
# 无交集; 作业结束由 trap 删除测试实例, 不 DROP 任何用户数据库。
# Usage: sbatch scripts/pg_verify.sbatch  (from violinsense-v04-clean)

set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

PGBIN="$HOME/miniconda3/envs/excn-pg/bin"
PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
export VSAI_PGBIN="$PGBIN"
export VSAI_PGDATA="$HOME/violinsense/pgtest-${SLURM_JOB_ID:-manual-$$}"
export VSAI_PGPORT=$((20000 + SLURM_JOB_ID % 20000))
# 口令由作业层生成并共享给 python 与 alembic(仅本作业实例有效)
# Password minted at the job layer, shared by python and the alembic step.
export VSAI_PGPASSWORD="vt_${SLURM_JOB_ID:-manual}_$(head -c8 /dev/urandom | od -An -tx1 | tr -d ' \n')"
PG_STOPPED=0
FINAL_RC=1

cleanup() {
  rc=$?
  if [ "$PG_STOPPED" -eq 0 ]; then
    "$PGBIN/pg_ctl" -D "$VSAI_PGDATA" stop -m fast >/dev/null 2>&1 || true
  fi
  # 测试实例目录随作业销毁(自身创建、自身清理, 不涉及任何用户数据)
  rm -rf "$VSAI_PGDATA"
  echo "PG_JOB_DONE rc=$FINAL_RC (cleanup rc=$rc)"
  exit "$FINAL_RC"
}
trap cleanup EXIT

echo "== start postgres (job-private: pgdata=$VSAI_PGDATA port=$VSAI_PGPORT) =="
"$PY" scripts/verify_postgres.py
FINAL_RC=$?
echo "VERIFY_RC=$FINAL_RC"

echo "== alembic migration path (same isolated instance, second database) =="
export PGPASSWORD="$VSAI_PGPASSWORD"
MIG_DB="vs_mig_${SLURM_JOB_ID:-manual}"
"$PGBIN/psql" -h 127.0.0.1 -p "$VSAI_PGPORT" -U violinsense_test -d postgres \
  -c "CREATE DATABASE $MIG_DB;" 2>&1 | tail -1
export DATABASE_URL="postgresql://violinsense_test:$VSAI_PGPASSWORD@127.0.0.1:$VSAI_PGPORT/$MIG_DB"
"$HOME/venvs/vsai/bin/alembic" -c backend/alembic.ini upgrade head 2>&1 | head -10
ALEMBIC_RC=${PIPESTATUS[0]}
echo "ALEMBIC_RC=$ALEMBIC_RC"
[ "$ALEMBIC_RC" -ne 0 ] && FINAL_RC=2

echo "== legacy DB incremental migration via real alembic CLI (0001→0002) =="
"$PY" scripts/verify_migration_legacy.py
MIG_RC=$?
echo "MIGRATION_LEGACY_RC=$MIG_RC"
[ "$MIG_RC" -ne 0 ] && FINAL_RC=3

PG_STOPPED=1
echo "== stop postgres =="
"$PGBIN/pg_ctl" -D "$VSAI_PGDATA" stop 2>&1 | tail -1

if [ "$FINAL_RC" -ne 0 ]; then
  echo "PG_JOB_FAILED (verify_rc=$FINAL_RC alembic_rc=$ALEMBIC_RC)"
else
  echo "PG_JOB_PASSED"
fi
