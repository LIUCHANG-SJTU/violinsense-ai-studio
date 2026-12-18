#!/bin/bash
#SBATCH -J r6b-accept
#SBATCH -p 64c512g
#SBATCH -t 01:30:00
#SBATCH -c 8
#SBATCH --mem=32G
#SBATCH -o logs/release_accept_%j.out
#SBATCH -e logs/release_accept_%j.err

# ==============================================================================
# 范围声明 / Scope: R6 Agent B — P0 发布候选核验 + P2 全新安装验收(正式作业)。
#   前置: pilot 冒烟作业通过(长作业前置规则)。源码来自 GPFS 本地 bare mirror
#   (锚定 3213567 + Agent B 修复 45cae30), 非外网 clone。
#   Formal P0/P2 acceptance job for R6 Agent B. Source = GPFS local bare mirror
#   (baseline 3213567 + Agent B fixes 45cae30), NOT a network clone.
#
# 诚实边界(不得虚报) / Honesty boundaries (never fake):
#   - 计算节点无 PyPI/npm registry 外网出口 → pip 全新安装如实 BLOCKED,
#     以 requirements.txt 清单 vs 现役 venv + environments.lock 逐项核对代替。
#     No PyPI egress → pip-fresh install BLOCKED; replaced by manifest-vs-venv
#     + environments.lock cross-check.
#   - 本地镜像 fresh clone 证明"干净源码可构建", 不证明外部用户联网安装。
#     Local-mirror clone proves clean-source build, not external network install.
#   - 集群无 docker → Self-hosted CPU/GPU 仅配置层核验 + smoke.sh 如实 SKIP(3),
#     实机部署验收 NOT_VERIFIED。No docker → config-tier only; smoke.sh SKIP(3).
#   - PG 实例作业私有(PGDATA/端口/口令按 JOBID), trap 清理, 与任何正式库零交集。
#     Job-private PG; trap-cleaned; zero overlap with any real database.
# ==============================================================================
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs screenshots
R6B="$SLURM_SUBMIT_DIR"
# 每作业独立 fresh 目录: 作业内从 mirror 现场克隆(纯度由构造保证, 免除
# "上一作业残留 node_modules 污染 purity 检查"一类的编排竞态 — 51497305/51540811
# 实证); trap 在作业末尾删除本作业目录。
# Per-job fresh dir: cloned from the mirror inside the job (purity by
# construction — eliminates the stale-node_modules race seen in 51497305/51540811).
FRESH="$R6B/fresh_run_$SLURM_JOB_ID"
BASE="$R6B/fresh_prefix"
LOGD="$R6B/logs"
SHOT="$R6B/screenshots"
KV="$R6B/kv_$SLURM_JOB_ID.txt"
touch "$KV"
RC=0
stage() { echo "== $1 =="; }
kv() { echo "$1=$2" >> "$KV"; echo "$1=$2"; }
fail() { RC=1; kv "$1" "FAIL"; }
# uvicorn 就绪轮询(替代固定 sleep — 冷 FS 缓存下首次导入可远超 8s, 51540811
# 实证 node050 首启 000 连接拒绝): 每 2s 探一次 /api/v1/health, 上限 90s。
# Readiness poll instead of a fixed sleep — cold-cache first import can far
# exceed 8s (job 51540811 got connection-refused on node050).
wait_app() { # $1=port $2=label
  # 连接失败时 curl 本身就输出 "000"(实测 51541946: 加 `|| echo 000` 会拼成
  # "000000", 令轮询永真 → 全部 boot 判 READY)。就绪判据收紧为 health==200。
  # curl itself prints "000" on connect failure (empirically verified); the
  # extra `|| echo 000` concatenated into "000000" and defeated the poll.
  # Readiness = health answers 200.
  local i=0 c=000
  while [ "$i" -lt 45 ]; do
    c=$(curl -s -o /dev/null -w "%{http_code}" "http://127.0.0.1:$1/api/v1/health" 2>/dev/null)
    [ "$c" = "200" ] && { echo "$2 READY after $((i * 2))s"; return 0; }
    sleep 2
    i=$((i + 1))
  done
  echo "$2 NOT_READY after 90s (last health=$c)"
  return 1
}

NPM="$HOME/.local/node/bin/npm"
export PATH="$HOME/.local/node/bin:$PATH"
PY="$HOME/venvs/vsai/bin/python"
ALEMBIC="$HOME/venvs/vsai/bin/alembic"
PGBIN="$HOME/miniconda3/envs/excn-pg/bin"
CHROME=$(ls -d "$HOME"/.cache/ms-playwright/chromium-*/chrome-linux*/chrome 2>/dev/null | sort -V | tail -1)
# 期望 SHA 可经 sbatch --export 覆盖(集成树前进时只改提交参数, 不改脚本)
# Expected SHAs overridable via sbatch --export (re-anchor without editing).
EXPECT_FIX_SHA="${EXPECT_FIX_SHA:-45cae30babb748dab551917fe36ab50a52a6051d}"
EXPECT_BASE_SHA="${EXPECT_BASE_SHA:-3213567eb3037d9c27d54fcc717bb30e7bac07c8}"

# ---- A. 身份与克隆纯净 -------------------------------------------------------
stage "A) identity + fresh-clone purity (clone from mirror inside the job)"
kv JOB_ID "$SLURM_JOB_ID"
kv NODE "$(hostname)"
git clone -q -b r6-agentb/release-verify "$R6B/mirror/violinsense.git" "$FRESH" 2>"$LOGD/clone_$SLURM_JOB_ID.log"
CLONE_RC=$?
kv INJOB_CLONE_RC "$CLONE_RC"
[ "$CLONE_RC" = "0" ] || { fail A_INJOB_CLONE; exit 1; }
echo "INJOB_CLONE_OK sha=$(git -C "$FRESH" rev-parse HEAD)"
FIX_SHA=$(git -C "$FRESH" rev-parse HEAD)
BASE_SHA=$(git -C "$BASE" rev-parse HEAD)
kv FRESH_SHA "$FIX_SHA"
kv BASELINE_SHA "$BASE_SHA"
[ "$FIX_SHA" = "$EXPECT_FIX_SHA" ] || fail A_FRESH_SHA
[ "$BASE_SHA" = "$EXPECT_BASE_SHA" ] || fail A_BASE_SHA
BRANCH=$(git -C "$FRESH" rev-parse --abbrev-ref HEAD)
kv FRESH_BRANCH "$BRANCH"
PORC_BEFORE=$(git -C "$FRESH" status --porcelain | wc -l)
kv PORCELAIN_BEFORE_BUILD "$PORC_BEFORE"
[ "$PORC_BEFORE" = "0" ] || fail A_PORCELAIN_BEFORE
JUNK=$(find "$FRESH" -path "*/node_modules" -o -path "*/dist" -o -path "*/__pycache__" 2>/dev/null | wc -l)
kv JUNK_DIRS_AT_CLONE "$JUNK"
[ "$JUNK" = "0" ] || fail A_JUNK_DIRS

# ---- B. 后端依赖核对(requirements vs venv vs environments.lock; pip-fresh 如实 BLOCKED)
stage "B) backend deps: requirements.txt vs venv vs environments.lock/vsai.txt"
export FRESH B="$FRESH"
"$PY" - <<'PYEOF' > "$LOGD/deps_check_$SLURM_JOB_ID.log" 2>&1
import importlib.metadata as md
import os, re, sys
fresh = os.environ["FRESH"]
missing, satisfied = [], []
req = os.path.join(fresh, "backend", "requirements.txt")
floors = []  # (name, (major, minor, ...)) — 只处理 >= 纯数字下限, 不引 packaging
for line in open(req, encoding="utf-8"):
    line = line.split("#", 1)[0].strip()  # 行内注释剥离, 保证下限解析覆盖每条
    if not line:
        continue
    name = re.split(r"[<>=\[]", line)[0].strip()
    try:
        satisfied.append(f"{name}=={md.version(name)}")
    except md.PackageNotFoundError:
        missing.append(name)
    m = re.match(r"^([A-Za-z0-9_.-]+)(\[[a-z,]+\])?>=([0-9.]+)$", line)
    if m:
        floors.append((m.group(1), tuple(int(x) for x in m.group(3).split(".") if x != "")))
print("MANIFEST_COUNT=%d" % (len(missing) + len(satisfied)))
print("MANIFEST_MISSING=" + (",".join(missing) if missing else "none"))
print("MANIFEST_SATISFIED=%d" % len(satisfied))
# environments.lock/vsai.txt 对照: requirements 每条下限约束须被 lock 的 pin 满足
# (纯整数元组比较, 不依赖 packaging — 计算节点零外网, 以清单核对代替 pip-fresh)
lock = {}
lockpath = os.path.join(fresh, "environments.lock", "vsai.txt")
for line in open(lockpath, encoding="utf-8"):
    line = line.strip()
    if not line or line.startswith(("#", "-")):
        continue
    m = re.match(r"^([A-Za-z0-9_.-]+)==(.+)$", line)
    if m:
        lock[m.group(1).lower().replace("_", "-")] = m.group(2)
lock_gaps = []
for name, floor in floors:
    pin = lock.get(name.lower().replace("_", "-"))
    if pin is None:
        lock_gaps.append(f"{name}: not pinned in vsai.txt")
        continue
    ptuple = tuple(int(x) for x in re.findall(r"\d+", pin))
    padded_pin = ptuple + (0,) * (len(floor) - len(ptuple))
    if padded_pin < floor:
        lock_gaps.append(f"{name}: floor {'.'.join(map(str, floor))} vs lock {pin}")
print("LOCK_PIN_COUNT=%d" % len(lock))
print("LOCK_GAPS=" + (";".join(lock_gaps) if lock_gaps else "none"))
# PG 三件套可直接 import(队列与迁移的真实依赖)
for mod in ("sqlalchemy", "psycopg", "alembic"):
    __import__(mod)
print("PG_STACK_IMPORTS=ok")
print("ALEMBIC_VERSION=" + md.version("alembic"))
sys.exit(1 if (missing or lock_gaps) else 0)
PYEOF
DEPS_RC=$?
echo "DEPS_RC=$DEPS_RC (0 = every requirement satisfied by venv AND lock)"
tail -8 "$LOGD/deps_check_$SLURM_JOB_ID.log"
[ "$DEPS_RC" = "0" ] || fail B_DEPS
kv PIP_FRESH_INSTALL "BLOCKED_NO_EGRESS"

stage "B2) hardcoded-path scan (runtime dirs must be clean)"
HITS=$(git -C "$FRESH" grep -l "cyrus\.liu\|/dssg/home\|node020" -- backend/app backend/alembic backend/workers engines deploy docs web/src 2>/dev/null | wc -l)
kv HARDCODE_HITS "$HITS"
[ "$HITS" = "0" ] || fail B2_HARDCODE

# ---- C. 作业私有 PG 从空库初始化 ---------------------------------------------
stage "C) job-private PG from empty data dir"
PGDATA="$R6B/pgdata_$SLURM_JOB_ID"
PGPORT=$((32000 + SLURM_JOB_ID % 2000))
PGW="acc_${SLURM_JOB_ID}_$(head -c6 /dev/urandom | od -An -tx1 | tr -d ' \n')"
APP_PORT=$((21000 + SLURM_JOB_ID % 4000))
PG_STOPPED=0
cleanup() {
  rc=$?
  [ "$PG_STOPPED" = "0" ] && "$PGBIN/pg_ctl" -D "$PGDATA" stop -m fast >/dev/null 2>&1
  rm -rf "$PGDATA" "$FRESH"
  echo "ACCEPT_DONE rc=$RC cleanup_rc=$rc"
  exit "$RC"
}
trap cleanup EXIT
"$PGBIN/initdb" -D "$PGDATA" -U violinsense_test --auth=md5 --pwfile=<(echo "$PGW") -E UTF8 > "$LOGD/initdb_$SLURM_JOB_ID.log" 2>&1
INITDB_RC=$?
kv INITDB_RC "$INITDB_RC"
[ "$INITDB_RC" = "0" ] || { fail C_INITDB; exit 1; }
"$PGBIN/pg_ctl" -D "$PGDATA" -o "-p $PGPORT -c listen_addresses=127.0.0.1" -l "$PGDATA/server.log" start > /dev/null 2>&1
PGSTART_RC=$?
kv PGSTART_RC "$PGSTART_RC"
[ "$PGSTART_RC" = "0" ] || { fail C_PGSTART; exit 1; }
sleep 2
export PGPASSWORD="$PGW"
"$PGBIN/createdb" -h 127.0.0.1 -p "$PGPORT" -U violinsense_test vs_accept || fail C_CREATEDB
DB_DSN="postgresql://violinsense_test:$PGW@127.0.0.1:$PGPORT/vs_accept"

# ---- D. alembic 全链 0001→head: 修复矩阵 + 基线复现 --------------------------
stage "D) alembic chain on empty DB: fix matrix (3 CWDs) + baseline reproduction"
DATABASE_URL="$DB_DSN" "$ALEMBIC" -c "$FRESH/backend/alembic.ini" upgrade head > "$LOGD/alembic_root_$SLURM_JOB_ID.log" 2>&1
D1=$?; kv ALEMBIC_ROOT_CWD_RC "$D1"
(cd "$FRESH/backend" && DATABASE_URL="$DB_DSN" "$ALEMBIC" -c "$FRESH/backend/alembic.ini" upgrade head) > "$LOGD/alembic_backend_$SLURM_JOB_ID.log" 2>&1
D2=$?; kv ALEMBIC_BACKEND_CWD_RC "$D2"
(cd /tmp && DATABASE_URL="$DB_DSN" "$ALEMBIC" -c "$FRESH/backend/alembic.ini" upgrade head) > "$LOGD/alembic_tmp_$SLURM_JOB_ID.log" 2>&1
D3=$?; kv ALEMBIC_TMP_CWD_RC "$D3"
[ "$D1" = "0" ] && [ "$D2" = "0" ] && [ "$D3" = "0" ] || fail D_ALEMBIC_MATRIX
HEADREV=$(cd "$FRESH" && "$ALEMBIC" -c "$FRESH/backend/alembic.ini" heads 2>/dev/null | awk '{print $1}' | head -1)
DBVER=$("$PGBIN/psql" -h 127.0.0.1 -p "$PGPORT" -U violinsense_test -d vs_accept -tAc "SELECT version_num FROM alembic_version" | head -1)
kv ALEMBIC_HEAD "$HEADREV"
kv DB_ALEMBIC_VERSION "$DBVER"
[ -n "$HEADREV" ] && [ "$HEADREV" = "$DBVER" ] || fail D_ALEMBIC_HEAD_MATCH
PUBTABLES=$("$PGBIN/psql" -h 127.0.0.1 -p "$PGPORT" -U violinsense_test -d vs_accept -tAc "SELECT count(*) FROM information_schema.tables WHERE table_schema='public'" | head -1)
kv PUBLIC_TABLES_AFTER_MIGRATION "$PUBTABLES"
# 基线 3213567(修复前)独立库复现: 根目录口径应 0, 非根目录口径应非零(证据)
"$PGBIN/createdb" -h 127.0.0.1 -p "$PGPORT" -U violinsense_test vs_base_root 2>/dev/null
"$PGBIN/createdb" -h 127.0.0.1 -p "$PGPORT" -U violinsense_test vs_base_nonroot 2>/dev/null
(cd "$BASE" && DATABASE_URL="postgresql://violinsense_test:$PGW@127.0.0.1:$PGPORT/vs_base_root" "$ALEMBIC" -c "$BASE/backend/alembic.ini" upgrade head) > "$LOGD/alembic_base_root_$SLURM_JOB_ID.log" 2>&1
kv BASELINE_ROOT_CWD_RC "$?"
(cd "$BASE/backend" && DATABASE_URL="postgresql://violinsense_test:$PGW@127.0.0.1:$PGPORT/vs_base_nonroot" "$ALEMBIC" -c "$BASE/backend/alembic.ini" upgrade head) > "$LOGD/alembic_base_nonroot_$SLURM_JOB_ID.log" 2>&1
BASE_NONROOT=$?
kv BASELINE_BACKEND_CWD_RC "$BASE_NONROOT"
[ "$BASE_NONROOT" != "0" ] || fail D_BASELINE_DEFECT_NOT_REPRODUCED

# ---- E. uvicorn 三态契约: 无 DB→503 unavailable; 有 DB→200; PG 停→503 unreachable
stage "E) uvicorn three-state degradation contract"
RUNTIME_DATA="$R6B/runtime_data_$SLURM_JOB_ID"
mkdir -p "$RUNTIME_DATA"
# E1: 零配置(无 DATABASE_URL)→ health 200 + workspace 503 database_unavailable
env -i HOME="$HOME" PATH="/usr/bin:/bin:$HOME/.local/node/bin" VIOLINSENSE_DATA_DIR="$RUNTIME_DATA" \
  "$PY" -m uvicorn backend.app.main:app --host 127.0.0.1 --port "$APP_PORT" \
  --app-dir "$FRESH" --log-level warning > "$LOGD/uvicorn_nodb_$SLURM_JOB_ID.log" 2>&1 &
UVPID=$!
wait_app "$APP_PORT" "E1_zero_env" || true
H1=$(curl -s -o /dev/null -w "%{http_code}" "http://127.0.0.1:$APP_PORT/api/v1/health" || echo 000)
kv ZERO_ENV_HEALTH "$H1"
[ "$H1" = "200" ] || fail E_ZERO_ENV_HEALTH
R503=$(curl -s "http://127.0.0.1:$APP_PORT/api/v1/workspace/assets" || echo "")
echo "$R503" | grep -q '"database_unavailable"' && kv WORKSPACE_NO_DB "503_database_unavailable" || fail E_503_UNAVAILABLE
kill "$UVPID" 2>/dev/null; wait "$UVPID" 2>/dev/null
# E2: DATABASE_URL 指向"可达但未迁移"的空库 — 如实观测(文档契约只定义两种
# 503: 未配置 DSN→database_unavailable, 服务器不可达→database_unreachable;
# store.check() 是 SELECT 1, 空库过闸后列表查询撞缺失表 → 观测值如实记录,
# 不作为门)。真正的"DSN 已配置但 PG 不应答"硬门在 stage G(PG 停机)。
# E2: reachable-but-unmigrated empty DB — recorded as an observation. The
# documented contract defines exactly two 503s (unset DSN / unreachable
# server); check() is SELECT 1, so an empty DB passes the gate and the list
# query hits the missing table. Hard gate for "DSN set, PG not answering"
# lives in stage G.
"$PGBIN/createdb" -h 127.0.0.1 -p "$PGPORT" -U violinsense_test vs_nomig 2>/dev/null
DATABASE_URL="postgresql://violinsense_test:$PGW@127.0.0.1:$PGPORT/vs_nomig" VIOLINSENSE_DATA_DIR="$RUNTIME_DATA" \
  "$PY" -m uvicorn backend.app.main:app --host 127.0.0.1 --port "$APP_PORT" \
  --app-dir "$FRESH" --log-level warning > "$LOGD/uvicorn_nomig_$SLURM_JOB_ID.log" 2>&1 &
UVPID=$!
wait_app "$APP_PORT" "E2_nomig" || true
NOMIG_HTTP=$(curl -s -o /dev/null -w "%{http_code}" "http://127.0.0.1:$APP_PORT/api/v1/workspace/assets" || echo 000)
kv OBSERVE_UNMIGRATED_DB_HTTP "$NOMIG_HTTP (documented contract covers unset-DSN and unreachable-server 503s only; see JSON honest_boundaries)"
kill "$UVPID" 2>/dev/null; wait "$UVPID" 2>/dev/null

# ---- F. workspace 资产 + 0005 版本链: 建链 → dump → 恢复库 → 复查 -------------
stage "F) asset chain + pg_dump/restore round-trip on restored DB"
DATABASE_URL="$DB_DSN" VIOLINSENSE_DATA_DIR="$RUNTIME_DATA" \
  "$PY" -m uvicorn backend.app.main:app --host 127.0.0.1 --port "$APP_PORT" \
  --app-dir "$FRESH" --log-level warning > "$LOGD/uvicorn_db_$SLURM_JOB_ID.log" 2>&1 &
UVPID=$!
wait_app "$APP_PORT" "F_main_db" || true
API="http://127.0.0.1:$APP_PORT/api/v1/workspace"
H2=$(curl -s -o /dev/null -w "%{http_code}" "http://127.0.0.1:$APP_PORT/api/v1/health" || echo 000)
kv HEALTH_WITH_DB "$H2"
[ "$H2" = "200" ] || fail F_HEALTH_WITH_DB
ID1=$(curl -s -X POST "$API/assets" -H "Content-Type: application/json" -d \
  '{"kind":"score","title":"R6 release acceptance root","source_module":"score_studio","project_id":"r6-release-check","tags":["r6-agentb"],"meta":{"probe":"root"}}' \
  | "$PY" -c "import json,sys; print(json.load(sys.stdin).get('id',''))" 2>/dev/null)
ID2=$(curl -s -X POST "$API/assets" -H "Content-Type: application/json" -d \
  "{\"kind\":\"score\",\"title\":\"R6 release acceptance v2\",\"source_module\":\"score_studio\",\"project_id\":\"r6-release-check\",\"tags\":[\"r6-agentb\"],\"meta\":{\"probe\":\"child\"},\"parent_asset_id\":\"$ID1\"}" \
  | "$PY" -c "import json,sys; print(json.load(sys.stdin).get('id',''))" 2>/dev/null)
ID3=$(curl -s -X POST "$API/assets" -H "Content-Type: application/json" -d \
  "{\"kind\":\"score\",\"title\":\"R6 release acceptance v3\",\"source_module\":\"score_studio\",\"project_id\":\"r6-release-check\",\"tags\":[\"r6-agentb\"],\"meta\":{\"probe\":\"grandchild\"},\"parent_asset_id\":\"$ID2\"}" \
  | "$PY" -c "import json,sys; print(json.load(sys.stdin).get('id',''))" 2>/dev/null)
kv ASSET_CHAIN "$ID1->$ID2->$ID3"
[ -n "$ID1" ] && [ -n "$ID2" ] && [ -n "$ID3" ] || fail F_ASSET_CREATE
CHAIN=$(curl -s "$API/assets/$ID1/versions" | "$PY" -c "import json,sys; d=json.load(sys.stdin); print(d.get('count'), d.get('root_id'), d.get('latest_id'))" 2>/dev/null)
echo "LIVE_CHAIN count/root/latest: $CHAIN"
echo "$CHAIN" | grep -q "^3 $ID1 $ID3" || fail F_LIVE_CHAIN
"$PGBIN/pg_dump" -h 127.0.0.1 -p "$PGPORT" -U violinsense_test vs_accept > "$R6B/dump_$SLURM_JOB_ID.sql" 2>"$LOGD/pgdump_err_$SLURM_JOB_ID.log"
DUMP_RC=$?; kv PGDUMP_RC "$DUMP_RC"
kv DUMP_BYTES "$(wc -c < "$R6B/dump_$SLURM_JOB_ID.sql")"
[ "$DUMP_RC" = "0" ] || fail F_PGDUMP
"$PGBIN/createdb" -h 127.0.0.1 -p "$PGPORT" -U violinsense_test vs_restore 2>/dev/null
"$PGBIN/psql" -h 127.0.0.1 -p "$PGPORT" -U violinsense_test -d vs_restore -q -f "$R6B/dump_$SLURM_JOB_ID.sql" > "$LOGD/psql_restore_$SLURM_JOB_ID.log" 2>&1
RESTORE_RC=$?; kv RESTORE_RC "$RESTORE_RC"
[ "$RESTORE_RC" = "0" ] || fail F_RESTORE
T1=$("$PGBIN/psql" -h 127.0.0.1 -p "$PGPORT" -U violinsense_test -d vs_accept -tAc "SELECT count(*) FROM information_schema.tables WHERE table_schema='public'" | head -1)
T2=$("$PGBIN/psql" -h 127.0.0.1 -p "$PGPORT" -U violinsense_test -d vs_restore -tAc "SELECT count(*) FROM information_schema.tables WHERE table_schema='public'" | head -1)
kv TABLES_SRC_RESTORE "$T1/$T2"
[ "$T1" = "$T2" ] || fail F_TABLE_COUNT
RV=$("$PGBIN/psql" -h 127.0.0.1 -p "$PGPORT" -U violinsense_test -d vs_restore -tAc "SELECT version_num FROM alembic_version" | head -1)
kv RESTORED_ALEMBIC_VERSION "$RV"
[ "$RV" = "$DBVER" ] || fail F_RESTORE_VERSION
# 0005 版本链在恢复库上的 SQL 级复查(parent_asset_id 自引用链, 根→孙共 3 节点)
CHAIN2=$("$PGBIN/psql" -h 127.0.0.1 -p "$PGPORT" -U violinsense_test -d vs_restore -tAc \
  "WITH RECURSIVE cte AS (SELECT id, parent_asset_id, title, source_module, project_id, 0 AS d FROM workspace_assets WHERE parent_asset_id IS NULL UNION ALL SELECT w.id, w.parent_asset_id, w.title, w.source_module, w.project_id, c.d+1 FROM workspace_assets w JOIN cte c ON w.parent_asset_id = c.id) SELECT count(*) || ':' || COALESCE(max(d),-1) FROM cte" 2>/dev/null | head -1)
kv RESTORED_CHAIN_COUNT_DEPTH "$CHAIN2"
[ "$CHAIN2" = "3:2" ] || fail F_RESTORED_CHAIN
# 恢复库经 API 复查(第二个 uvicorn 实例指向 vs_restore)
kill "$UVPID" 2>/dev/null; wait "$UVPID" 2>/dev/null
APP2_PORT=$((APP_PORT + 1))
DATABASE_URL="postgresql://violinsense_test:$PGW@127.0.0.1:$PGPORT/vs_restore" VIOLINSENSE_DATA_DIR="$RUNTIME_DATA" \
  "$PY" -m uvicorn backend.app.main:app --host 127.0.0.1 --port "$APP2_PORT" \
  --app-dir "$FRESH" --log-level warning > "$LOGD/uvicorn_restore_$SLURM_JOB_ID.log" 2>&1 &
UVPID2=$!
wait_app "$APP2_PORT" "F_restore_db" || true
API2="http://127.0.0.1:$APP2_PORT/api/v1/workspace"
TOTAL=$(curl -s "$API2/assets?limit=50" | "$PY" -c "import json,sys; d=json.load(sys.stdin); print(d.get('total'))" 2>/dev/null)
kv RESTORED_API_ASSET_TOTAL "$TOTAL"
[ "$TOTAL" = "3" ] || fail F_RESTORED_API_TOTAL
CHAIN3=$(curl -s "$API2/assets/$ID1/versions" | "$PY" -c "import json,sys; d=json.load(sys.stdin); print(d.get('count'), d.get('root_id'), d.get('latest_id'))" 2>/dev/null)
kv RESTORED_API_CHAIN "$CHAIN3"
[ "$CHAIN3" = "3 $ID1 $ID3" ] || fail F_RESTORED_API_CHAIN
kill "$UVPID2" 2>/dev/null; wait "$UVPID2" 2>/dev/null

# ---- G. PG 停机后的第四态(诚实降级证据链收口) --------------------------------
stage "G) PG stopped → 503 database_unreachable"
"$PGBIN/pg_ctl" -D "$PGDATA" stop -m fast > /dev/null 2>&1
PG_STOPPED=1
kv PG_STOP_MIDJOB "1"
DATABASE_URL="$DB_DSN" VIOLINSENSE_DATA_DIR="$RUNTIME_DATA" \
  "$PY" -m uvicorn backend.app.main:app --host 127.0.0.1 --port "$APP2_PORT" \
  --app-dir "$FRESH" --log-level warning > "$LOGD/uvicorn_pgdown_$SLURM_JOB_ID.log" 2>&1 &
UVPID3=$!
wait_app "$APP2_PORT" "G_pg_down" || true
R503C=$(curl -s "http://127.0.0.1:$APP2_PORT/api/v1/workspace/assets" || echo "")
echo "$R503C" | grep -q '"database_unreachable"' && kv WORKSPACE_PG_DOWN "503_database_unreachable" || fail G_PG_DOWN_503
kill "$UVPID3" 2>/dev/null; wait "$UVPID3" 2>/dev/null

# ---- H. 后端测试套件(全新 clone, 无 DATABASE_URL — 与 CI 口径一致) ------------
stage "H) backend test suite on fresh clone"
(cd "$FRESH" && PYTHONPATH=. DATABASE_URL= "$PY" -m pytest backend/tests -q --tb=short -rs) > "$LOGD/pytest_$SLURM_JOB_ID.log" 2>&1
PYTEST_RC=$?
PTAIL=$(grep -E "^[0-9]+ passed|passed|failed|error" "$LOGD/pytest_$SLURM_JOB_ID.log" | tail -1)
kv PYTEST_RC "$PYTEST_RC"
kv PYTEST_SUMMARY "$PTAIL"
echo "PYTEST_RC=$PYTEST_RC  $PTAIL"
[ "$PYTEST_RC" = "0" ] || fail H_PYTEST
(cd "$FRESH" && PYTHONPATH=. DATABASE_URL= "$PY" -m unittest discover -s tests) > "$LOGD/unittest_$SLURM_JOB_ID.log" 2>&1
UT_RC=$?
UTAIL=$(tail -1 "$LOGD/unittest_$SLURM_JOB_ID.log")
kv UNITTEST_RC "$UT_RC"
kv UNITTEST_SUMMARY "$UTAIL"
echo "UNITTEST_RC=$UT_RC  $UTAIL"
[ "$UT_RC" = "0" ] || fail H_UNITTEST

# ---- I. 前端全新构建(npm ci + tsc + vite) -------------------------------------
stage "I) fresh frontend build"
(cd "$FRESH" && "$NPM" ci --prefer-offline --no-audit --no-fund) > "$LOGD/npm_ci_$SLURM_JOB_ID.log" 2>&1
NPM_RC=$?
kv NPM_CI_RC "$NPM_RC"
tail -1 "$LOGD/npm_ci_$SLURM_JOB_ID.log"
[ "$NPM_RC" = "0" ] || fail I_NPM_CI
(cd "$FRESH/web" && "$NPM" run build) > "$LOGD/web_build_$SLURM_JOB_ID.log" 2>&1
BUILD_RC=$?
kv WEB_BUILD_RC "$BUILD_RC"
[ "$BUILD_RC" = "0" ] || { fail I_WEB_BUILD; tail -15 "$LOGD/web_build_$SLURM_JOB_ID.log"; }
DIST_FILES=$(find "$FRESH/web/dist" -type f 2>/dev/null | wc -l)
kv DIST_FILES "$DIST_FILES"
[ "$DIST_FILES" -gt 0 ] 2>/dev/null || fail I_DIST_EMPTY
PORC_AFTER=$(git -C "$FRESH" status --porcelain | wc -l)
kv PORCELAIN_AFTER_BUILD "$PORC_AFTER"
[ "$PORC_AFTER" = "0" ] || fail I_PORCELAIN_AFTER

# ---- J. Browser Local(纯静态构建 + 无后端 → 本地模式降级) ---------------------
stage "J) Browser Local: static dist (SPA fallback), no backend, local-mode banner"
# python http.server 无 SPA 回退 — /workspace 深链会 404 到错误页(51497305 实证),
# 与 nginx 部署契约(try_files → index.html)不符; 用最小 SPA 回退静态服务器等价
# 复刻 Dockerfile.frontend 的 try_files $uri /index.html 行为。
# python http.server has no SPA fallback — deep links 404 to the error page
# (observed in job 51497305). This minimal handler mirrors the nginx
# `try_files $uri $uri/ /index.html` contract of Dockerfile.frontend.
STATIC_PORT=$((APP2_PORT + 1))
cat > "$LOGD/spa_server_$SLURM_JOB_ID.py" <<'SPAEOF'
import functools, http.server, os, sys
dist, port = sys.argv[1], int(sys.argv[2])
class SPA(http.server.SimpleHTTPRequestHandler):
    def translate_path(self, path):
        # super() 已按 directory=dist 解析(见 partial); 这里只补 SPA 回退:
        # 资源存在 → 原路径; 不存在(深链) → index.html(nginx try_files 契约)。
        # super() already resolves against directory=dist; this only adds the
        # SPA fallback: existing files as-is, deep links to index.html.
        p = super().translate_path(path.split("?", 1)[0].split("#", 1)[0])
        if not os.path.exists(p):
            return os.path.join(dist, "index.html")
        return p
    def log_message(self, *a):
        pass
http.server.ThreadingHTTPServer(
    ("127.0.0.1", port), functools.partial(SPA, directory=dist)
).serve_forever()
SPAEOF
"$PY" "$LOGD/spa_server_$SLURM_JOB_ID.py" "$FRESH/web/dist" "$STATIC_PORT" > "$LOGD/http_server_$SLURM_JOB_ID.log" 2>&1 &
HTTPPID=$!
sleep 2
# 服务器自检: / 与 /workspace 都必须返回 index.html 的 HTML(而非目录列表/
# 404 页) — 在浏览器断言前先钉住服务侧行为(51540811 实证: cwd 相对解析
# 会静默服务错误目录)。
# Server self-check: / and /workspace must return the app HTML, not a
# directory listing or 404 page — pins the serving behaviour BEFORE the
# browser assertions (job 51540811 served the wrong cwd silently).
SPA_HOME=$(curl -s "http://127.0.0.1:$STATIC_PORT/" | head -c 300)
SPA_DEEP=$(curl -s "http://127.0.0.1:$STATIC_PORT/workspace" | head -c 300)
echo "$SPA_HOME" | grep -qi "<!DOCTYPE html\|<div id=" && kv SPA_HOME_SERVES "APP_HTML" || { kv SPA_HOME_SERVES "WRONG: $(echo "$SPA_HOME" | head -c 80)"; fail J_SPA_HOME; }
echo "$SPA_DEEP" | grep -qi "<!DOCTYPE html\|<div id=" && kv SPA_DEEP_SERVES "APP_HTML" || { kv SPA_DEEP_SERVES "WRONG: $(echo "$SPA_DEEP" | head -c 80)"; fail J_SPA_DEEP; }
FRESH="$FRESH" node - "$CHROME" "$STATIC_PORT" "$SHOT" > "$LOGD/browser_$SLURM_JOB_ID.log" 2>&1 <<'NODEEOF'
const { chromium } = require(process.env.FRESH + '/node_modules/playwright');
(async () => {
  const [chrome, port, shot] = [process.argv[2], process.argv[3], process.argv[4]];
  const b = await chromium.launch({ executablePath: chrome, args: ['--no-sandbox'] });
  const ctx = await b.newContext({ viewport: { width: 1280, height: 800 } });
  const p = await ctx.newPage();
  const errs = [];
  p.on('pageerror', (e) => errs.push(String(e).slice(0, 160)));
  const out = {};
  await p.goto(`http://127.0.0.1:${port}/`, { waitUntil: 'load', timeout: 30000 });
  await p.waitForTimeout(2500);
  const text = await p.evaluate(() => document.body.innerText);
  out.home_banner = /浏览器本地模式|Browser Local Mode/.test(text) ? 'PRESENT' : 'MISSING';
  await p.screenshot({ path: shot + '/r6_fresh_home.png', fullPage: false });
  await p.goto(`http://127.0.0.1:${port}/workspace`, { waitUntil: 'load', timeout: 30000 });
  await p.waitForTimeout(2500);
  const wtext = await p.evaluate(() => document.body.innerText);
  // 模式横幅来自 MusicWorkspace detectAndLoad 的 modeNote(空 VITE_API_BASE_URL
  // → "未配置后端地址 — 数据保存在浏览器本地(localStorage + IndexedDB)")。
  // Banner text = MusicWorkspace detectAndLoad modeNote (empty API base →
  // "No backend configured — data stays in browser-local storage").
  out.workspace_local = /未配置后端|No backend configured|降级|degraded to browser-local|IndexedDB/i.test(wtext) ? 'PRESENT' : 'MISSING';
  out.workspace_errors = errs.length;
  await p.screenshot({ path: shot + '/r6_fresh_workspace.png', fullPage: false });
  console.log('HOME_BANNER=' + out.home_banner);
  console.log('WORKSPACE_LOCAL_UI=' + out.workspace_local);
  console.log('PAGE_ERRORS=' + errs.length);
  if (errs.length) console.log('FIRST_ERROR=' + errs[0]);
  await b.close();
  process.exit(out.home_banner === 'PRESENT' && out.workspace_local === 'PRESENT' && errs.length === 0 ? 0 : 1);
})().catch((e) => { console.error('BROWSER_FAIL', String(e).slice(0, 300)); process.exit(2); });
NODEEOF
BROWSER_RC=$?
kv BROWSER_LOCAL_RC "$BROWSER_RC"
grep -E "HOME_BANNER|WORKSPACE_LOCAL_UI|PAGE_ERRORS|FIRST_ERROR|BROWSER_FAIL" "$LOGD/browser_$SLURM_JOB_ID.log" | head -5
[ "$BROWSER_RC" = "0" ] || fail J_BROWSER_LOCAL
kill "$HTTPPID" 2>/dev/null

# ---- K. 三种部署形态核验 ------------------------------------------------------
stage "K) three deployment forms"
# K1 Browser Local — 见 J(结论入 JSON)
kv FORM_BROWSER_LOCAL "VERIFIED_STATIC_LOCAL_MODE"
# K2 Self-hosted CPU: 无 docker 如实声明 + smoke.sh 如实 SKIP + 配置层核验
if command -v docker > /dev/null 2>&1; then
  kv DOCKER_PRESENT "yes"
else
  kv DOCKER_PRESENT "no"
fi
kv FORM_SELFHOST_CPU_REALHOST "NOT_VERIFIED_NO_DOCKER"
(cd "$FRESH" && bash deploy/smoke.sh) > "$LOGD/smoke_$SLURM_JOB_ID.log" 2>&1
SMOKE_RC=$?
kv SMOKE_SH_RC "$SMOKE_RC (expect 3 = SMOKE_SKIPPED, honest skip)"
grep -m1 "SMOKE_SKIPPED\|SKIP" "$LOGD/smoke_$SLURM_JOB_ID.log" | head -1
[ "$SMOKE_RC" = "3" ] || fail K_SMOKE_SHOULD_SKIP
# 配置层: YAML 语法 + compose 变量引用 vs deploy/.env.example 对照
FRESH="$FRESH" "$PY" - <<'PYEOF' > "$LOGD/compose_check_$SLURM_JOB_ID.log" 2>&1
import os, re, sys
import yaml
fresh = os.environ["FRESH"]
dep = os.path.join(fresh, "deploy")
main = yaml.safe_load(open(os.path.join(dep, "docker-compose.yml"), encoding="utf-8"))
gpu = yaml.safe_load(open(os.path.join(dep, "docker-compose.gpu.yml"), encoding="utf-8"))
print("YAML_MAIN_OK services=" + ",".join(sorted(main.get("services", {}))))
print("YAML_GPU_OK services=" + ",".join(sorted(gpu.get("services", {}))))
# 激活行变量引用(compose 自己消费的 ${VAR})
def refs(path):
    out = set()
    for raw in open(path, encoding="utf-8"):
        s = raw.strip()
        if s.startswith("#"):
            continue
        out |= set(re.findall(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-[^}]*)?\}", s))
    return out
main_refs, gpu_refs = refs(os.path.join(dep, "docker-compose.yml")), refs(os.path.join(dep, "docker-compose.gpu.yml"))
env_active, env_commented = set(), set()
for raw in open(os.path.join(dep, ".env.example"), encoding="utf-8"):
    s = raw.strip()
    if not s or s.startswith("#"):
        m = re.match(r"^#\s*([A-Za-z_][A-Za-z0-9_]*)=", s)
        if m:
            env_commented.add(m.group(1))
        continue
    m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)=", s)
    if m:
        env_active.add(m.group(1))
missing = sorted((main_refs | gpu_refs) - env_active - env_commented)
documented = sorted((main_refs | gpu_refs) & (env_active | env_commented))
print("COMPOSE_REFS_TOTAL=%d" % len(main_refs | gpu_refs))
print("COMPOSE_REFS_DOCUMENTED=%s" % ",".join(documented))
print("COMPOSE_REFS_MISSING=" + (",".join(missing) if missing else "none"))
# GPU override 必须只叠加在 CPU 文件既有 service 上(merge 语义核验)
cpu_services = set(main.get("services", {}))
gpu_services = set(gpu.get("services", {}))
print("GPU_SUBSET_OF_CPU=" + str(gpu_services <= cpu_services))
# .env.example 激活变量必须真实被消费(test_deploy_config 已在 pytest 阶段断言;
# 此处只复核 GPU 挂载变量成对出现: HOST/CONTAINER 各两项)
host_vars = [v for v in env_commented if v.endswith("_HOST")]
cont_vars = [v for v in env_commented if v.endswith("_CONTAINER")]
print("GPU_MOUNT_VARS host=%d container=%d" % (len(host_vars), len(cont_vars)))
sys.exit(0 if (not missing and gpu_services <= cpu_services) else 1)
PYEOF
COMPOSE_RC=$?
kv COMPOSE_CONFIG_RC "$COMPOSE_RC"
tail -8 "$LOGD/compose_check_$SLURM_JOB_ID.log"
[ "$COMPOSE_RC" = "0" ] || fail K_COMPOSE_CONFIG
kv FORM_GPU_CONFIG "VERIFIED_SYNTAX_AND_VARS_ONLY"

# ---- L. 验收 JSON 归档 --------------------------------------------------------
stage "L) acceptance JSON archive"
mkdir -p "$FRESH/benchmarks/results/r6_release"
FRESH="$FRESH" KV="$KV" JOB="$SLURM_JOB_ID" PY="$PY" "$PY" - <<'PYEOF'
import json, os
fresh, kvpath, job = os.environ["FRESH"], os.environ["KV"], os.environ["JOB"]
kv = {}
for line in open(kvpath, encoding="utf-8"):
    k, _, v = line.strip().partition("=")
    kv[k] = v
doc = {
  "round": "R6",
  "agent": "B",
  "scope": "P0 release-candidate verification + P2 fresh-install acceptance",
  "job_id": job,
  "pilot_job_id": "51496736",
  "baseline_sha": kv.get("BASELINE_SHA"),
  "fix_head_sha": kv.get("FRESH_SHA"),
  "fix_branch": kv.get("FRESH_BRANCH"),
  "source": "GPFS local bare mirror ~/violinsense/r6_b/mirror/violinsense.git (bundle from local clone, NOT a network clone)",
  "stages": kv,
  "overall_rc": 0 if "FAIL" not in json.dumps(kv) else 1,
  "honest_boundaries": {
    "pip_fresh_install": "BLOCKED — compute nodes have no PyPI egress; validated manifest-vs-venv + environments.lock instead",
    "local_mirror_vs_external_install": "local mirror proves clean-source build ONLY; external user network-install NOT verified here",
    "selfhosted_cpu_realhost": "NOT_VERIFIED — no docker on this cluster; config-tier + smoke.sh honest SKIP(3) only",
    "gpu_realhost": "NOT_VERIFIED — syntax + variable cross-check only",
    "browser_local": "VERIFIED — static dist (SPA fallback mirroring nginx try_files), no backend, local-mode banner, zero page errors",
    "unmigrated_db_state": "OBSERVATION (not a documented 503 path): reachable-but-unmigrated DB passes the SELECT-1 gate and the assets list answers HTTP " + kv.get("OBSERVE_UNMIGRATED_DB_HTTP", "?").split(" ")[0] + " — candidates for a future dedicated reason code; out of R6 Agent B fix scope",
    "integration_reanchor_note": "R6.4 coordinator-named commits (415ce40 ACE-Step musicgen worker, a9e02c0/7913cd0 smoke hardening) live on branch vagi-acoustic-graph-inference @ 4f3d598 — a parallel line NOT containing integration/v04-verified; after git fetch the integration branch is unchanged, so this acceptance anchors on the actual integration head + Agent B fixes; alembic.ini/env.py/requirements.txt blobs are identical on both lines, fixes merge cleanly"
  },
}
out = os.path.join(fresh, "benchmarks", "results", "r6_release", "r6_release_acceptance.json")
json.dump(doc, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("JSON_WRITTEN=" + out)
print("OVERALL_RC=%d" % doc["overall_rc"])
PYEOF
JSON_RC=$?
kv JSON_WRITE_RC "$JSON_RC"
cp "$FRESH/benchmarks/results/r6_release/r6_release_acceptance.json" "$R6B/r6_release_acceptance_job$SLURM_JOB_ID.json" 2>/dev/null

stage "SUMMARY"
grep -q "=FAIL" "$KV" && RC=1
echo "TOTAL_STAGES=$(wc -l < "$KV") FAILS=$(grep -c '=FAIL' "$KV")"
kv OVERALL_RC "$RC"

PG_STOPPED=1
exit "$RC"
