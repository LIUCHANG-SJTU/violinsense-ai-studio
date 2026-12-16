#!/bin/bash
#SBATCH -J ws-pg
#SBATCH -p 64c512g
#SBATCH -t 00:20:00
#SBATCH -c 4
#SBATCH --mem=8G
#SBATCH -o logs/ws_pg_%j.out
#SBATCH -e logs/ws_pg_%j.err

# Workspace (V1.0 workflow N) real-PostgreSQL integration test job.
# V1.0 工作流 N 的真实 PG 集成测试作业。
#
# 模式与 scripts/pg_verify.sbatch 一致(P0-1.2/1.3):
#   - 退出码纪律: 每阶段真实 rc 保留, 任一关键阶段失败 → 作业非零退出;
#     tail/grep 仅用于展示, 绝不掩盖退出码; trap 负责清理。
#   - 隔离纪律: PGDATA/库名/socket/端口按 SLURM_JOB_ID 隔离(端口基址 40000,
#     避开 pg_verify 的 20000 段), 作业结束删除测试实例, 不触碰任何用户库。
# 用法 / Usage: sbatch scripts/workspace_pg_test.sbatch
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

PGBIN="$HOME/miniconda3/envs/excn-pg/bin"
PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
export VSAI_PGBIN="$PGBIN"
export VSAI_PGDATA="$HOME/violinsense/ws-pgtest-${SLURM_JOB_ID:-manual-$$}"
export VSAI_PGPORT=$((40000 + SLURM_JOB_ID % 20000))
export VSAI_PGPASSWORD="ws_${SLURM_JOB_ID:-manual}_$(head -c8 /dev/urandom | od -An -tx1 | tr -d ' \n')"
PG_STOPPED=0
FINAL_RC=1
DB="ws_prj_${SLURM_JOB_ID:-manual}"

cleanup() {
  rc=$?
  if [ "$PG_STOPPED" -eq 0 ]; then
    "$PGBIN/pg_ctl" -D "$VSAI_PGDATA" stop -m fast >/dev/null 2>&1 || true
  fi
  rm -rf "$VSAI_PGDATA"   # 自建自清, 不涉任何用户数据 / job-private, self-cleaned
  echo "WORKSPACE_PG_JOB_DONE rc=$FINAL_RC (cleanup rc=$rc)"
  exit "$FINAL_RC"
}
trap cleanup EXIT

echo "== Stage 1: py_compile of workflow-N files =="
"$PY" -m py_compile \
  backend/app/api/workspace.py \
  backend/tests/test_workspace.py \
  backend/alembic/versions/0003_workspace_tables.py \
  backend/alembic/versions/0005_workspace_asset_interop.py
COMPILE_RC=$?
echo "COMPILE_RC=$COMPILE_RC"
[ "$COMPILE_RC" -ne 0 ] && FINAL_RC=2 && exit "$FINAL_RC"
# 编译通过 → 乐观置零; 后续阶段失败再降级(避免成功路径带着初始 1 退出)。
# Compile passed → optimistically clear; later stages demote on failure
# (the success path must not exit with the initial sentinel 1).
FINAL_RC=0

echo "== Stage 2: boot job-private PostgreSQL (pgdata=$VSAI_PGDATA port=$VSAI_PGPORT) =="
"$PY" - <<'PYEOF' || { echo "PG_BOOT_FAILED"; FINAL_RC=3; exit "$FINAL_RC"; }
import os
import subprocess
import time
from pathlib import Path

PGBIN = Path(os.environ["VSAI_PGBIN"])
PGDATA = Path(os.environ["VSAI_PGDATA"])
PORT = os.environ["VSAI_PGPORT"]
PASSWORD = os.environ["VSAI_PGPASSWORD"]
JOB = os.environ.get("SLURM_JOB_ID", "manual")
DB = f"ws_prj_{JOB}"
USER = "violinsense_test"

if not (PGDATA / "PG_VERSION").exists():
    # initdb 要求空目录 → 口令文件放 PGDATA 之外(用后即删)。
    PGDATA.parent.mkdir(parents=True, exist_ok=True)
    pwfile = PGDATA.parent / f".initpw-{JOB}"
    pwfile.write_text(PASSWORD + "\n")
    r = subprocess.run(
        [str(PGBIN / "initdb"), "-D", str(PGDATA), "-U", USER, "--auth=md5",
         f"--pwfile={pwfile}", "-E", "UTF8"], capture_output=True, text=True, timeout=120)
    pwfile.unlink(missing_ok=True)
    if r.returncode != 0:
        print(r.stderr[-800:]); raise SystemExit(2)
sock = PGDATA / "sock"
sock.mkdir(parents=True, exist_ok=True)  # postgres 要求 socket 目录预先存在
r = subprocess.run(
    [str(PGBIN / "pg_ctl"), "-D", str(PGDATA),
     "-o", f"-p {PORT} -c listen_addresses=127.0.0.1 -k {sock}",
     "-l", str(PGDATA / "server.log"), "start"], capture_output=True, text=True, timeout=60)
if r.returncode != 0 and "already running" not in r.stdout + r.stderr:
    print(r.stderr[-800:]); raise SystemExit(2)
time.sleep(2)
env = dict(os.environ, PGPASSWORD=PASSWORD)
r = subprocess.run(
    [str(PGBIN / "createdb"), "-h", "127.0.0.1", "-p", str(PORT), "-U", USER, DB],
    env=env, capture_output=True, text=True, timeout=60)
if r.returncode != 0:
    print(r.stderr[-500:]); raise SystemExit(3)
print("WORKSPACE_PG_BOOT_OK", DB)
PYEOF
PG_STOPPED=1

echo "== Stage 3: pytest workspace (contract + real-PG integration) =="
export PGPASSWORD="$VSAI_PGPASSWORD"
export WORKSPACE_TEST_DATABASE_URL="postgresql://violinsense_test:$VSAI_PGPASSWORD@127.0.0.1:$VSAI_PGPORT/$DB"
# 此作业内 PG 真实可用 → 契约层与 PG 集成层都必须 PASS(无 skip)。
# PG is genuinely available here → both tiers must PASS (no skips allowed).
"$PY" -m pytest backend/tests/test_workspace.py -v --tb=short
PYTEST_RC=$?
echo "WORKSPACE_PYTEST_RC=$PYTEST_RC"
[ "$PYTEST_RC" -ne 0 ] && FINAL_RC=4

echo "== Stage 4: stop postgres =="
"$PGBIN/pg_ctl" -D "$VSAI_PGDATA" stop 2>&1 | tail -1

if [ "$FINAL_RC" -ne 0 ]; then
  echo "WORKSPACE_PG_JOB_FAILED (rc=$FINAL_RC)"
else
  echo "WORKSPACE_PG_JOB_PASSED"
fi
