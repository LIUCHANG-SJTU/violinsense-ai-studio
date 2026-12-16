#!/bin/bash
#SBATCH -J ss-e2e
#SBATCH -p 64c512g
#SBATCH -t 00:50:00
#SBATCH -c 4
#SBATCH --mem=16G
#SBATCH -o logs/ss_e2e_%j.out
#SBATCH -e logs/ss_e2e_%j.err

# Smart Score Studio 真实验收(R5 Agent X):
#   A: 音频→Basic Pitch 转录→编辑→播放→Workspace 保存→重开→导出
#   B: 乐谱图片→Audiveris OMR→MusicIR→Piano Roll→纠错→导出
#   C: MIDI 导入→声部编辑→服务器编配→播放→FluidSynth 渲染
# 附: Transkun 钢琴转录 API 级真实推理检查(同一异步队列)。
# 全部 loopback(127.0.0.1), 作业私有 PG, trap 清理 — 不碰正式库/不公开暴露。
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
NPM="$HOME/.local/node/bin/npm"
CHROME=$(ls -d ~/.cache/ms-playwright/chromium-1248/chrome-linux64/chrome 2>/dev/null | head -1)
PORT=8907
BASE="http://127.0.0.1:${PORT}"
UVPID=""; TXPID=""; SSPID=""; PG_RUNNING=0; FINAL_RC=1

# 引擎资产环境(与 e2e_ensemble / fluidsynth_*.sbatch 同配方)
export LD_LIBRARY_PATH="$HOME/.local/lib64:${LD_LIBRARY_PATH:-}"
export VIOLINSENSE_SOUNDFONT_PATH="$HOME/violinsense/assets/soundfonts/GeneralUser-GS.sf2"
export VIOLINSENSE_SF2="$HOME/violinsense/assets/soundfonts/GeneralUser-GS.sf2"
export VIOLINSENSE_AUDIVERIS_JAVA="$HOME/miniconda3/envs/jdk25/bin/java"
export PYTHONPATH="$SLURM_SUBMIT_DIR"
export OMP_NUM_THREADS=4

cleanup() {
  [ -n "$SSPID" ] && kill "$SSPID" 2>/dev/null || true
  [ -n "$TXPID" ] && kill "$TXPID" 2>/dev/null || true
  [ -n "$UVPID" ] && kill "$UVPID" 2>/dev/null || true
  [ "$PG_RUNNING" -eq 1 ] && "$HOME/miniconda3/envs/excn-pg/bin/pg_ctl" -D "$PGDATA" stop -m fast >/dev/null 2>&1 || true
  rm -rf "$PGDATA"
  echo "SCORE_STUDIO_E2E_DONE rc=$FINAL_RC"
  exit "$FINAL_RC"
}
trap cleanup EXIT

echo "== 1) frontend build(每次验收强制构建当前源码) =="
# VITE_API_BASE_URL 编译期指向 loopback — 浏览器端 backendHealth 探测依赖
# 显式 base(probeBackendHealth 对空 base 返回 null, 页面会诚实显示未连接)
# Build-time VITE_API_BASE_URL pinned to loopback: probeBackendHealth returns
# null for an empty base, so the page would honestly show "not connected".
export VITE_API_BASE_URL="$BASE"
(cd web && "$NPM" run build -- --outDir "dist_ss_$SLURM_JOB_ID" --emptyOutDir) > logs/ss_e2e_fe_$SLURM_JOB_ID.log 2>&1
export VIOLINSENSE_DIST_DIR="$SLURM_SUBMIT_DIR/web/dist_ss_$SLURM_JOB_ID"
FE_RC=$?
tail -3 logs/ss_e2e_fe_$SLURM_JOB_ID.log
[ "$FE_RC" = "0" ] || { echo "FRONTEND_BUILD_FAILED rc=$FE_RC"; exit 1; }

echo "== 2) job-private postgres =="
PGBIN="$HOME/miniconda3/envs/excn-pg/bin"
PGDATA="$HOME/violinsense/pgtest-ss-${SLURM_JOB_ID:-manual-$$}"
PGPORT=$((24000 + SLURM_JOB_ID % 20000))
DBNAME="vs_ss_${SLURM_JOB_ID:-manual}"
PW="ss_${SLURM_JOB_ID}_$(head -c8 /dev/urandom | od -An -tx1 | tr -d ' \n')"
PWFILE="/tmp/.vsspw-${SLURM_JOB_ID}"
mkdir -p "$PGDATA"; echo "$PW" > "$PWFILE"
"$PGBIN/initdb" -D "$PGDATA" -U violinsense_test --auth=md5 --pwfile="$PWFILE" -E UTF8 >/dev/null
rm -f "$PWFILE"
"$PGBIN/pg_ctl" -D "$PGDATA" -o "-p $PGPORT -c listen_addresses=127.0.0.1" \
  -l "$PGDATA/server.log" start >/dev/null && PG_RUNNING=1
sleep 2
export PGPASSWORD="$PW"
"$PGBIN/psql" -h 127.0.0.1 -p "$PGPORT" -U violinsense_test -d postgres -c "CREATE DATABASE $DBNAME;" >/dev/null
export DATABASE_URL="postgresql://violinsense_test:$PW@127.0.0.1:$PGPORT/$DBNAME"
"$HOME/venvs/vsai/bin/alembic" -c backend/alembic.ini upgrade head >/dev/null 2>&1
echo "ALEMBIC_RC=$?"

echo "== 3) uvicorn(loopback) =="
"$PY" -m uvicorn backend.app.main:app --host 127.0.0.1 --port $PORT --log-level info \
  > logs/ss_e2e_uvicorn_$SLURM_JOB_ID.log 2>&1 &
UVPID=$!
UP=0
for _ in $(seq 1 40); do
  curl -sf "$BASE/api/v1/health" >/dev/null 2>&1 && { UP=1; break; }
  sleep 1
done
[ "$UP" = "1" ] || { echo "BACKEND_NOT_UP"; tail -20 logs/ss_e2e_uvicorn_$SLURM_JOB_ID.log; exit 1; }
echo "BACKEND_UP"

echo "== 4) workers(Basic Pitch + Score Studio OMR/Transkun) =="
"$PY" backend/workers/transcribe_worker.py > logs/ss_e2e_txworker_$SLURM_JOB_ID.log 2>&1 &
TXPID=$!
"$PY" backend/workers/score_studio_worker.py > logs/ss_e2e_ssworker_$SLURM_JOB_ID.log 2>&1 &
SSPID=$!
sleep 3
echo "workers launched tx=$TXPID ss=$SSPID"

echo "== 5) fixtures =="
# 本节点无 SLURM_TMPDIR(set -u 会直接炸) — 用作业级 /tmp 目录(有界, 作业结束随节点回收)
# This cluster does not export SLURM_TMPDIR (set -u would abort) — use a
# job-scoped /tmp directory instead.
FIX="/tmp/ss_fix_${SLURM_JOB_ID}"; mkdir -p "$FIX"
E2E_WAV="$SLURM_SUBMIT_DIR/backend/tests/fixtures/a4_440_sine.wav"
E2E_PNG="$HOME/violinsense/external/extracted/audiveris-master/audiveris-master/data/examples/cucaracha.png"
cat > "$FIX/gen_midi.py" <<'PYEOF'
# 验收 C 用 MIDI fixture(pretty_midi 真实生成, 双轨声部)
import pretty_midi, numpy as np
pm = pretty_midi.PrettyMIDI(initial_tempo=96)
mel = pretty_midi.Instrument(program=40)
for i, (p, d) in enumerate([(72,0.5),(74,0.5),(76,1.0),(74,0.5),(72,0.5),(69,2.0)]):
    mel.notes.append(pretty_midi.Note(velocity=88, pitch=p, start=i*0.5, end=i*0.5+d))
bass = pretty_midi.Instrument(program=0)
for i, p in enumerate([48, 53, 55, 48]):
    bass.notes.append(pretty_midi.Note(velocity=80, pitch=p, start=i*1.0, end=i*1.0+0.9))
pm.instruments.extend([mel, bass])
pm.write(f"{__import__('os').environ['FIX']}/ac.mid")
print("MIDI_FIXTURE_OK")
PYEOF
FIX="$FIX" "$PY" "$FIX/gen_midi.py" || exit 1
E2E_MIDI="$FIX/ac.mid"
[ -f "$E2E_WAV" ] || { echo "MISSING_WAV $E2E_WAV"; exit 1; }
[ -f "$E2E_PNG" ] || { echo "MISSING_PNG $E2E_PNG"; exit 1; }
echo "fixtures ready: wav=$E2E_WAV png=$E2E_PNG midi=$E2E_MIDI"

echo "== 6) browser E2E A/B/C =="
FAIL=0
cd web
CHROMIUM_PATH="$CHROME" E2E_BASE="$BASE" E2E_WAV="$E2E_WAV" \
  E2E_SHOT="/tmp/ss_a_failure_$SLURM_JOB_ID.png" \
  node tests/e2e/score-studio-a.mjs || { echo "A_FAILED"; FAIL=1; }
CHROMIUM_PATH="$CHROME" E2E_BASE="$BASE" E2E_PNG="$E2E_PNG" \
  E2E_SHOT="/tmp/ss_b_failure_$SLURM_JOB_ID.png" \
  node tests/e2e/score-studio-b.mjs || { echo "B_FAILED"; FAIL=1; }
CHROMIUM_PATH="$CHROME" E2E_BASE="$BASE" E2E_MIDI="$E2E_MIDI" \
  E2E_SHOT="/tmp/ss_c_failure_$SLURM_JOB_ID.png" \
  node tests/e2e/score-studio-c.mjs || { echo "C_FAILED"; FAIL=1; }
cd "$SLURM_SUBMIT_DIR"

echo "== 7) Transkun 钢琴转录 API 级真实推理检查 =="
# 提交 WAV(Worker 转 MP3)→ 轮询到终态; 如实打印耗时/音符数/置信度标注
# heredoc python 需要 E2E_BASE/E2E_WAV — 显式传入(上轮 KeyError 教训)
# Export env explicitly for the heredoc python (previous run: KeyError).
TK_RES=$(E2E_BASE="$BASE" E2E_WAV="$E2E_WAV" "$PY" - <<'PYEOF'
import json, os, time, urllib.request, uuid
BASE = os.environ["E2E_BASE"]
wav = os.environ["E2E_WAV"]
boundary = uuid.uuid4().hex
with open(wav, "rb") as f:
    payload = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; "
               f"filename=\"a4.wav\"\r\nContent-Type: audio/wav\r\n\r\n").encode() + f.read() + \
              f"\r\n--{boundary}--\r\n".encode()
req = urllib.request.Request(
    BASE + "/api/v1/score-studio-ext/piano-transcribe-jobs", data=payload, method="POST",
    headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
body = json.loads(urllib.request.urlopen(req, timeout=60).read())
job_id = body["job_id"]
print("SUBMITTED", job_id, flush=True)
t0 = time.monotonic()
deadline = t0 + 1500   # 25 min 上限(CPU 推理)
status = "queued"
while time.monotonic() < deadline:
    j = json.loads(urllib.request.urlopen(f"{BASE}/api/v1/score-studio-ext/jobs/{job_id}", timeout=60).read())
    status = j["status"]
    if status in ("succeeded", "failed", "dead_letter", "cancelled"):
        break
    time.sleep(5)
elapsed = round(time.monotonic() - t0, 1)
if status == "succeeded":
    print(f"TRANSKUN_OK elapsed={elapsed}s n_notes={j['result']['n_notes']} "
          f"confidence={j['result']['confidence']} note={j['result']['confidence_note']}")
else:
    print(f"TRANSKUN_BLOCKED status={status} elapsed={elapsed}s err={str(j.get('error_message'))[:300]}")
PYEOF
)
echo "$TK_RES"
# 诚实裁决: 只有 succeeded 才算通过; BLOCKED 记录但不冒充成功
echo "$TK_RES" | grep -q "TRANSKUN_OK" || { echo "TRANSKUN_CHECK_NOT_PASSED"; FAIL=1; }

FINAL_RC=$FAIL
exit $FAIL
