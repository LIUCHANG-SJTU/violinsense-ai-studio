#!/bin/bash
#SBATCH -J mg-resident-reuse
#SBATCH -p 64c512g
#SBATCH -t 00:35:00
#SBATCH -c 8
#SBATCH --mem=64G
#SBATCH -o logs/mg_reuse_%j.out
#SBATCH -e logs/mg_reuse_%j.err

# R7.0 A6: 常驻服务复用实证 — 两个生成任务串行喂给同一常驻 worker。
# 判据: worker 日志恰好 1 条 "services resident-loaded", 2 条 "generated",
# 第二任务不重复冷载。全程真实推理(CPU), 禁 mock。
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
WG_PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsace/bin/python
PGDATA=""; PG_RUNNING=0; WGPID=""; FINAL_RC=1

export PYTHONPATH="$SLURM_SUBMIT_DIR"
export VIOLINSENSE_ACE_REPO="$HOME/violinsense/external/extracted/ACE-Step-1.5-main/ACE-Step-1.5-main"
export ACE_STEP_MODEL_PATH="$HOME/violinsense/incoming/Ace-Step1.5"
export VIOLINSENSE_ACE_STEP_PATH="$HOME/violinsense/incoming/Ace-Step1.5"
export VIOLINSENSE_ACE_STEP_PYTHON="$WG_PY"
export MUSICGEN_DEVICE="cpu"
export OMP_NUM_THREADS=8
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 TOKENIZERS_PARALLELISM=false

cleanup() {
  [ -n "$WGPID" ] && kill "$WGPID" 2>/dev/null || true
  [ "$PG_RUNNING" -eq 1 ] && "$HOME/miniconda3/envs/excn-pg/bin/pg_ctl" -D "$PGDATA" stop -m fast >/dev/null 2>&1 || true
  rm -rf "$PGDATA"
  echo "MG_REUSE_DONE rc=$FINAL_RC"
}
trap cleanup EXIT

echo "== 1) job-private PostgreSQL =="
PGDATA="$SLURM_SUBMIT_DIR/pgdata_reuse_$SLURM_JOB_ID"
PW="rr$RANDOM$RANDOM"
"$HOME/miniconda3/envs/excn-pg/bin/initdb" -D "$PGDATA" -U violinsense_test --pwfile=<(echo "$PW") >/dev/null 2>&1
"$HOME/miniconda3/envs/excn-pg/bin/pg_ctl" -D "$PGDATA" -o "-p 54335 -c listen_addresses=127.0.0.1" -l logs/mg_reuse_pg_$SLURM_JOB_ID.log start >/dev/null 2>&1
PG_RUNNING=1
"$HOME/miniconda3/envs/excn-pg/bin/createdb" -h 127.0.0.1 -p 54335 -U violinsense_test violinsense_rr 2>/dev/null
export DATABASE_URL="postgresql://violinsense_test:$PW@127.0.0.1:54335/violinsense_rr"
/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/alembic -c backend/alembic.ini upgrade head >/dev/null 2>&1
[ $? -ne 0 ] && { echo "ALEMBIC_FAIL"; exit 1; }
echo "PG_OK"

echo "== 2) 常驻 worker =="
"$WG_PY" -u backend/workers/musicgen_worker.py > logs/mg_reuse_worker_$SLURM_JOB_ID.log 2>&1 &
WGPID=$!
sleep 3
kill -0 "$WGPID" 2>/dev/null || { echo "WORKER_START_FAIL"; exit 1; }

echo "== 3) 双任务驱动(真实队列, API 级) =="
"$PY" -u scripts/r7/resident_reuse_driver.py
DRIVE_RC=$?

echo "== 4) 判定 =="
WLOG="logs/mg_reuse_worker_$SLURM_JOB_ID.log"
N_LOAD=$(grep -c "services resident-loaded" "$WLOG" || true)
N_GEN=$(grep -c "\[musicgen\] generated" "$WLOG" || true)
echo "resident_loads=$N_LOAD (expect 1)  generations=$N_GEN (expect 2)"
if [ "$DRIVE_RC" -eq 0 ] && [ "$N_LOAD" -eq 1 ] && [ "$N_GEN" -eq 2 ]; then
  echo "RESIDENT_REUSE_PASS"
  grep -E "resident-loaded|generated" "$WLOG"
  FINAL_RC=0
else
  echo "RESIDENT_REUSE_FAIL"
  tail -20 "$WLOG"
fi
exit "$FINAL_RC"
