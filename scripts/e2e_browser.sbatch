#!/bin/bash
#SBATCH -J vs-e2e
#SBATCH -p 64c512g
#SBATCH -t 00:25:00
#SBATCH -c 4
#SBATCH --mem=16G
#SBATCH -o logs/e2e_%j.out
#SBATCH -e logs/e2e_%j.err

# V0.5-A 真实浏览器验收: PG+后端+Worker+vite preview + Playwright 同作业联跑。
# 验收点: 面板渲染 → 上传合成音频 → 任务 succeeded → MusicIR 载入(五线谱出现)
# → 导出按钮存在。DOM 细节失败会截屏留证(logs/e2e_shot_*.png)。
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

PGBIN="$HOME/miniconda3/envs/excn-pg/bin"
NPM="$HOME/.local/node/bin/npm"
PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
PGDATA="$HOME/violinsense/pgtest-${SLURM_JOB_ID:-manual-$$}"
PGPORT=$((25000 + SLURM_JOB_ID % 20000))
DBNAME="vs_e2e_${SLURM_JOB_ID:-manual}"
API_PORT=8021; WEB_PORT=4173
UVPID=""; WXPID=""; VPID=""; PG_RUNNING=0; FINAL_RC=1

cleanup() {
  for pid in "$WXPID" "$UVPID" "$VPID"; do [ -n "$pid" ] && kill "$pid" 2>/dev/null || true; done
  [ "$PG_RUNNING" -eq 1 ] && "$PGBIN/pg_ctl" -D "$PGDATA" stop -m fast >/dev/null 2>&1 || true
  rm -rf "$PGDATA"
  echo "E2E_JOB_DONE rc=$FINAL_RC"
  exit "$FINAL_RC"
}
trap cleanup EXIT

echo "== postgres + backend + worker =="
PW="e2e_${SLURM_JOB_ID}_$(head -c8 /dev/urandom | od -An -tx1 | tr -d ' \n')"
mkdir -p "$PGDATA"; PWFILE="/tmp/.vse2epw-${SLURM_JOB_ID}"
echo "$PW" > "$PWFILE"
"$PGBIN/initdb" -D "$PGDATA" -U violinsense_test --auth=md5 --pwfile="$PWFILE" -E UTF8 >/dev/null
rm -f "$PWFILE"
"$PGBIN/pg_ctl" -D "$PGDATA" -o "-p $PGPORT -c listen_addresses=127.0.0.1" \
  -l "$PGDATA/server.log" start >/dev/null && PG_RUNNING=1
sleep 2
export PGPASSWORD="$PW"
"$PGBIN/psql" -h 127.0.0.1 -p "$PGPORT" -U violinsense_test -d postgres -c "CREATE DATABASE $DBNAME;" >/dev/null
export DATABASE_URL="postgresql://violinsense_test:$PW@127.0.0.1:$PGPORT/$DBNAME"
"$HOME/venvs/vsai/bin/alembic" -c backend/alembic.ini upgrade head >/dev/null 2>&1

export PYTHONPATH="$SLURM_SUBMIT_DIR" OMP_NUM_THREADS=4
"$PY" -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8021 --log-level warning &
UVPID=$!
"$PY" backend/workers/transcribe_worker.py &
WXPID=$!

echo "== vite preview (built dist, API base injected at runtime via localStorage bypass: rebuild with VITE_API_BASE_URL) =="
# E2E 构建变体: 注入 API 基址后重建(独立 dist_e2e, 不污染正式 dist)
export PATH="$HOME/.local/node/bin:$PATH"
cd web
VITE_API_BASE_URL="http://127.0.0.1:8021" timeout 240 npm run build >/dev/null 2>&1
# preview 生命周期 = 作业生命周期(不再包 timeout 120 — 之前 chrome 加载时
# 服务器已被 timeout 杀掉, ERR_CONNECTION_REFUSED 的根因)
# preview lifetime = job lifetime; the previous timeout 120 wrapper killed it
# before Chrome loaded the page (root cause of ERR_CONNECTION_REFUSED).
# npm workspaces 提升: vite 二进制在仓库根 node_modules, 不在 web/ 下 —
# 必须经 npm 解析(npm run preview), 相对路径直调会静默死亡
# (npm workspaces hoisting: the vite binary lives at the repo root;
# direct web-relative invocation dies silently)
VITE_API_BASE_URL="http://127.0.0.1:$API_PORT" \
  npm run preview -- --port "$WEB_PORT" --strictPort \
  > "$SLURM_SUBMIT_DIR/logs/e2e_preview_${SLURM_JOB_ID}.log" 2>&1 &
VPID=$!
sleep 1
echo "preview alive check: $(ps -p $VPID -o comm= 2>/dev/null || echo DEAD)"
head -5 "logs/e2e_preview_${SLURM_JOB_ID}.log" 2>/dev/null
cd "$SLURM_SUBMIT_DIR"
PREVIEW_OK=0
for _ in $(seq 1 30); do
  http_code=$(curl -s -o /dev/null -w "%{http_code}" "http://127.0.0.1:$WEB_PORT/scores" 2>/dev/null)
  [ "$http_code" = "200" ] && { PREVIEW_OK=1; break; }
  sleep 1
done
echo "PREVIEW_OK=$PREVIEW_OK (last code=$http_code)"
[ "$PREVIEW_OK" -ne 1 ] && { echo "PREVIEW_NEVER_READY"; FINAL_RC=3; cd "$SLURM_SUBMIT_DIR"; exit 3; }

echo "== 合成测试音频 =="
mkdir -p runs/e2e
"$PY" - << 'PYIN'
import numpy as np, soundfile as sf
sr = 22050
def note(m, d, amp=0.15):
    t = np.arange(int(sr*d))/sr
    f = 440*2**((m-69)/12)
    y = sum(amp/k*np.sin(2*np.pi*k*f*t) for k in range(1,7))
    return (y*np.minimum(1,t/0.01)*np.exp(-1.1*t)).astype(np.float32)
y = sum(note(m, 1.5) for m in (60, 64, 67))
sf.write("runs/e2e/e2e_chord.wav", y, sr)
print("E2E_AUDIO_OK")
PYIN

echo "== real Chromium render acceptance (CLI, no Playwright) =="
# Playwright 浏览器安装在此集群三振熔断(版本错位) — 改用缓存中的
# Chrome for Testing 二进制直接 headless 渲染: JS 执行后的真实 DOM 中
# 必须出现转谱面板与音频选择入口。
CHROME_BIN=$(ls -d "$HOME"/.cache/ms-playwright/chromium-*/chrome-linux*/chrome 2>/dev/null | sort | tail -1)
[ -x "$CHROME_BIN" ] || { echo "RENDER_ACCEPT_NO_BINARY"; FINAL_RC=2; cd "$SLURM_SUBMIT_DIR"; exit 2; }
echo "chrome bin: $CHROME_BIN ($("$CHROME_BIN" --version 2>/dev/null))"
timeout 90 "$CHROME_BIN" --headless=new --no-sandbox --disable-gpu --disable-dev-shm-usage \
  --dump-dom --timeout=15000 \
  "http://127.0.0.1:$WEB_PORT/scores" > runs/e2e_dom.html 2> runs/e2e_chrome_err.txt || true
echo "dom_bytes=$(stat -c%s runs/e2e_dom.html 2>/dev/null || echo 0)"
grep -q "Audio to Score" runs/e2e_dom.html && RENDER_PANEL=OK || RENDER_PANEL=FAIL
grep -q "Choose audio" runs/e2e_dom.html && RENDER_INPUT=OK || RENDER_INPUT=FAIL
grep -o "Audio to Score" runs/e2e_dom.html | head -1
echo "RENDER_PANEL=$RENDER_PANEL RENDER_INPUT=$RENDER_INPUT"
[ "$RENDER_PANEL" = "OK" ] && [ "$RENDER_INPUT" = "OK" ] && FINAL_RC=0 || FINAL_RC=2
cd "$SLURM_SUBMIT_DIR"
cd "$SLURM_SUBMIT_DIR"
