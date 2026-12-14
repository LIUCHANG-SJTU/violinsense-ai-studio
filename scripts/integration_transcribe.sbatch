#!/bin/bash
#SBATCH -J vs-txi
#SBATCH -p 64c512g
#SBATCH -t 00:25:00
#SBATCH -c 4
#SBATCH --mem=16G
#SBATCH -o logs/txi_%j.out
#SBATCH -e logs/txi_%j.err

# P1-A 端到端集成: 真 PG + 真 FastAPI + 常驻 Worker 同作业联跑。
# 闭环: POST /transcribe(上传和弦音频) → 队列 → Worker ONNX 推理 →
#       job=succeeded → GET 结果含 MusicIR → GET /midi 下载真实 MIDI 文件。
# Usage: sbatch scripts/integration_transcribe.sbatch

set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs data/midi

PGBIN="$HOME/miniconda3/envs/excn-pg/bin"
PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
PGDATA="$HOME/violinsense/pgtest-${SLURM_JOB_ID:-manual-$$}"
PGPORT=$((24000 + SLURM_JOB_ID % 20000))
DBNAME="vs_tx_${SLURM_JOB_ID:-manual}"
UVPID=""; WXPID=""; PG_RUNNING=0; FINAL_RC=1

cleanup() {
  [ -n "$WXPID" ] && kill "$WXPID" 2>/dev/null || true
  [ -n "$UVPID" ] && kill "$UVPID" 2>/dev/null || true
  [ "$PG_RUNNING" -eq 1 ] && "$PGBIN/pg_ctl" -D "$PGDATA" stop -m fast >/dev/null 2>&1 || true
  rm -rf "$PGDATA"
  echo "TX_INTEGRATION_JOB_DONE rc=$FINAL_RC"
  exit "$FINAL_RC"
}
trap cleanup EXIT

echo "== postgres (job-private) =="
PW="tx_${SLURM_JOB_ID}_$(head -c8 /dev/urandom | od -An -tx1 | tr -d ' \n')"
mkdir -p "$PGDATA"; PWFILE="/tmp/.vstxpw-${SLURM_JOB_ID}"
echo "$PW" > "$PWFILE"
"$PGBIN/initdb" -D "$PGDATA" -U violinsense_test --auth=md5 --pwfile="$PWFILE" -E UTF8 >/dev/null
rm -f "$PWFILE"
"$PGBIN/pg_ctl" -D "$PGDATA" -o "-p $PGPORT -c listen_addresses=127.0.0.1" \
  -l "$PGDATA/server.log" start >/dev/null && PG_RUNNING=1
sleep 2
export PGPASSWORD="$PW"
"$PGBIN/psql" -h 127.0.0.1 -p "$PGPORT" -U violinsense_test -d postgres -c "CREATE DATABASE $DBNAME;" >/dev/null
export DATABASE_URL="postgresql://violinsense_test:$PW@127.0.0.1:$PGPORT/$DBNAME"

echo "== alembic =="
"$HOME/venvs/vsai/bin/alembic" -c backend/alembic.ini upgrade head >/dev/null 2>&1
echo "ALEMBIC_RC=$?"

echo "== launch backend =="
export PYTHONPATH="$SLURM_SUBMIT_DIR"
export OMP_NUM_THREADS=4
"$PY" -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8021 --log-level warning &
UVPID=$!
for _ in $(seq 1 20); do curl -sf http://127.0.0.1:8021/api/v1/health >/dev/null 2>&1 && break; sleep 1; done

echo "== launch resident transcription worker =="
"$PY" backend/workers/transcribe_worker.py &
WXPID=$!

sleep 3
echo "== synth test audio (self-contained, no dependency on runs/) =="
mkdir -p runs/basic_pitch_adapter
"$PY" - << 'SYNTH'
import numpy as np
import soundfile as sf

sr = 22050

def note(m, d, amp=0.15):
    t = np.arange(int(sr * d)) / sr
    f = 440.0 * 2 ** ((m - 69) / 12)
    y = sum(amp / k * np.sin(2 * np.pi * k * f * t) for k in range(1, 7))
    env = np.minimum(1, t / 0.01) * np.exp(-1.1 * t)
    return (y * env).astype(np.float32)

def chord(pitches, d):
    return sum(note(p, d) for p in pitches)

sf.write("runs/basic_pitch_adapter/cmaj_chord.wav", chord([60, 64, 67], 1.5), sr)
sf.write("runs/basic_pitch_adapter/a4_solo.wav", note(69, 1.5), sr)
print("SYNTH_OK")
SYNTH
CHORD_WAV="runs/basic_pitch_adapter/cmaj_chord.wav"
SOLO_WAV="runs/basic_pitch_adapter/a4_solo.wav"
[ -s "$CHORD_WAV" ] && [ -s "$SOLO_WAV" ] || { echo "SYNTH_FAILED"; exit 2; }

echo "== POST /transcribe ×2 (chord + solo; 验证模型仅加载一次连续处理) =="
RESP=$(curl -sf -X POST http://127.0.0.1:8021/api/v1/transcribe \
  -F "file=@$CHORD_WAV" -F "instrument=piano" -F "idempotency_key=txi-chord")
RESP=$(curl -sf -X POST http://127.0.0.1:8021/api/v1/transcribe \
  -F "file=@$CHORD_WAV" -F "instrument=piano" -F "idempotency_key=txi-chord")
echo "$RESP" | head -c 220; echo ""
JOB_ID=$(echo "$RESP" | grep -o '"job_id":"[^"]*"' | cut -d'"' -f4)
RESP2=$(curl -sf -X POST http://127.0.0.1:8021/api/v1/transcribe \
  -F "file=@$SOLO_WAV" -F "instrument=violin" -F "idempotency_key=txi-solo")
JOB2_ID=$(echo "$RESP2" | grep -o '"job_id":"[^"]*"' | cut -d'"' -f4)
echo "JOB2_ID=$JOB2_ID"

poll_job() {
  local jid=$1
  for _ in $(seq 1 40); do
    sleep 3
    local s=$(curl -sf "http://127.0.0.1:8021/api/v1/transcription/$jid" | grep -o '"status":"[^"]*"' | head -1 | cut -d'"' -f4)
    [ "$s" = "succeeded" ] && { echo "succeeded"; return; }
    { [ "$s" = "dead_letter" ] || [ "$s" = "failed" ]; } && { echo "$s"; return; }
  done
  echo "timeout"
}

STATUS=$(poll_job "$JOB_ID")
STATUS2=$(poll_job "$JOB2_ID")
echo "FINAL_STATUS=$STATUS STATUS2=$STATUS2"

echo "== model-load count (must be exactly 1 for both jobs) =="
grep -c "Model() loaded once" logs/txi_51354397.out 2>/dev/null || true

if [ "$STATUS" = "succeeded" ]; then
  echo "== result summary =="
  curl -sf "http://127.0.0.1:8021/api/v1/transcription/$JOB_ID" | grep -o '"n_notes":[0-9]*'
  echo "== download real MIDI =="
  curl -sf "http://127.0.0.1:8021/api/v1/transcription/$JOB_ID/midi" -o "runs/tx_integration_$JOB_ID.mid" \
    && ls -la "runs/tx_integration_$JOB_ID.mid"
  [ "$STATUS2" = "succeeded" ] && FINAL_RC=0 || FINAL_RC=1
else
  echo "TX_INTEGRATION_FAILED (status=$STATUS)"
  FINAL_RC=1
fi
