#!/bin/bash
#SBATCH -J ws-e2e
#SBATCH -p 64c512g
#SBATCH -t 00:40:00
#SBATCH -c 4
#SBATCH --mem=16G
#SBATCH -o logs/ws_e2e_%j.out
#SBATCH -e logs/ws_e2e_%j.err

# Music Workspace R5 浏览器冒烟(Agent Z):
#   A: AGENTS.md 顶层 unittest 核查(回归护栏)
#   B: 前端构建(VITE_API_BASE_URL 指向 loopback)
#   C: 作业私有 PostgreSQL + alembic upgrade head(真实迁移链含 0005)
#   D: loopback uvicorn + 公开 API 预置七类/版本链资产
#   E: chromium 驱动真实 MusicWorkspace 页(徽标/过滤器/版本链/deep-link)
# 全程 loopback(127.0.0.1), 作业私有 PG, trap 清理 — 不碰正式库/不公开暴露。
#
# Music Workspace R5 browser smoke (Agent Z):
#   A: AGENTS.md top-level unittest check (regression guard)
#   B: frontend build with VITE_API_BASE_URL pinned to loopback
#   C: job-private PostgreSQL + alembic upgrade head (real chain incl. 0005)
#   D: loopback uvicorn + seed via the PUBLIC API (seven kinds + version chain)
#   E: chromium drives the real MusicWorkspace page (badges/filters/chain/deep-link)
# Everything stays on loopback with a job-private PG and a trap-based cleanup.
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
NPM="$HOME/.local/node/bin/npm"
PORT=8909
BASE="http://127.0.0.1:${PORT}"
UVPID=""; PG_RUNNING=0; FINAL_RC=1
CHROME=$(ls -d ~/.cache/ms-playwright/chromium-1248/chrome-linux64/chrome \
             ~/.cache/ms-playwright/chromium-1259/chrome-linux64/chrome 2>/dev/null | head -1)

# 长作业输出/执行目录一律 GPFS(节点本地 /tmp 计算节点间不可见)。
# Long-job outputs live on GPFS (node-local /tmp is invisible across nodes).
PGDATA="$HOME/violinsense/pgtest-ws-${SLURM_JOB_ID:-manual-$$}"

cleanup() {
  [ -n "$UVPID" ] && kill "$UVPID" 2>/dev/null || true
  [ "$PG_RUNNING" -eq 1 ] && "$HOME/miniconda3/envs/excn-pg/bin/pg_ctl" -D "$PGDATA" stop -m fast >/dev/null 2>&1 || true
  rm -rf "$PGDATA"
  echo "WORKSPACE_E2E_DONE rc=$FINAL_RC"
  exit "$FINAL_RC"
}
trap cleanup EXIT

echo "== A) AGENTS.md 顶层 unittest 核查(回归护栏) =="
PYTHONPATH="$SLURM_SUBMIT_DIR" "$PY" -m unittest discover -s tests -q 2>&1 | tail -5
UNIT_RC=${PIPESTATUS[0]}
echo "UNITTEST_RC=$UNIT_RC"
[ "$UNIT_RC" -ne 0 ] && { echo "UNITTEST_FAILED"; FINAL_RC=2; exit "$FINAL_RC"; }
# 核查通过 → 乐观置零; 后续阶段失败再降级。
# Check passed → optimistically clear; later stages demote on failure.
FINAL_RC=0

echo "== B) frontend build(验收强制构建当前源码) =="
export VITE_API_BASE_URL="$BASE"
(cd web && "$NPM" run build -- --outDir "dist_ws_$SLURM_JOB_ID" --emptyOutDir) > logs/ws_e2e_fe_$SLURM_JOB_ID.log 2>&1
export VIOLINSENSE_DIST_DIR="$SLURM_SUBMIT_DIR/web/dist_ws_$SLURM_JOB_ID"
FE_RC=$?
tail -3 logs/ws_e2e_fe_$SLURM_JOB_ID.log
[ "$FE_RC" = "0" ] || { echo "FRONTEND_BUILD_FAILED rc=$FE_RC"; FINAL_RC=3; exit "$FINAL_RC"; }

echo "== C) job-private postgres + alembic(含 0005) =="
PGBIN="$HOME/miniconda3/envs/excn-pg/bin"
PGPORT=$((26000 + SLURM_JOB_ID % 20000))
DBNAME="vs_ws_${SLURM_JOB_ID:-manual}"
PW="ws_${SLURM_JOB_ID}_$(head -c8 /dev/urandom | od -An -tx1 | tr -d ' \n')"
PWFILE="$HOME/violinsense/.wspw-${SLURM_JOB_ID}"
mkdir -p "$PGDATA"
echo "$PW" > "$PWFILE"
"$PGBIN/initdb" -D "$PGDATA" -U violinsense_test --auth=md5 --pwfile="$PWFILE" -E UTF8 >/dev/null
rm -f "$PWFILE"
"$PGBIN/pg_ctl" -D "$PGDATA" -o "-p $PGPORT -c listen_addresses=127.0.0.1" \
  -l "$PGDATA/server.log" start >/dev/null && PG_RUNNING=1
sleep 2
export PGPASSWORD="$PW"
"$PGBIN/psql" -h 127.0.0.1 -p "$PGPORT" -U violinsense_test -d postgres -c "CREATE DATABASE $DBNAME;" >/dev/null
export DATABASE_URL="postgresql://violinsense_test:$PW@127.0.0.1:$PGPORT/$DBNAME"
"$PY" -m alembic -c backend/alembic.ini upgrade head
echo "ALEMBIC_RC=$?"
[ "$?" -ne 0 ] && { echo "ALEMBIC_FAILED"; FINAL_RC=4; exit "$FINAL_RC"; }

echo "== D) uvicorn(loopback) + 公开 API 预置 =="
"$PY" -m uvicorn backend.app.main:app --host 127.0.0.1 --port $PORT --log-level info \
  > logs/ws_e2e_uvicorn_$SLURM_JOB_ID.log 2>&1 &
UVPID=$!
UP=0
for _ in $(seq 1 40); do
  curl -sf "$BASE/api/v1/health" >/dev/null 2>&1 && { UP=1; break; }
  sleep 1
done
[ "$UP" = "1" ] || { echo "BACKEND_NOT_UP"; tail -20 logs/ws_e2e_uvicorn_$SLURM_JOB_ID.log; FINAL_RC=5; exit "$FINAL_RC"; }
echo "BACKEND_UP"

# 预置只走公开 API(无 SQL 夹具): 六条资产覆盖新 kind/来源模块/项目归属/
# 版本链(v2.parent=v1)。任何一条失败即退出 — 不做"部分种子"。
# Seeding goes through the PUBLIC API only (no SQL fixtures): six assets
# covering the new kinds / source modules / project attribution / a version
# chain (v2.parent=v1). Any failure aborts — no partial seeding.
SEED=$(E2E_BASE="$BASE" "$PY" - <<'PYEOF'
import json, os, urllib.request

BASE = os.environ["E2E_BASE"]

def post(path, payload):
    req = urllib.request.Request(
        BASE + path, data=json.dumps(payload).encode(), method="POST",
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        assert r.status == 201, f"{path} -> {r.status}"
        return json.loads(r.read())

motion = post("/api/v1/workspace/assets", {
    "owner": "smoke", "kind": "motion", "title": "Bow capture",
    "source_module": "motion", "meta": {"engine": "pose_summary"}})
accomp = post("/api/v1/workspace/assets", {
    "owner": "smoke", "kind": "accompaniment", "title": "Piano backtrack",
    "source_module": "ensemble"})
practice = post("/api/v1/workspace/assets", {
    "owner": "smoke", "kind": "practice", "title": "Exam drill",
    "source_module": "academy", "project_id": "proj-b"})
recording = post("/api/v1/workspace/assets", {
    "owner": "smoke", "kind": "recording", "title": "Scale take 1"})
v1 = post("/api/v1/workspace/assets", {
    "owner": "smoke", "kind": "score", "title": "Kreutzer v1",
    "source_module": "score_studio", "project_id": "proj-a", "tags": ["etude"]})
v2 = post("/api/v1/workspace/assets", {
    "owner": "smoke", "kind": "score", "title": "Kreutzer v2",
    "source_module": "score_studio", "project_id": "proj-a", "tags": ["etude"],
    "parent_asset_id": v1["id"], "meta": {"change": "bowing"}})
# 版本链端点先自检(链应含两成员, 根→叶)。
# Self-check the versions endpoint before the browser runs (2 members).
req = urllib.request.Request(BASE + f"/api/v1/workspace/assets/{v2['id']}/versions")
with urllib.request.urlopen(req, timeout=30) as r:
    chain = json.loads(r.read())
assert chain["count"] == 2 and chain["root_id"] == v1["id"], chain
print("SEED_OK", len([motion, accomp, practice, recording, v1, v2]))
PYEOF
)
echo "$SEED"
echo "$SEED" | grep -q "SEED_OK" || { echo "SEED_FAILED"; FINAL_RC=6; exit "$FINAL_RC"; }

echo "== E) chromium 驱动真实页面 =="
(cd web && CHROMIUM_PATH="$CHROME" E2E_BASE="$BASE" \
  E2E_SHOT="$SLURM_SUBMIT_DIR/logs/ws_e2e_failure_$SLURM_JOB_ID.png" \
  node tests/e2e/workspace.mjs)
E2E_RC=$?
echo "BROWSER_E2E_RC=$E2E_RC"
if [ "$E2E_RC" -ne 0 ]; then
  FINAL_RC=7
else
  FINAL_RC=0
fi
exit "$FINAL_RC"
