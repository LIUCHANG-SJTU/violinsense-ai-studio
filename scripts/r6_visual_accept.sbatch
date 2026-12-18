#!/bin/bash
#SBATCH -J r6-visual
#SBATCH -p 64c512g
#SBATCH -t 01:05:00
#SBATCH -c 4
#SBATCH --mem=24G
#SBATCH -o logs/r6_visual_%j.out
#SBATCH -e logs/r6_visual_%j.err

# ViolinSense V1.0 R6 — P1 旗舰视觉与用户体验终验 harness(Agent C)。
# ViolinSense V1.0 R6 — P1 flagship visual & UX acceptance harness.
#
# 范围 (Scope): 修复前任 release_visual.sbatch 的两处 harness 缺陷 —
#   ① PG/uvicorn 生命周期: uvicorn 依赖的 PG 必须活过整个验收窗口,
#      清理顺序改为 worker→uvicorn→等待进程真正退出→才停 PG(根除
#      psycopg.errors.AdminShutdown 被记到验收头上的伪缺陷);
#   ② alembic 调用方式: 必须带 -c backend/alembic.ini(其 script_location
#      才能解析; 前任 `python -m alembic upgrade head` 在仓库根找不到配置,
#      RC=255 却未检查导致表全缺)。alembic.ini 本身不改动(归 Agent B);
#      若 alembic 仍失败, harness 侧用 schema.sql 直接建表兜底, 保证
#      数据承载页(workspace/inference_jobs)可验收。
# Scope: fixes two harness defects of the predecessor release_visual.sbatch —
#   (1) PG/uvicorn lifecycle: PG must outlive the whole acceptance window;
#       teardown order is worker→uvicorn→wait-for-exit→then stop PG (kills the
#       bogus AdminShutdown failure mode); (2) alembic must be invoked with
#       -c backend/alembic.ini (predecessor ran bare `python -m alembic
#       upgrade head`, got RC=255 and never checked it, so no tables existed).
#       alembic.ini itself is NOT modified (that is Agent B's lane); if
#       alembic still fails, the harness falls back to applying schema.sql.
#
# 验收内容: 11 契约页 ×(真实按钮状态变化/三态/testid/0 console.error/
#   dark-light 双主题/1280-1024 响应式)+ Piano Roll 音符矩形/真实波形/走带。
# 全部 loopback, 作业私有 PG, GPFS 产出(截图仓库外, JSON 入库)。
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
NPM="$HOME/.local/node/bin/npm"
PGBIN="$HOME/miniconda3/envs/excn-pg/bin"
CHROME=$(ls -d ~/.cache/ms-playwright/chromium-1248/chrome-linux64/chrome 2>/dev/null | head -1)
PORT=8919
BASE="http://127.0.0.1:${PORT}"
UVPID=""; TXPID=""; MGPID=""; PG_RUNNING=0; FINAL_RC=1

# 引擎资产环境(与 R5 score_studio_e2e 同配方)
export LD_LIBRARY_PATH="$HOME/.local/lib64:${LD_LIBRARY_PATH:-}"
export VIOLINSENSE_SOUNDFONT_PATH="$HOME/violinsense/assets/soundfonts/GeneralUser-GS.sf2"
export VIOLINSENSE_SF2="$HOME/violinsense/assets/soundfonts/GeneralUser-GS.sf2"
export VIOLINSENSE_AUDIVERIS_JAVA="$HOME/miniconda3/envs/jdk25/bin/java"
export PYTHONPATH="$SLURM_SUBMIT_DIR"
export OMP_NUM_THREADS=4

cleanup() {
  # 生命周期契约: 先杀验收依赖进程, 等 uvicorn 真正退出后再停 PG —
  # 顺序与前任相反的缺陷点(in-flight 请求被打穿 → AdminShutdown)。
  # Lifecycle contract: kill dependents first, WAIT for uvicorn to fully
  # exit, only then stop PG (the predecessor killed PG under in-flight
  # requests → psycopg.errors.AdminShutdown).
  [ -n "$TXPID" ] && kill "$TXPID" 2>/dev/null || true
  [ -n "$MGPID" ] && kill "$MGPID" 2>/dev/null || true
  if [ -n "$UVPID" ]; then
    kill "$UVPID" 2>/dev/null || true
    for _ in $(seq 1 40); do
      kill -0 "$UVPID" 2>/dev/null || break
      sleep 0.5
    done
    kill -9 "$UVPID" 2>/dev/null || true
  fi
  if [ "$PG_RUNNING" -eq 1 ]; then
    "$PGBIN/pg_ctl" -D "$PGDATA" stop -m fast >/dev/null 2>&1 || true
  fi
  [ -n "${PGDATA:-}" ] && rm -rf "$PGDATA"
  [ -n "${R6_TMP:-}" ] && rm -rf "$R6_TMP"
  echo "R6_VISUAL_DONE rc=$FINAL_RC"
  exit "$FINAL_RC"
}
trap cleanup EXIT INT TERM

echo "== 0) 依赖预检(node_modules / chromium / fixture) =="
# 工作树无 node_modules → 复用 R5 执行树(符号链接; 失败再实体拷贝兜底)
# Worktree lacks node_modules → reuse the R5 exec tree via symlink.
if [ ! -d "$SLURM_SUBMIT_DIR/node_modules" ]; then
  ln -s "$HOME/violinsense/r5_exec/integ/node_modules" "$SLURM_SUBMIT_DIR/node_modules"
fi
[ -d "$SLURM_SUBMIT_DIR/node_modules/playwright" ] || { echo "NO_PLAYWRIGHT_MODULE"; exit 1; }
[ -n "$CHROME" ] || { echo "NO_CHROMIUM"; exit 1; }
E2E_WAV="$SLURM_SUBMIT_DIR/backend/tests/fixtures/a4_440_sine.wav"
[ -f "$E2E_WAV" ] || { echo "MISSING_WAV"; exit 1; }

R6_TMP="/tmp/r6_fix_${SLURM_JOB_ID}"; mkdir -p "$R6_TMP"
# 乱码文件: 触发真实错误态(非 0 字节, 是合法路径但非法音频内容)
# Garbage file: valid path, invalid audio content → real error path.
head -c 4096 /dev/urandom > "$R6_TMP/garbage.wav"
R6_GARBAGE="$R6_TMP/garbage.wav"

echo "== 1) frontend build(每次验收强制构建当前源码, 禁复用旧 dist) =="
export VITE_API_BASE_URL="$BASE"
# 离线验收契约: 关闭字体 CDN 尝试(fetch 的浏览器级失败日志会污染 0 console.error)
# Offline contract: disable font CDN attempts (browser-level fetch failure
# logs would pollute the "0 console.error" assertion).
export VITE_FONT_CDN=off
(cd web && "$NPM" run build -- --outDir "dist_r6_$SLURM_JOB_ID" --emptyOutDir) \
  > logs/r6_fe_$SLURM_JOB_ID.log 2>&1
FE_RC=$?
tail -3 logs/r6_fe_$SLURM_JOB_ID.log
[ "$FE_RC" = "0" ] || { echo "FRONTEND_BUILD_FAILED rc=$FE_RC"; exit 1; }
export VIOLINSENSE_DIST_DIR="$SLURM_SUBMIT_DIR/web/dist_r6_$SLURM_JOB_ID"

echo "== 2) job-private PG(活过整个验收窗口) =="
PGDATA="$HOME/violinsense/r6c/pgdata_r6_$SLURM_JOB_ID"
PGPORT=$((35000 + SLURM_JOB_ID % 3000))
DBNAME="vs_r6_$SLURM_JOB_ID"
PW="r6_${SLURM_JOB_ID}_pw"
PWFILE="/tmp/.r6pw-$SLURM_JOB_ID"
mkdir -p "$PGDATA"; echo "$PW" > "$PWFILE"
"$PGBIN/initdb" -D "$PGDATA" -U violinsense_test --auth=md5 --pwfile="$PWFILE" -E UTF8 >/dev/null
rm -f "$PWFILE"
"$PGBIN/pg_ctl" -D "$PGDATA" -o "-p $PGPORT -c listen_addresses=127.0.0.1" \
  -l "$PGDATA/server.log" start >/dev/null && PG_RUNNING=1
sleep 2
export PGPASSWORD="$PW"
"$PGBIN/createdb" -h 127.0.0.1 -p "$PGPORT" -U violinsense_test "$DBNAME"
export DATABASE_URL="postgresql://violinsense_test:$PW@127.0.0.1:$PGPORT/$DBNAME"

echo "== 3) schema 迁移(alembic 正确姿势 + schema.sql 兜底) =="
ALEM_LOG="logs/r6_alembic_$SLURM_JOB_ID.log"
(cd "$SLURM_SUBMIT_DIR" && "$PY" -m alembic -c backend/alembic.ini upgrade head) > "$ALEM_LOG" 2>&1
ALEM_RC=$?
echo "ALEMBIC_RC=$ALEM_RC"
if [ "$ALEM_RC" != "0" ]; then
  # harness 侧兜底(不碰 alembic 配置 — 归 Agent B): 直接应用 schema.sql
  # Harness-side fallback (alembic config untouched — Agent B's lane).
  echo "ALEMBIC_FALLBACK_SCHEMA_SQL"
  tail -5 "$ALEM_LOG"
  "$PGBIN/psql" -h 127.0.0.1 -p "$PGPORT" -U violinsense_test -d "$DBNAME" \
    -v ON_ERROR_STOP=0 -q -f "$SLURM_SUBMIT_DIR/backend/app/database/schema.sql" \
    > logs/r6_schema_$SLURM_JOB_ID.log 2>&1
  SCHEMA_RC=$?
  echo "SCHEMA_SQL_RC=$SCHEMA_RC"
  TBL=$("$PGBIN/psql" -h 127.0.0.1 -p "$PGPORT" -U violinsense_test -d "$DBNAME" -tAc \
    "SELECT count(*) FROM information_schema.tables WHERE table_schema='public';")
  echo "TABLES_CREATED=$TBL"
  [ "${TBL:-0}" -ge 20 ] || { echo "SCHEMA_BOOTSTRAP_FAILED"; exit 1; }
fi

echo "== 4) uvicorn(loopback, 服务整个验收窗口) =="
(cd "$SLURM_SUBMIT_DIR" && "$PY" -m uvicorn backend.app.main:app --host 127.0.0.1 --port $PORT \
  --log-level warning) > logs/r6_uvicorn_$SLURM_JOB_ID.log 2>&1 &
UVPID=$!
UP=0
for _ in $(seq 1 40); do
  curl -sf "$BASE/api/v1/health" >/dev/null 2>&1 && { UP=1; break; }
  sleep 1
done
[ "$UP" = "1" ] || { echo "BACKEND_NOT_UP"; tail -20 logs/r6_uvicorn_$SLURM_JOB_ID.log; exit 1; }
echo "BACKEND_UP $BASE"

echo "== 5) 真实 worker(Basic Pitch 转录 + musicgen 能力闸门) =="
(cd "$SLURM_SUBMIT_DIR" && "$PY" backend/workers/transcribe_worker.py) \
  > logs/r6_txworker_$SLURM_JOB_ID.log 2>&1 &
TXPID=$!
# ACE-Step 已接线(R6.4 P0, 415ce40): 权重已在本机 staging → capability=pending
# (缺 CUDA)→ /studio-music 显示诚实 pending; worker 领取任务后按闸门 honest
# fail("ACE-Step GPU 未就绪") — 断言按当前真实状态(pending/排队→诚实失败)。
# ACE-Step wired (R6.4 P0): weights staged on this host -> capability=pending
# (no CUDA) -> page shows honest pending; the worker honest-fails claimed
# jobs through the gate. Assertions follow this real state.
export VIOLINSENSE_ACE_STEP_PATH="$HOME/violinsense/incoming/Ace-Step1.5"
(cd "$SLURM_SUBMIT_DIR" && "$PY" backend/workers/musicgen_worker.py) \
  > logs/r6_mgworker_$SLURM_JOB_ID.log 2>&1 &
MGPID=$!
sleep 3
kill -0 "$TXPID" 2>/dev/null || { echo "TX_WORKER_DEAD_EARLY"; tail -10 logs/r6_txworker_$SLURM_JOB_ID.log; exit 1; }
echo "WORKER_UP tx=$TXPID mg=$MGPID"

echo "== 6) 11 页逐页真实验收(截图入 GPFS 仓库外, JSON 入库) =="
R6_SHOT="$HOME/violinsense/r6c/shots_$SLURM_JOB_ID"
mkdir -p "$R6_SHOT"
export CHROMIUM_PATH="$CHROME"
export E2E_BASE="$BASE"
export E2E_WAV="$E2E_WAV"
export R6_GARBAGE="$R6_GARBAGE"
export R6_SHOT="$R6_SHOT"
# 逐页 JSON 落仓库 benchmarks/results/r6_visual/(小型结构化证据, 入 Git)
export R6_JSON="$SLURM_SUBMIT_DIR/benchmarks/results/r6_visual"
(cd web && node tests/e2e/r6-pages.mjs) 2>&1 | tail -70
VIS_RC=${PIPESTATUS[0]}
echo "VISUAL_ACCEPT_RC=$VIS_RC"

echo "== 7) uvicorn 误报审计(验收窗口内是否出现 DB 断连/未知表) =="
UVERR=$(grep -c -E "AdminShutdown|UndefinedTable|Exception in ASGI" logs/r6_uvicorn_$SLURM_JOB_ID.log || true)
echo "UVICORN_ERR_LINES=$UVERR"
# 终局裁决: 12 面全绿 且 后端窗口零异常 → rc=0(成功路径显式复位, 不许靠初值)
# Final verdict: all pages green AND zero backend anomalies in-window -> rc=0
# (explicit success reset — the initial value must never leak as the verdict).
if [ "$VIS_RC" = "0" ] && [ "$UVERR" = "0" ]; then
  FINAL_RC=0
else
  [ "$VIS_RC" != "0" ] && { echo "VISUAL_ACCEPT_FAILED"; FINAL_RC=1; }
  [ "$UVERR" != "0" ] && { echo "BACKEND_ERROR_DURING_WINDOW"; FINAL_RC=1; }
fi

exit "$FINAL_RC"
