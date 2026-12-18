#!/bin/bash
#SBATCH -J omni-cpu-e2e
#SBATCH -p 64c512g
#SBATCH -t 01:30:00
#SBATCH -c 16
#SBATCH --mem=128G
#SBATCH -o logs/omni_e2e_%j.out
#SBATCH -e logs/omni_e2e_%j.err

# R6.6 P0-2: AI Maestro × Qwen2.5-Omni 真实音频理解产品闭环 E2E — CPU 异步。
# 浏览器上传 440Hz 正弦测试音 + 频率提问 → POST /omni/analyze 入队
# (job_type="omni")→ 常驻 CPU worker 真实 Thinker 推理(反量化 BF16 副本,
# 冷加载 ~3-5min + 分钟级推理)→ 回答文本回显。判据: 回答非空且含 440。
# 禁 mock; 作业私有 PG + loopback + trap 清理 — 不碰正式库。
# EN: full browser→queue→resident-worker→answer E2E on a verifiable 440Hz
# test tone; honest judgment (non-empty answer mentioning 440), no mocks.
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

NPM="$HOME/.local/node/bin/npm"
PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
CHROME=$(ls -d ~/.cache/ms-playwright/chromium-1248/chrome-linux64/chrome 2>/dev/null | head -1)
PORT=8909
BASE="http://127.0.0.1:${PORT}"
export VITE_API_BASE_URL="$BASE"
UVPID=""; WGPID=""; PGDATA=""; PG_RUNNING=0; FINAL_RC=1

export LD_LIBRARY_PATH="$HOME/.local/lib64:${LD_LIBRARY_PATH:-}"
export PYTHONPATH="$SLURM_SUBMIT_DIR"
export VIOLINSENSE_OMNI_DEQUANT_DIR="$HOME/violinsense/incoming/Qwen2.5-Omni-7B-AWQ-dequant-bf16"
export HF_HUB_OFFLINE=1
export TRANSFORMERS_OFFLINE=1
export TOKENIZERS_PARALLELISM=false
export OMP_NUM_THREADS=8

cleanup() {
  [ -n "$WGPID" ] && kill "$WGPID" 2>/dev/null || true
  [ -n "$UVPID" ] && kill "$UVPID" 2>/dev/null || true
  [ "$PG_RUNNING" -eq 1 ] && "$HOME/miniconda3/envs/excn-pg/bin/pg_ctl" -D "$PGDATA" stop -m fast >/dev/null 2>&1 || true
  rm -rf "$PGDATA"
  echo "OMNI_E2E_DONE rc=$FINAL_RC"
}
trap cleanup EXIT

echo "== 1) frontend build(强制构建当前源码) =="
export VIOLINSENSE_DIST_DIR="$SLURM_SUBMIT_DIR/web/dist"
cd web && "$NPM" run build > ../logs/omni_build_$SLURM_JOB_ID.log 2>&1
BUILD_RC=$?
cd "$SLURM_SUBMIT_DIR"
[ $BUILD_RC -ne 0 ] && { echo "BUILD_FAIL"; tail -5 logs/omni_build_$SLURM_JOB_ID.log; exit 1; }
echo "BUILD_OK"

echo "== 2) 440Hz 测试音(合成测试信号, 如实标注) =="
WAV="/tmp/omni_test_440hz_$SLURM_JOB_ID.wav"
/dssg/home/acct-lyannan/cyrus.liu/venvs/vsace/bin/python -c "
import numpy as np, soundfile as sf
t = np.arange(int(5*16000)) / 16000.0
sf.write('$WAV', (0.3*np.sin(2*np.pi*440*t)).astype('float32'), 16000)
print('WAV_OK', '$WAV')
" || { echo "WAV_FAIL"; exit 1; }

echo "== 3) job-private PostgreSQL =="
PGDATA="$SLURM_SUBMIT_DIR/pgdata_omni_$SLURM_JOB_ID"
PW="omni$RANDOM$RANDOM"
"$HOME/miniconda3/envs/excn-pg/bin/initdb" -D "$PGDATA" -U violinsense_test --pwfile=<(echo "$PW") >/dev/null 2>&1
"$HOME/miniconda3/envs/excn-pg/bin/pg_ctl" -D "$PGDATA" -o "-p 54334 -c listen_addresses=127.0.0.1" -l logs/omni_pg_$SLURM_JOB_ID.log start >/dev/null 2>&1
PG_RUNNING=1
"$HOME/miniconda3/envs/excn-pg/bin/createdb" -h 127.0.0.1 -p 54334 -U violinsense_test violinsense_omni 2>/dev/null
export DATABASE_URL="postgresql://violinsense_test:$PW@127.0.0.1:54334/violinsense_omni"
cd "$SLURM_SUBMIT_DIR"
/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/alembic -c backend/alembic.ini upgrade head >/dev/null 2>&1
ALEMBIC_RC=$?
echo "ALEMBIC_RC=$ALEMBIC_RC"
[ "$ALEMBIC_RC" -ne 0 ] && { echo "ALEMBIC_FAIL"; exit 1; }

echo "== 4) uvicorn(loopback) =="
"$PY" -m uvicorn backend.app.main:app --host 127.0.0.1 --port $PORT --log-level warning \
  > logs/omni_uvicorn_$SLURM_JOB_ID.log 2>&1 &
UVPID=$!
for i in $(seq 1 30); do curl -s "$BASE/api/v1/health" >/dev/null 2>&1 && break; sleep 2; done
curl -s "$BASE/api/v1/health" >/dev/null || { echo "UVICORN_FAIL"; exit 1; }
curl -s "$BASE/api/v1/omni/capability" | grep -q '"available"' || { echo "OMNI_CAPABILITY_UNAVAILABLE"; exit 1; }
echo "UVICORN_OK"

echo "== 5) omni worker(真实 Qwen2.5-Omni, CPU, 常驻) =="
/dssg/home/acct-lyannan/cyrus.liu/venvs/vsace/bin/python -u backend/workers/omni_worker.py > logs/omni_worker_$SLURM_JOB_ID.log 2>&1 &
WGPID=$!
sleep 3
kill -0 "$WGPID" 2>/dev/null || { echo "WORKER_START_FAIL"; tail -5 logs/omni_worker_$SLURM_JOB_ID.log; exit 1; }
echo "WORKER_STARTED"

echo "== 6) browser E2E =="
cd web
CHROMIUM_PATH="$CHROME" E2E_BASE="$BASE" E2E_OMNI_WAV="$WAV" \
  E2E_SHOT="/tmp/omni_failure_$SLURM_JOB_ID.png" \
  node tests/e2e/omni.mjs && FINAL_RC=0 || { FINAL_RC=1; echo "OMNI_FAILED"; }
cd "$SLURM_SUBMIT_DIR"

echo "== 7) worker 产物核查 =="
grep -E "\[omni-worker\]" logs/omni_worker_$SLURM_JOB_ID.log | head -3
grep -qE "answered [0-9]+ chars" logs/omni_worker_$SLURM_JOB_ID.log && echo "OMNI_ANSWER_RECORDED" || echo "OMNI_ANSWER_MISSING"
exit "$FINAL_RC"
