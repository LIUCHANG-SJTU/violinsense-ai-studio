#!/bin/bash
#SBATCH -J r7b-loop-a
#SBATCH -p 64c512g
#SBATCH -t 00:30:00
#SBATCH -c 8
#SBATCH --mem=32G
#SBATCH -o logs/r7b_a_%j.out
#SBATCH -e logs/r7b_a_%j.err

# R7.0 B 线闭环 (a): 生成 → 下载 → Workspace 保存 → Smart Score 转谱。
# 骨架同 musicgen_e2e_cpu.sbatch 1-3 步(作业私有 PG + loopback uvicorn),
# 但不跑 ACE/Omni worker(PI R7.0 约束); 转谱腿跑真实 Basic Pitch worker
# (vsai 解释器 + onnxruntime + external/extracted 源码包)。
# EN: R7.0 line-B cross-module loop (a) on a job-private PG + loopback API.
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

PORT=8921
BASE="http://127.0.0.1:${PORT}"
PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
PGDATA=""; PG_RUNNING=0; UVPID=""; WGPID=""; FINAL_RC=1

export VIOLINSENSE_DATA_DIR="$SLURM_SUBMIT_DIR/r7b_data_loop_a_$SLURM_JOB_ID"
export VIOLINSENSE_SOUNDFONT_PATH="$HOME/violinsense/assets/soundfonts/GeneralUser-GS.sf2"
export VIOLINSENSE_SF2="$HOME/violinsense/assets/soundfonts/GeneralUser-GS.sf2"
export PYTHONPATH="$SLURM_SUBMIT_DIR"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 TOKENIZERS_PARALLELISM=false OMP_NUM_THREADS=8

cleanup() {
  [ -n "$WGPID" ] && kill "$WGPID" 2>/dev/null || true
  [ -n "$UVPID" ] && kill "$UVPID" 2>/dev/null || true
  [ "$PG_RUNNING" -eq 1 ] && "$HOME/miniconda3/envs/excn-pg/bin/pg_ctl" -D "$PGDATA" stop -m fast >/dev/null 2>&1 || true
  rm -rf "$PGDATA"
  echo "R7B_LOOP_A_DONE rc=$FINAL_RC"
  exit "$FINAL_RC"
}
trap cleanup EXIT

echo "== 1) job-private PostgreSQL =="
PGDATA="$SLURM_SUBMIT_DIR/pgdata_r7ba_$SLURM_JOB_ID"
PW="r7ba$RANDOM$RANDOM"
"$HOME/miniconda3/envs/excn-pg/bin/initdb" -D "$PGDATA" -U violinsense_test --pwfile=<(echo "$PW") >/dev/null 2>&1
"$HOME/miniconda3/envs/excn-pg/bin/pg_ctl" -D "$PGDATA" -o "-p 54331 -c listen_addresses=127.0.0.1" -l logs/r7ba_pg_$SLURM_JOB_ID.log start >/dev/null 2>&1
PG_RUNNING=1
"$HOME/miniconda3/envs/excn-pg/bin/createdb" -h 127.0.0.1 -p 54331 -U violinsense_test violinsense_r7ba 2>/dev/null
export DATABASE_URL="postgresql://violinsense_test:$PW@127.0.0.1:54331/violinsense_r7ba"
"$PY" -m alembic -c backend/alembic.ini upgrade head
ALEMBIC_RC=$?
echo "ALEMBIC_RC=$ALEMBIC_RC"
[ "$ALEMBIC_RC" -ne 0 ] && { echo "ALEMBIC_FAIL — 缺表即 500, 禁止继续"; exit 1; }

echo "== 2) uvicorn(loopback) =="
"$PY" -m uvicorn backend.app.main:app --host 127.0.0.1 --port $PORT --log-level warning \
  > logs/r7ba_uvicorn_$SLURM_JOB_ID.log 2>&1 &
UVPID=$!
for i in $(seq 1 30); do curl -s "$BASE/api/v1/health" >/dev/null 2>&1 && break; sleep 2; done
curl -s "$BASE/api/v1/health" >/dev/null || { echo "UVICORN_FAIL"; exit 1; }
echo "UVICORN_OK"

echo "== 3) Basic Pitch transcription worker(真实 ONNX 推理) =="
"$PY" -u backend/workers/transcribe_worker.py > logs/r7ba_bpworker_$SLURM_JOB_ID.log 2>&1 &
WGPID=$!
sleep 5
kill -0 "$WGPID" 2>/dev/null || { echo "BP_WORKER_START_FAIL"; tail -20 logs/r7ba_bpworker_$SLURM_JOB_ID.log; exit 1; }
echo "BP_WORKER_STARTED"

echo "== 4) loop (a) API E2E =="
"$PY" scripts/r7b/loop_a_transcribe_e2e.py "$BASE" /tmp && FINAL_RC=0 || FINAL_RC=1

echo "== 5) worker 证据 =="
grep -E "\[worker\]" logs/r7ba_bpworker_$SLURM_JOB_ID.log | head -3
exit "$FINAL_RC"
