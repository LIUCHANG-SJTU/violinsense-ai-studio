#!/bin/bash
#SBATCH -J vs-int
#SBATCH -p 64c512g
#SBATCH -t 00:25:00
#SBATCH -c 4
#SBATCH --mem=16G
#SBATCH -o logs/int_%j.out
#SBATCH -e logs/int_%j.err

# P0-§8 CPU 全链路联调(V0.5 加固): 真 PostgreSQL + 真 FastAPI + 全 API 面。
# P0-1.2: 退出码纪律 — alembic/集成测试任一失败 → 作业非零退出; trap 清理服务。
# P0-1.3: 数据库按 SLURM_JOB_ID 隔离(pgtest-<job>), 与正式库无交集。
# Usage: sbatch scripts/integration_cpu.sbatch

set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

PGBIN="$HOME/miniconda3/envs/excn-pg/bin"
PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
PGDATA="$HOME/violinsense/pgtest-${SLURM_JOB_ID:-manual-$$}"
PGPORT=$((21000 + SLURM_JOB_ID % 20000))
DBNAME="vs_int_${SLURM_JOB_ID:-manual}"
UVPID=""
PG_RUNNING=0
FINAL_RC=1

cleanup() {
  [ -n "$UVPID" ] && kill "$UVPID" 2>/dev/null || true
  [ "$PG_RUNNING" -eq 1 ] && "$PGBIN/pg_ctl" -D "$PGDATA" stop -m fast >/dev/null 2>&1 || true
  rm -rf "$PGDATA"  # 作业私有测试实例, 随作业销毁
  echo "INTEGRATION_JOB_DONE rc=$FINAL_RC"
  exit "$FINAL_RC"
}
trap cleanup EXIT

echo "== start postgres (job-private) =="
PW=""
# initdb 要求空目录 → 口令文件放 PGDATA 外(否则 initdb 拒绝执行)
# initdb needs an empty data dir → pwfile lives OUTSIDE PGDATA.
PWFILE="/tmp/.vsinitpw-${SLURM_JOB_ID:-manual-$$}"
setup_initdb() {
  rm -rf "$PGDATA"
  mkdir -p "$PGDATA"
  PW="ip_${SLURM_JOB_ID:-manual}_$(head -c8 /dev/urandom | od -An -tx1 | tr -d ' \n')"
  echo "$PW" > "$PWFILE"
  "$PGBIN/initdb" -D "$PGDATA" -U violinsense_test --auth=md5 --pwfile="$PWFILE" -E UTF8 >/dev/null
  rm -f "$PWFILE"
}
if [ -f "$PGDATA/PG_VERSION" ]; then
  # 复用实例无法恢复随机口令 → 直接重建(测试实例无保留价值)
  setup_initdb
else
  mkdir -p "$PGDATA"
  PW="ip_${SLURM_JOB_ID:-manual}_$(head -c8 /dev/urandom | od -An -tx1 | tr -d ' \n')"
  echo "$PW" > "$PWFILE"
  "$PGBIN/initdb" -D "$PGDATA" -U violinsense_test --auth=md5 --pwfile="$PWFILE" -E UTF8 >/dev/null
  rm -f "$PWFILE"
fi
"$PGBIN/pg_ctl" -D "$PGDATA" -o "-p $PGPORT -c listen_addresses=127.0.0.1" \
  -l "$PGDATA/server.log" start >/dev/null && PG_RUNNING=1
sleep 2
# 全程使用 initdb 时生成的随机口令(仅本作业内有效, 随实例销毁)
export PGPASSWORD="$PW"
"$PGBIN/psql" -h 127.0.0.1 -p "$PGPORT" -U violinsense_test -d postgres \
  -c "CREATE DATABASE $DBNAME;" 2>&1 | tail -1
export DATABASE_URL="postgresql://violinsense_test:$PW@127.0.0.1:$PGPORT/$DBNAME"

echo "== alembic migration =="
"$HOME/venvs/vsai/bin/alembic" -c backend/alembic.ini upgrade head 2>&1 | tail -3
ALEMBIC_RC=${PIPESTATUS[0]}
echo "ALEMBIC_RC=$ALEMBIC_RC"
if [ "$ALEMBIC_RC" -ne 0 ]; then
  echo "INTEGRATION_JOB_FAILED (alembic)"
  FINAL_RC=2
  exit 2
fi

echo "== launch backend =="
"$PY" -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --log-level warning &
UVPID=$!
for _ in $(seq 1 20); do
  curl -sf http://127.0.0.1:8000/api/v1/health > /dev/null 2>&1 && break
  sleep 1
done

echo "== run integration checks =="
"$PY" scripts/integration_cpu.py
FINAL_RC=$?
echo "INTEGRATION_TEST_RC=$FINAL_RC"

echo "== persistence evidence (psql) =="
"$PGBIN/psql" -h 127.0.0.1 -p "$PGPORT" -U violinsense_test -d "$DBNAME" \
  -c "SELECT status, count(*) FROM inference_jobs GROUP BY status ORDER BY status;" 2>&1 | head -12

if [ "$FINAL_RC" -ne 0 ]; then
  echo "INTEGRATION_JOB_FAILED"
else
  echo "INTEGRATION_JOB_PASSED"
fi
