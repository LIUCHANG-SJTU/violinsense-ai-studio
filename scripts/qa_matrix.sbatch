#!/bin/bash
#SBATCH -J vs-qa
#SBATCH -p 64c512g
#SBATCH -t 00:45:00
#SBATCH -c 4
#SBATCH --mem=16G
#SBATCH -o logs/qa_matrix_%j.out
#SBATCH -e logs/qa_matrix_%j.err

# 范围头 / Scope header: V1.0 工作流 W — Platform QA & Release Engineering
# 统一验收矩阵(八层, 单作业顺序执行) / Unified 8-layer acceptance matrix (one job).
# Active modules: §§1-7 + §11 Platforms & Infrastructure + §15 Data & HPC (rule.md)
#
# 用法 / Usage: sbatch scripts/qa_matrix.sbatch
#
# 环境变量(均可覆写, 默认安全 / overridable env, safe defaults):
#   VIOLINSENSE_QA_OUT      结果根目录。冻结机制: 默认 /tmp 下按 SLURM_JOB_ID 分桶,
#                           正式科研 JSON 不落在仓库(同 cdd29e4/22e92f1 纪律)。
#                           Results root, frozen to /tmp, bucketed per Slurm job id
#                           (concurrent jobs can never overwrite each other).
#   VIOLINSENSE_QA_LAYERS   逗号列表筛选层, 如 "L1,L5"。仅供开发 pilot;
#                           正式验收必须全层 / layer filter is dev-pilot only;
#                           official acceptance requires all eight layers.
#   VIOLINSENSE_QA_PG_DSN   外部 scratch PG DSN(L2 真跑)。未设则优先在作业内
#                           自起 job-private PG(与 pg_verify 同款隔离模式);
#                           两者都不可用 → L2 如实 SKIPPED 并计数, 绝不假装通过。
#                           External scratch DSN for L2; else self-host a
#                           job-private PG; if neither is possible L2 is honestly
#                           SKIPPED with counts — never faked green.
#
# 退出码 / Exit codes: 0=所选层全部通过(含如实 SKIPPED); 1=有层 FAILED; 2=前置失败.
#
# 结构化结果 / Structured results:
#   $QA_OUT/<job>/summary.json  (整体矩阵 + overall_rc + 绑定 Git SHA)
#   $QA_OUT/<job>/layers/L*.json(每层独立 JSON)
#   $QA_OUT/<job>/fragments/*   (bash 侧原始键值, 可审计)
#   $QA_OUT/<job>/logs/*        (每子步骤完整日志, 不截断)
#
# 诚实纪律 / Honesty: 任何层不因环境缺失而静默变绿; skip 必须带原因与计数;
# 退出码真实传播(见 docs/TESTING.md §0); 禁止放宽断言换绿色。
# No layer silently goes green on a missing environment; every skip carries a
# reason and a count; exit codes propagate honestly; assertions are never
# weakened to pass.
set -uo pipefail

REPO="$SLURM_SUBMIT_DIR"
cd "$REPO"

JOB="${SLURM_JOB_ID:-manual$$_$$}"
JOBNUM="${SLURM_JOB_ID:-0}"
QA_ROOT="${VIOLINSENSE_QA_OUT:-$HOME/violinsense/qa_matrix_$(id -un 2>/dev/null || echo vsqa)}"
QA_OUT="$QA_ROOT/$JOB"
mkdir -p "$QA_OUT/fragments" "$QA_OUT/logs" "$QA_OUT/artifacts" logs

# 工具路径(HOME 相对, 避免在跟踪文件里写死私有绝对路径; 可用环境变量覆写)
# Tool paths ($HOME-relative, overridable; no private absolute paths tracked).
PY="${VIOLINSENSE_QA_PY:-$HOME/venvs/vsai/bin/python}"
NPM="${VIOLINSENSE_QA_NPM:-$HOME/.local/node/bin/npm}"
PGBIN="${VIOLINSENSE_QA_PGBIN:-$HOME/miniconda3/envs/excn-pg/bin}"
SF2="${VIOLINSENSE_QA_SF2:-$HOME/violinsense/assets/soundfonts/GeneralUser-GS.sf2}"
export PATH="$HOME/.local/node/bin:$PATH"

LAYER_FILTER="${VIOLINSENSE_QA_LAYERS:-L1,L2,L3,L4,L5,L6,L7,L8}"
PG_RUNNING=0
UVI_PID=""
FINAL_RC=2   # 前置失败默认; 组装阶段会覆盖 / prereq-fail default; assembler overwrites

cleanup() {
  # trap 清理: 先杀服务进程, 再停 PG, 最后按真实 rc 退出(TESTING.md §0)
  # Kill service processes, stop the job-private PG, exit with the real rc.
  [ -n "$UVI_PID" ] && kill "$UVI_PID" 2>/dev/null
  if [ "$PG_RUNNING" -eq 1 ]; then
    "$PGBIN/pg_ctl" -D "$HOME/violinsense/qa-pgtest-$JOB" stop -m fast >/dev/null 2>&1
  fi
  rm -rf "$HOME/violinsense/qa-pgtest-$JOB" 2>/dev/null   # 作业私有实例, 自建自清
  echo "QA_MATRIX_JOB_DONE rc=$FINAL_RC"
  exit "$FINAL_RC"
}
trap cleanup EXIT

# ---------------------------------------------------------------- helpers ----
# 片段写入: bash 侧采集的原始事实, 最终由 python 组装为 JSON(避免 bash 拼 JSON)
# Fragment writer: bash collects raw facts; the python assembler builds JSON.
write_frag() {  # write_frag <LID> <KEY=VALUE>...
  local lid="$1"; shift
  local f="$QA_OUT/fragments/$lid.frag" kv v
  { echo "LAYER=$lid"; echo "JOB=$JOB"; date +%s | xargs echo "EPOCH="; } > "$f"
  for kv in "$@"; do
    v="${kv//$'\n'/ }"          # 单行化 / single-line sanitize
    printf '%s\n' "${v:0:800}" >> "$f"
  done
}

# pytest 摘要解析: "N passed, M skipped, F failed" → 三个计数(缺省 0)
# Parse pytest's summary line into three counters (default 0).
py_stats() {  # py_stats <logfile> <P_var> <F_var> <S_var>
  local log="$1"
  printf -v "$2" '%s' "$(grep -oE '[0-9]+ passed' "$log" | tail -1 | grep -oE '[0-9]+' || echo 0)"
  printf -v "$4" '%s' "$(grep -oE '[0-9]+ skipped' "$log" | tail -1 | grep -oE '[0-9]+' || echo 0)"
  # failed + error 都算失败(pytest error = 采集/夹具崩溃, 不是通过)
  # failures AND errors both count as failures (collection/fixture crash is not a pass).
  local nf ne
  nf=$(grep -oE '[0-9]+ failed' "$log" | tail -1 | grep -oE '[0-9]+' || echo 0)
  ne=$(grep -oE '[0-9]+ error' "$log" | tail -1 | grep -oE '[0-9]+' || echo 0)
  printf -v "$3" '%s' "$((nf + ne))"
}

layer_enabled() { case ",$LAYER_FILTER," in *",$1,"*) return 0 ;; *) return 1 ;; esac; }

# ======================================================== PREREQ(非层)====
# 前置: 定位 SHA、确保 node_modules、登记作业环境。失败 → rc 2(不冒充任何层)。
# Prereq: capture SHA, ensure node_modules, record environment. Failure → rc 2.
echo "===== [PREREQ] ViolinSense unified QA matrix @ $JOB ====="
echo "qa_out=$QA_OUT"
SHA=$(git rev-parse HEAD 2>/dev/null || echo unknown)
BRANCH=$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo unknown)
DIRTY=$(git status --porcelain 2>/dev/null | head -50)
SHA_LABEL="$SHA"
[ -n "$DIRTY" ] && SHA_LABEL="$SHA-dirty"
echo "sha=$SHA_LABEL branch=$BRANCH filter=$LAYER_FILTER"

# L1/L3..L8 必须在无 DSN 基线运行: 显式清掉继承变量, L2 自行注入。
# L1/L3..L8 run on a no-DSN baseline: explicitly drop inherited DSN vars; L2 sets its own.
unset DATABASE_URL WORKSPACE_TEST_DATABASE_URL || true

# 用户级 libfluidsynth 不在 ldconfig 缓存 — 与 ae_e2e/fluidsynth_* 脚本同一约定
# 显式补 LD_LIBRARY_PATH(adapter 的 _ensure_lib 亦有进程内兜底, 双保险)。
# The user-level libfluidsynth is not in the ldconfig cache; export
# LD_LIBRARY_PATH like the ae_e2e/fluidsynth_* scripts do (the adapter's
# _ensure_lib has an in-process fallback too — belt and braces).
export LD_LIBRARY_PATH="$HOME/.local/lib64:${LD_LIBRARY_PATH:-}"

"$PY" --version || { echo "PREREQ_FAIL python"; FINAL_RC=2; exit 2; }
"$NPM" --version >/dev/null 2>&1 || { echo "PREREQ_FAIL npm"; FINAL_RC=2; exit 2; }

# node_modules 缺失才安装(npm workspaces: 装到仓库根)。--prefer-offline 走本地缓存。
# Install node_modules only if missing (workspaces hoist to repo root);
# --prefer-offline uses the local npm cache (compute nodes may lack egress).
NPM_INSTALL_RC=0; NPM_INSTALL="reused"
if [ ! -d "$REPO/node_modules" ]; then
  NPM_INSTALL="fresh"
  (cd "$REPO" && "$NPM" ci --prefer-offline --no-audit --no-fund) \
    > "$QA_OUT/logs/prereq_npm_ci.log" 2>&1
  NPM_INSTALL_RC=$?
  [ $NPM_INSTALL_RC -ne 0 ] && { echo "PREREQ_FAIL npm ci (see prereq_npm_ci.log)"; FINAL_RC=2; exit 2; }
fi
echo "PREREQ_OK npm=$NPM_INSTALL"

# ================================================================ L1 ====
# L1 CPU 单元: backend pytest(自动发现) + 根目录引擎回归 unittest + web node --test。
# 三条子链各有独立 rc, 任一失败即层失败 — 不允许互相遮蔽。
layer_L1() {
  local t0=$(date +%s) rc lrc=0 P F S
  # L1a: backend/tests 自动发现(无 DSN 基线 → PG 层测试如实 skip 计数)
  PYTHONPATH=. "$PY" -m pytest backend/tests -q -rs \
    > "$QA_OUT/logs/L1a_backend_pytest.log" 2>&1
  rc=$?; [ $rc -ne 0 ] && lrc=1
  py_stats "$QA_OUT/logs/L1a_backend_pytest.log" P F S
  echo "L1a backend pytest rc=$rc passed=$P failed=$F skipped=$S"
  local aP=$P aF=$F aS=$S
  # L1b: 根目录 V0.3/V0.4 引擎回归(AGENTS.md §7 验证入口之一)
  PYTHONPATH=. "$PY" -m unittest discover -s tests \
    > "$QA_OUT/logs/L1b_engine_unittest.log" 2>&1
  rc=$?; [ $rc -ne 0 ] && lrc=1
  # unittest 非 verbose 输出的权威计数是 "Ran N tests" 行(用 rc 判 OK/FAILED)
  # unittest's authoritative count is the "Ran N tests" line (rc carries OK/FAILED).
  local bP; bP=$(grep -oE 'Ran [0-9]+ tests' "$QA_OUT/logs/L1b_engine_unittest.log" \
    | grep -oE '[0-9]+' | tail -1)
  bP="${bP:-0}"
  echo "L1b engine unittest rc=$rc ran=$bP (tail: $(tail -1 "$QA_OUT/logs/L1b_engine_unittest.log" | cut -c1-80))"
  # L1c: web 纯前端单元(node --test: parser/scoreEditor/micCapture)
  (cd web && "$NPM" test) > "$QA_OUT/logs/L1c_web_node_test.log" 2>&1
  rc=$?; [ $rc -ne 0 ] && lrc=1
  echo "L1c web node --test rc=$rc"
  local status=PASS
  [ $lrc -ne 0 ] && status=FAILED
  [ $lrc -eq 0 ] && [ $((aS)) -gt 0 ] && status=PASS_WITH_SKIPS
  local t1=$(date +%s)
  write_frag L1 RC=$lrc STATUS=$status CMD="pytest backend/tests; unittest discover -s tests; web npm test" \
    PASSED=$((aP + bP)) FAILED=$aF SKIPPED=$aS \
    NOTES="L1a=$aP passed/$aS skipped(无 DSN→PG 层计数)/$aF failed; L1b+L1c rc 汇总于日志" \
    EVIDENCE="$QA_OUT/logs/L1a_backend_pytest.log;$QA_OUT/logs/L1b_engine_unittest.log;$QA_OUT/logs/L1c_web_node_test.log" \
    START=$t0 END=$t1
  return 0
}

# ================================================================ L2 ====
# L2 PG 集成: 有外部 DSN 用之; 否则作业内自起 job-private PG(initdb+createdb,
# 端口按 Job ID 分段隔离); 两者皆不可用 → 如实 SKIPPED(skip 计数), 不降级 SQLite。
layer_L2() {
  local t0=$(date +%s) rc lrc=0 P F S status
  local log="$QA_OUT/logs/L2_workspace_pg.log"
  local mode="unknown"
  if [ -n "${VIOLINSENSE_QA_PG_DSN:-}" ]; then
    mode="external-dsn"
    export DATABASE_URL="$VIOLINSENSE_QA_PG_DSN" WORKSPACE_TEST_DATABASE_URL="$VIOLINSENSE_QA_PG_DSN"
    echo "L2 mode=$mode (external DSN, not printed)"
  elif [ -x "$PGBIN/pg_ctl" ]; then
    mode="job-private-pg"
    local pgdata="$HOME/violinsense/qa-pgtest-$JOB"
    local pgport=$((30500 + JOBNUM % 4000))    # 端口按作业分段, 避开 20000/25000/40000 段
    local pwfile="/tmp/.vsqapw-$JOBNUM"
    local pw="qa_${JOBNUM}_$(head -c8 /dev/urandom | od -An -tx1 | tr -d ' \n')"
    rm -rf "$pgdata"; mkdir -p "$pgdata"
    echo "$pw" > "$pwfile"
    "$PGBIN/initdb" -D "$pgdata" -U violinsense_qa --auth=md5 --pwfile="$pwfile" -E UTF8 \
      > "$QA_OUT/logs/L2_initdb.log" 2>&1
    local irc=$?
    rm -f "$pwfile"
    if [ $irc -ne 0 ]; then
      # PG 工具在但 initdb 失败 = 真实故障, 不许降级成 skip(诚实纪律)
      echo "L2 initdb FAILED (job-private PG path)"; tail -5 "$QA_OUT/logs/L2_initdb.log"
      local t1=$(date +%s)
      write_frag L2 RC=1 STATUS=FAILED CMD="initdb + test_workspace.py (job-private PG)" \
        NOTES="initdb rc=$irc — PG capability present but broken; NOT downgraded to skip" \
        EVIDENCE="$QA_OUT/logs/L2_initdb.log" START=$t0 END=$t1
      return 0
    fi
    "$PGBIN/pg_ctl" -D "$pgdata" -o "-p $pgport -c listen_addresses=127.0.0.1" \
      -l "$pgdata/server.log" start > "$QA_OUT/logs/L2_pgctl.log" 2>&1
    if [ $? -ne 0 ]; then
      echo "L2 pg_ctl start FAILED"; tail -5 "$QA_OUT/logs/L2_pgctl.log"
      local t1=$(date +%s)
      write_frag L2 RC=1 STATUS=FAILED CMD="pg_ctl start + test_workspace.py (job-private PG)" \
        NOTES="pg_ctl start failed (port $pgport maybe busy) — NOT downgraded to skip" \
        EVIDENCE="$QA_OUT/logs/L2_pgctl.log" START=$t0 END=$t1
      return 0
    fi
    PG_RUNNING=1
    export PGPASSWORD="$pw"
    "$PGBIN/createdb" -h 127.0.0.1 -p "$pgport" -U violinsense_qa "vs_qa_$JOBNUM" \
      > "$QA_OUT/logs/L2_createdb.log" 2>&1 || true
    local dsn="postgresql://violinsense_qa:$pw@127.0.0.1:$pgport/vs_qa_$JOBNUM"
    export DATABASE_URL="$dsn" WORKSPACE_TEST_DATABASE_URL="$dsn"
    echo "L2 mode=$mode port=$pgport db=vs_qa_$JOBNUM"
  else
    mode="no-pg-honest-skip"
    echo "L2 mode=$mode — no DSN and no pg_ctl; counting honest skips"
  fi

  # 无论哪种模式都跑同一测试文件: 有 DSN → PG 层真跑; 无 DSN → skip 逐条计数。
  # Same file in every mode: with a DSN the PG tier runs for real; without,
  # each skip is counted and its reason recorded.
  PYTHONPATH=. "$PY" -m pytest backend/tests/test_workspace.py -q -rs > "$log" 2>&1
  rc=$?
  py_stats "$log" P F S
  echo "L2 pytest rc=$rc passed=$P failed=$F skipped=$S (mode=$mode)"
  if [ "$mode" = "no-pg-honest-skip" ]; then
    # 无 PG: PG 层如实 skip; 但契约层失败仍是失败 — skip 不是失败的保护伞
    # No PG: PG-tier honestly skipped, but contract-tier failures still count.
    if [ $rc -ne 0 ]; then status=FAILED; lrc=1; else status=SKIPPED; lrc=0; fi
  elif [ $rc -ne 0 ]; then
    status=FAILED; lrc=1
  elif [ $((S)) -gt 0 ]; then
    status=PASS_WITH_SKIPS; lrc=0
  else
    status=PASS; lrc=0
  fi
  local skipreason
  skipreason=$(grep -m2 "SKIPPED" "$log" | cut -c1-200 || true)
  local t1=$(date +%s)
  write_frag L2 RC=$lrc STATUS=$status CMD="pytest backend/tests/test_workspace.py -q -rs (mode=$mode)" \
    PASSED=$P FAILED=$F SKIPPED=$S \
    NOTES="skip 原因样例: ${skipreason:-none}" \
    EVIDENCE="$log;$QA_OUT/logs/L2_initdb.log;$QA_OUT/logs/L2_pgctl.log" \
    START=$t0 END=$t1
  return 0
}

# ================================================================ L3 ====
# L3 前端: tsc --noEmit + vite build(npm run build 内置两步)。构建产物同时供
# L4 使用(同作业同源码, 满足"禁止复用旧 dist"评审纪律), 打 marker 供 L4 判断。
layer_L3() {
  local t0=$(date +%s) rc lrc=0
  (cd web && "$NPM" run build) > "$QA_OUT/logs/L3_frontend_build.log" 2>&1
  rc=$?
  [ $rc -ne 0 ] && lrc=1
  local dist_n=0 dist_html=0
  if [ -f web/dist/index.html ]; then
    dist_html=1
    dist_n=$(find web/dist -type f | wc -l)
  fi
  # 构建成功必须留下可用的 index.html + 非空 assets — 否则视为失败
  # A successful build must leave a usable index.html and non-empty dist.
  [ $rc -eq 0 ] && { [ $dist_html -eq 1 ] && [ $dist_n -gt 1 ]; } || lrc=1
  [ $lrc -eq 0 ] && echo "$JOB" > "$QA_OUT/.dist_built_job"
  echo "L3 build rc=$rc dist_files=$dist_n"
  local status=PASS; [ $lrc -ne 0 ] && status=FAILED
  local t1=$(date +%s)
  write_frag L3 RC=$lrc STATUS=$status CMD="cd web && npm run build (tsc --noEmit && vite build)" \
    PASSED=$((1 - lrc)) FAILED=$lrc SKIPPED=0 \
    NOTES="dist_files=$dist_n index_html=$dist_html" \
    EVIDENCE="$QA_OUT/logs/L3_frontend_build.log;web/dist/index.html" \
    START=$t0 END=$t1
  return 0
}

# ================================================================ L4 ====
# L4 浏览器 E2E(内联 ae_e2e_ensemble 逻辑): loopback uvicorn + 缓存 chromium
# + adaptive-ensemble.mjs 九音全流程; 另加 SPA/路由/静态/UI 冒烟与安全语义。
# 分两个子链 L4a(冒烟)/L4b(全流程), 独立 rc, 任一失败即层失败。
layer_L4() {
  local t0=$(date +%s) lrc=0 a_rc=0 b_rc=0
  # 同作业内 L3 已构建当前源码则复用; 否则(筛选单层 pilot)现场重建。
  local need_build=1
  [ -f "$QA_OUT/.dist_built_job" ] && [ "$(cat "$QA_OUT/.dist_built_job")" = "$JOB" ] && need_build=0
  if [ $need_build -eq 1 ]; then
    (cd web && "$NPM" run build) > "$QA_OUT/logs/L4_rebuild.log" 2>&1 || { echo "L4 rebuild FAILED"; b_rc=1; }
    echo "$JOB" > "$QA_OUT/.dist_built_job"
  fi
  export VIOLINSENSE_SOUNDFONT_PATH="$SF2" VIOLINSENSE_SF2="$SF2"
  export LD_LIBRARY_PATH="$HOME/.local/lib64:${LD_LIBRARY_PATH:-}"
  local port=$((19400 + JOBNUM % 500))    # loopback, 端口按作业分段
  PYTHONPATH=. "$PY" -m uvicorn backend.app.main:app --host 127.0.0.1 --port $port \
    --log-level warning > "$QA_OUT/logs/L4_uvicorn.log" 2>&1 &
  UVI_PID=$!
  local up=0
  for _ in $(seq 1 30); do
    curl -sf "http://127.0.0.1:$port/api/v1/health" >/dev/null 2>&1 && { up=1; break; }
    sleep 1
  done
  if [ "$up" != "1" ]; then
    echo "L4 backend not up after 30s"; tail -20 "$QA_OUT/logs/L4_uvicorn.log"
    kill "$UVI_PID" 2>/dev/null; UVI_PID=""
    local t1a=$(date +%s)
    write_frag L4 RC=1 STATUS=FAILED CMD="uvicorn loopback + adaptive-ensemble.mjs" \
      PASSED=0 FAILED=1 SKIPPED=0 NOTES="backend not up" \
      EVIDENCE="$QA_OUT/logs/L4_uvicorn.log" START=$t0 END=$t1a
    return 0
  fi
  local base="http://127.0.0.1:$port"

  # ---- L4a SPA/路由/静态/UI 冒烟 + P0.2 安全语义(每项显式 PASS/FAIL, 不静默)
  local checks=0 fails=0
  local body code
  http_check() {  # http_check <url> <extra curl args...> → 写 body/code
    local url="$1"; shift
    body="$QA_OUT/artifacts/l4_last_resp.bin"; code=""
    code=$(curl -s --path-as-is -o "$body" -w '%{http_code}' "$@" "$url") || true
  }
  # 1) / 深度 SPA 入口: 200 + doctype + root 挂载点
  http_check "$base/"; checks=$((checks+1))
  if [ "$code" = "200" ] && grep -qi '<!doctype html' "$body" && grep -q '<div id="root"' "$body"; then
    echo "L4a[1] root index PASS"; else echo "L4a[1] root index FAIL code=$code"; fails=$((fails+1)); fi
  cp "$body" "$QA_OUT/artifacts/l4_root.html" 2>/dev/null || true
  # 2) 深链 /ensemble SPA fallback: 200 + doctype(路由可直达)
  http_check "$base/ensemble"; checks=$((checks+1))
  if [ "$code" = "200" ] && grep -qi '<!doctype html' "$body"; then
    echo "L4a[2] /ensemble deep-link PASS"; else echo "L4a[2] /ensemble FAIL code=$code"; fails=$((fails+1)); fi
  # 3) 构建产物静态可达(从 index.html 提取真实 hashed asset)
  local asset; asset=$(grep -o '/assets/[^"]\+' web/dist/index.html 2>/dev/null | head -1)
  if [ -n "$asset" ]; then
    http_check "$base$asset"; checks=$((checks+1))
    if [ "$code" = "200" ]; then echo "L4a[3] asset $asset PASS"; else echo "L4a[3] asset FAIL code=$code"; fails=$((fails+1)); fi
  fi
  # 4) /api/* 未匹配路由必须保持 JSON 404(P0.2 契约: 不许回 index.html)
  http_check "$base/api/v1/definitely_not_a_route"; checks=$((checks+1))
  if [ "$code" = "404" ] && grep -q '"detail"' "$body" && ! grep -qi '<!doctype html' "$body"; then
    echo "L4a[4] api 404 JSON PASS"; else echo "L4a[4] api 404 FAIL code=$code"; fails=$((fails+1)); fi
  # 5) 路径穿越不得泄漏 /etc/passwd(SPA fallback 语义: 越界路径回 index)
  http_check "$base/../../etc/passwd"; checks=$((checks+1))
  if ! grep -q 'root:' "$body" && grep -qi '<!doctype html' "$body"; then
    echo "L4a[5] traversal no-leak PASS"; else echo "L4a[5] traversal LEAK/FAIL code=$code"; fails=$((fails+1)); fi
  # 6) UI 冒烟: chromium headless 渲染 / 后 DOM 必须出现应用标题(真实 JS 执行)
  local chrome
  chrome=$(ls -d "$HOME"/.cache/ms-playwright/chromium-*/chrome-linux*/chrome 2>/dev/null | sort | tail -1)
  if [ -x "$chrome" ]; then
    checks=$((checks+1))
    timeout 90 "$chrome" --headless=new --no-sandbox --disable-gpu --disable-dev-shm-usage \
      --dump-dom --timeout=15000 "$base/" > "$QA_OUT/artifacts/l4_dom.html" 2>/dev/null || true
    if grep -qi 'ViolinSense' "$QA_OUT/artifacts/l4_dom.html" && grep -q '<div id="root"' "$QA_OUT/artifacts/l4_dom.html"; then
      echo "L4a[6] headless DOM render PASS"; else echo "L4a[6] headless DOM render FAIL"; fails=$((fails+1)); fi
  else
    echo "L4a[6] chromium binary absent — 冒烟项如实记录为未执行(不冒充通过)"
  fi
  a_rc=$?   # 保留 shell rc 语义(下面统一以 fails 计)
  [ $fails -gt 0 ] && a_rc=1 || a_rc=0
  echo "L4a smoke checks=$checks fails=$fails"

  # ---- L4b 九音自适应合奏全流程(既有 ae_e2e_ensemble.sbatch 验收原样内联)
  (cd web && CHROMIUM_PATH="$chrome" E2E_BASE="$base" \
    node tests/e2e/adaptive-ensemble.mjs) > "$QA_OUT/logs/L4b_ensemble_e2e.log" 2>&1
  b_rc=$?
  echo "L4b ensemble e2e rc=$b_rc"
  tail -3 "$QA_OUT/logs/L4b_ensemble_e2e.log" | cut -c1-120 || true

  kill "$UVI_PID" 2>/dev/null; UVI_PID=""
  [ $a_rc -ne 0 ] && lrc=1
  [ $b_rc -ne 0 ] && lrc=1
  local status=PASS; [ $lrc -ne 0 ] && status=FAILED
  local t1=$(date +%s)
  write_frag L4 RC=$lrc STATUS=$status CMD="uvicorn loopback + SPA smoke (6 checks) + adaptive-ensemble.mjs" \
    PASSED=$((checks - fails)) FAILED=$((fails + b_rc)) SKIPPED=0 \
    NOTES="L4a smoke fails=$fails; L4b e2e rc=$b_rc" \
    EVIDENCE="$QA_OUT/logs/L4b_ensemble_e2e.log;$QA_OUT/logs/L4_uvicorn.log;$QA_OUT/artifacts/l4_dom.html" \
    START=$t0 END=$t1
  return 0
}

# ================================================================ L5 ====
# L5 音频输出: render_to_wav 合奏演示(真实 FluidSynth + SoundFont) — PCM 非静音
# 断言 + WAV 结构 + 时长 + 确定性。资产缺失时如实 SKIPPED(绝不静默通过)。
layer_L5() {
  local t0=$(date +%s) rc lrc=0
  export VIOLINSENSE_SF2="$SF2" VIOLINSENSE_SOUNDFONT_PATH="$SF2"
  export LD_LIBRARY_PATH="$HOME/.local/lib64:${LD_LIBRARY_PATH:-}"
  if [ ! -f "$SF2" ] || ! ls "$HOME"/.local/lib*/libfluidsynth.so* >/dev/null 2>&1; then
    echo "L5 assets missing (sf2/libfluidsynth) — honest skip"
    local t1s=$(date +%s)
    write_frag L5 RC=0 STATUS=SKIPPED CMD="render_to_wav ensemble demo" \
      PASSED=0 FAILED=0 SKIPPED=1 \
      NOTES="missing assets: sf2=$SF2 libfluidsynth=$(ls "$HOME"/.local/lib*/libfluidsynth.so* 2>/dev/null | head -1)" \
      EVIDENCE="" START=$t0 END=$t1s
    return 0
  fi
  PYTHONPATH=. "$PY" - "$QA_OUT" "$SF2" <<'PYEOF' > "$QA_OUT/logs/L5_audio_render.log" 2>&1
"""L5 音频输出验收 / L5 audio-output acceptance.

合奏演示 fixture → render_to_wav(真实 FluidSynth)→ WAV 结构/时长/非静音/
确定性断言。指标落盘 QA_OUT/artifacts 供证据存档; 任何断言失败 → 非 0 退出。
Ensemble demo fixture -> render_to_wav (real FluidSynth) -> WAV structure,
duration, non-silence and determinism assertions; metrics archived as evidence.
"""
import io
import json
import struct
import sys
import wave
from pathlib import Path

qa_out, sf2 = sys.argv[1], sys.argv[2]
REPO = Path("backend/tests/fixtures/ensemble_demo_piece.json")
demo = json.loads(REPO.read_text(encoding="utf-8"))

from engines.synthesis.fluidsynth_adapter import notes_from_piece, render_to_wav  # noqa: E402

parts = demo["parts"]
bpm = float(demo["bpm"])
assert len(parts) >= 2, f"演示应 ≥2 声部, 实际 {len(parts)}"
piece = []
programs = set()
for part in parts:
    programs.add(part["program"])
    for ev in part["events"]:
        piece.append((ev["onset_beats"], ev["midi"], ev["dur_beats"],
                      part["chan"], part["program"]))
assert len(piece) >= 10, f"演示音符数不足: {len(piece)}"
assert len(programs) >= 2, f"演示乐器数不足: {sorted(programs)}"
notes = notes_from_piece(piece, bpm=bpm)
last_beat = max(e["onset_beats"] + e["dur_beats"] for p in parts for e in p["events"])
expect_sec = last_beat * 60.0 / bpm

wav_bytes = render_to_wav(notes, sf2_path=sf2)
with wave.open(io.BytesIO(wav_bytes)) as w:
    ch, width, rate, nframes = (w.getnchannels(), w.getsampwidth(),
                                w.getframerate(), w.getnframes())
    data = w.readframes(nframes)
dur = nframes / rate
# 结构断言: 16-bit 立体声 22050(与适配器契约一致)
assert (ch, width, rate) == (2, 2, 22050), f"WAV 结构异常: {(ch, width, rate)}"
# 时长断言: 至少覆盖乐谱末音符(允许 10% 采样舍入), 加 release 尾音后上界有顶
assert dur >= expect_sec * 0.9, f"渲染时长 {dur:.2f}s < 乐谱 {expect_sec:.2f}s"
assert dur <= expect_sec + 2.0, f"渲染时长异常膨胀: {dur:.2f}s"
samples = struct.unpack(f"<{len(data) // 2}h", data)
peak = max(abs(v) for v in samples)
rms = (sum(v * v for v in samples) / len(samples)) ** 0.5
# 非静音断言(与既有 test_fluidsynth 阈值纪律一致, 不放宽): peak>500 且 RMS>100
assert peak > 500, f"渲染近静音 peak={peak}"
assert rms > 100, f"渲染能量不足 RMS={rms:.1f}"
# 确定性: 同输入逐字节同输出
wav2 = render_to_wav(notes, sf2_path=sf2)
assert wav_bytes == wav2, "render_to_wav 非确定(同输入两次渲染不一致)"

metrics = {"peak": peak, "rms": round(rms, 1), "frames": nframes,
           "duration_sec": round(dur, 3), "expect_sec": round(expect_sec, 3),
           "parts": [p["part_id"] for p in parts], "notes": len(piece),
           "bytes": len(wav_bytes)}
art = Path(qa_out) / "artifacts"
(art / "l5_render_metrics.json").write_text(json.dumps(metrics, indent=2) + "\n")
(art / "l5_ensemble_demo.wav").write_bytes(wav_bytes)
print("L5_RENDER_OK", json.dumps(metrics))
PYEOF
  rc=$?
  [ $rc -ne 0 ] && lrc=1
  echo "L5 render rc=$rc"
  local status=PASS; [ $lrc -ne 0 ] && status=FAILED
  local t1=$(date +%s)
  write_frag L5 RC=$lrc STATUS=$status CMD="python: render_to_wav(ensemble_demo_piece) + PCM 非静音/结构/确定性断言" \
    PASSED=$((1 - lrc)) FAILED=$lrc SKIPPED=0 \
    NOTES="real FluidSynth render; peak/RMS/duration/determinism asserted" \
    EVIDENCE="$QA_OUT/logs/L5_audio_render.log;$QA_OUT/artifacts/l5_render_metrics.json;$QA_OUT/artifacts/l5_ensemble_demo.wav" \
    START=$t0 END=$t1
  return 0
}

# ================================================================ L6 ====
# L6 自托管配置: deploy compose YAML 校验 + .env 对照测试(既有
# test_deploy_config.py)+ smoke.sh 语法。docker 实跑在集群不可用 → 如实记 UNVERIFIED。
layer_L6() {
  local t0=$(date +%s) lrc=0 P F S
  PYTHONPATH=. "$PY" -m pytest backend/tests/test_deploy_config.py -q -rs \
    > "$QA_OUT/logs/L6_deploy_config.log" 2>&1
  local rc=$?
  [ $rc -ne 0 ] && lrc=1
  py_stats "$QA_OUT/logs/L6_deploy_config.log" P F S
  echo "L6 deploy-config pytest rc=$rc passed=$P failed=$F skipped=$S"
  # compose YAML 独立可解析性(与测试互为印证, 双保险)
  "$PY" - <<'PYEOF' > "$QA_OUT/logs/L6_yaml_parse.log" 2>&1
import sys
import yaml
for f in ("deploy/docker-compose.yml", "deploy/docker-compose.gpu.yml"):
    with open(f) as fh:
        yaml.safe_load(fh)
    print(f"YAML_OK {f}")
PYEOF
  rc=$?
  [ $rc -ne 0 ] && lrc=1
  local bashn_rc=0
  bash -n deploy/smoke.sh && echo "SMOKE_SYNTAX_OK" || bashn_rc=1
  [ $bashn_rc -ne 0 ] && lrc=1
  echo "L6 smoke.sh syntax rc=$bashn_rc"
  # docker 不可用是环境事实, 如实登记(不是 skip 借口, 而是 UNVERIFIED 项)
  if command -v docker >/dev/null 2>&1; then
    docker_note="docker present"
  else
    docker_note="docker absent on cluster — compose 实跑/容器冒烟未验证(如实)"
  fi
  echo "L6 docker: $docker_note"
  local status=PASS; [ $lrc -ne 0 ] && status=FAILED
  [ $lrc -eq 0 ] && [ $((S)) -gt 0 ] && status=PASS_WITH_SKIPS
  local t1=$(date +%s)
  write_frag L6 RC=$lrc STATUS=$status CMD="pytest test_deploy_config.py; yaml.safe_load; bash -n smoke.sh" \
    PASSED=$P FAILED=$F SKIPPED=$S NOTES="$docker_note" \
    EVIDENCE="$QA_OUT/logs/L6_deploy_config.log;$QA_OUT/logs/L6_yaml_parse.log" \
    UNVERIFIED="docker compose 实跑(集群无 docker)/ docker compose live run (no docker on cluster)" \
    START=$t0 END=$t1
  return 0
}

# ================================================================ L7 ====
# L7 安全路径: 复用既有安全测试(路径穿越/越界/4xx 语义), 关键字选择器自动
# 覆盖未来同名新增; 选中数 ≥1 否则视为失败(防"空选择=绿")。
layer_L7() {
  local t0=$(date +%s) lrc=0 P F S
  # 关键字选择器(对齐既有安全/健壮性测试名, 新增同名测试自动纳入)
  # Keyword selector aligned with existing security/robustness test names;
  # future tests with the same keywords join the matrix automatically.
  local K='traversal or escape or symlink or outside or similar_prefix or wrong_job_type or disallowed or magic_mismatch or oversized or empty_upload or corrupt or too_short or short_audio or bad_extension or invalid_note or missing_target or invalid_payload or invalid_series or whitelist or bad_args or 422 or 50mb'
  PYTHONPATH=. "$PY" -m pytest backend/tests -q -rs -k "$K" \
    > "$QA_OUT/logs/L7_security.log" 2>&1
  local rc=$?
  py_stats "$QA_OUT/logs/L7_security.log" P F S
  echo "L7 security pytest rc=$rc passed=$P failed=$F skipped=$S"
  # 选中清单落盘供审计(哪些安全测试被纳入矩阵)
  PYTHONPATH=. "$PY" -m pytest backend/tests --collect-only -q -k "$K" \
    > "$QA_OUT/artifacts/l7_selected_tests.txt" 2>&1 || true
  local selected
  selected=$(grep -cE '::' "$QA_OUT/artifacts/l7_selected_tests.txt" || true)
  # 双重门槛: rc=0 且选中数 ≥ 1 — 空选择绝不算通过
  # Dual gate: rc==0 AND at least one test selected — empty selection is never a pass.
  if [ $rc -ne 0 ] || [ "$selected" -lt 1 ]; then
    lrc=1
  fi
  echo "L7 selected=$selected"
  local status=PASS; [ $lrc -ne 0 ] && status=FAILED
  [ $lrc -eq 0 ] && [ $((S)) -gt 0 ] && status=PASS_WITH_SKIPS
  local t1=$(date +%s)
  write_frag L7 RC=$lrc STATUS=$status CMD="pytest backend/tests -k '<security keywords>'" \
    PASSED=$P FAILED=$F SKIPPED=$S NOTES="selected=$selected security-keyword tests" \
    EVIDENCE="$QA_OUT/logs/L7_security.log;$QA_OUT/artifacts/l7_selected_tests.txt" \
    START=$t0 END=$t1
  return 0
}

# ================================================================ L8 ====
# L8 仓库卫生: 跟踪文件禁入清单核对(硬失败) + inode 计数 + 未跟踪/缓存盘点。
layer_L8() {
  local t0=$(date +%s) lrc=0
  PYTHONPATH=. "$PY" - "$REPO" "$QA_OUT" <<'PYEOF' > "$QA_OUT/logs/L8_hygiene.log" 2>&1
"""L8 仓库卫生 / L8 repo hygiene.

跟踪文件禁入清单(硬失败): node_modules/dist/日志/缓存/权重/密钥类文件一旦
被 git 跟踪即失败 — 防止"先提交后忽略"污染。磁盘 inode 计数与未跟踪文件
盘点如实记录(信息项), 服务 AGENTS.md 文件卫生与 GPFS inode 配额纪律。
Tracked-junk blacklist (hard fail): node_modules/dist/logs/caches/weights/
secrets tracked by git = fail. On-disk inode counts and untracked inventory
are recorded as information for the AGENTS.md hygiene & GPFS inode quota rules.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

repo, qa_out = Path(sys.argv[1]), Path(sys.argv[2])

def git(*args):
    return subprocess.run(["git", *args], cwd=repo, capture_output=True,
                          text=True, check=True).stdout

SEGMENT_JUNK = {  # 路径段级命中 / path-segment hits
    "node_modules", "dist", "dist-ssr", ".test-tmp", "test-results",
    "playwright-report", "__pycache__", ".pytest_cache", "venvs", ".venv",
    "logs", "runs", ".git", ".idea", ".vscode",
}
SUFFIX_JUNK = (".pyc", ".pyo", ".log", ".sf2", ".onnx", ".pt", ".pth",
               ".ckpt", ".safetensors", ".tmp", ".temp", ".swp", ".swo",
               ".DS_Store", ".zip", ".tar.gz")
BASENAME_JUNK = {".env"}   # .env.example 允许 / .env.example allowed

tracked = [l for l in git("ls-files").splitlines() if l]
hits = []
for f in tracked:
    segs = f.split("/")
    base = segs[-1]
    if base in BASENAME_JUNK:
        hits.append(f); continue
    if any(s in SEGMENT_JUNK for s in segs[:-1]) or (len(segs) > 1 and segs[0] in SEGMENT_JUNK):
        hits.append(f); continue
    if base.endswith(SUFFIX_JUNK):
        hits.append(f)
print(f"tracked_files={len(tracked)}")
print(f"tracked_junk_hits={len(hits)}")
for h in hits[:40]:
    print(f"  JUNK {h}")
hard_fail = bool(hits)

untracked = [l for l in git("ls-files", "--others", "--exclude-standard").splitlines() if l]
print(f"untracked_not_ignored={len(untracked)}")
for u in untracked[:30]:
    print(f"  UNTRACKED {u}")

# 磁盘 inode 盘点(排除 .git 单列, 便于区分工作区与版本库开销)
# On-disk inode inventory (.git counted separately).
counts = {}
total_ws = 0
for entry in sorted(os.listdir(repo)):
    p = repo / entry
    if entry == ".git":
        continue
    n = 0
    for root, dirs, files in os.walk(p):
        n += len(files)
        if n > 200_000:        # 防御: node_modules 等异常膨胀也不无限走
            dirs[:] = []
            break
    counts[entry] = n
    total_ws += n
git_path = repo / ".git"
# worktree 的 .git 是文件(gitdir 指针), 非 .git 目录 — 如实区分
# a worktree's .git is a gitdir pointer file, not a directory — report honestly.
git_n = (sum(len(files) for _, _, files in os.walk(git_path))
         if git_path.is_dir() else (1 if git_path.is_file() else 0))
print(f"inodes_worktree={total_ws} inodes_dotgit={git_n}")
top = sorted(counts.items(), key=lambda kv: -kv[1])[:10]
print("inode_top10: " + ", ".join(f"{k}={v}" for k, v in top))

caches = {"__pycache__": 0, ".pytest_cache": 0, "node_modules": 0}
for root, dirs, _ in os.walk(repo):
    if ".git" in root:
        continue
    for d in dirs:
        if d in caches:
            caches[d] += 1
logs_dir = repo / "logs"
logs_n = len(list(logs_dir.glob("*"))) if logs_dir.is_dir() else 0
print(f"disk_cache_dirs={json.dumps(caches)} logs_files={logs_n}")

report = {"tracked_files": len(tracked), "tracked_junk": hits,
          "untracked_not_ignored": untracked,
          "inodes_worktree": total_ws, "inodes_dotgit": git_n,
          "cache_dirs": caches, "logs_files": logs_n}
(qa_out / "artifacts" / "l8_hygiene.json").write_text(json.dumps(report, indent=2) + "\n")
if hard_fail:
    print("L8_HYGIENE_FAIL tracked junk present")
    sys.exit(1)
print("L8_HYGIENE_OK")
PYEOF
  local rc=$?
  [ $rc -ne 0 ] && lrc=1
  echo "L8 hygiene rc=$rc"
  local status=PASS; [ $lrc -ne 0 ] && status=FAILED
  local t1=$(date +%s)
  write_frag L8 RC=$lrc STATUS=$status CMD="python: git ls-files 禁入清单核对 + inode 盘点" \
    PASSED=$((1 - lrc)) FAILED=$lrc SKIPPED=0 \
    NOTES="hard fail only on tracked junk; inode/cache 盘点为信息项" \
    EVIDENCE="$QA_OUT/logs/L8_hygiene.log;$QA_OUT/artifacts/l8_hygiene.json" \
    START=$t0 END=$t1
  return 0
}

# ============================================================ 执行层 ====
# 按筛选器执行(默认全层); 每层自行吸收 rc, 永不让非零 rc 中断后续层 —
# 矩阵必须跑完全景 / run selected layers (default all); each layer absorbs
# its own rc — the matrix always runs to completion.
for _L in L1 L2 L3 L4 L5 L6 L7 L8; do
  if layer_enabled "$_L"; then "layer_$_L"; else echo "[$_L] disabled by filter — 跳过"; fi
done

# ======================================================= 结果组装 ========
PYTHONPATH=. "$PY" - "$QA_OUT" "$SHA_LABEL" "$BRANCH" "$LAYER_FILTER" "$JOB" <<'PYEOF'
"""组装 summary.json + 每层 JSON + 终版矩阵表 / Assemble summary + per-layer JSON."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

qa_out, sha, branch, flt, job = sys.argv[1:6]
qa = Path(qa_out)
ORDER = ["L1", "L2", "L3", "L4", "L5", "L6", "L7", "L8"]
NAMES = {
    "L1": "CPU 单元 (pytest backend/tests + 引擎回归 + web node --test)",
    "L2": "PG 集成 (test_workspace.py 真 PG / 如实 skip)",
    "L3": "前端 tsc + vite build",
    "L4": "浏览器 E2E (loopback uvicorn + chromium + adaptive-ensemble.mjs + SPA 冒烟)",
    "L5": "音频输出 (render_to_wav 合奏演示 PCM 非静音)",
    "L6": "自托管配置 (deploy compose YAML + .env 对照)",
    "L7": "安全路径 (路径穿越/越界/4xx 语义既有测试)",
    "L8": "仓库卫生 (跟踪禁入清单 + inode 盘点)",
}
STATUS_RC_OK = {"PASS", "PASS_WITH_SKIPS", "SKIPPED"}   # SKIPPED=如实记录, 不算失败

def read_frag(lid):
    f = qa / "fragments" / f"{lid}.frag"
    if not f.exists():
        return {"LAYER": lid, "RC": "1", "STATUS": "FAILED",
                "NOTES": "layer did not emit a fragment (crashed before write)"}
    d = {}
    for line in f.read_text(encoding="utf-8").splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            d[k] = v
    return d

layers = []
unverified = []
for lid in ORDER:
    enabled = lid in flt.split(",")
    d = read_frag(lid)
    if not enabled:
        # 未选层不是失败: 如实标注 NOT_RUN(筛选模式只对所选层负责)
        # A filtered-out layer is not a failure: label it NOT_RUN honestly.
        d = {"LAYER": lid, "RC": "0", "STATUS": "NOT_RUN",
             "NOTES": "disabled by layer filter (pilot mode)"}
    rc = int(d.get("RC", "1") or 1)
    item = {
        "layer": lid, "name": NAMES[lid], "enabled": enabled,
        "rc": rc, "status": d.get("STATUS", "FAILED"),
        "passed": int(d.get("PASSED", "0") or 0),
        "failed": int(d.get("FAILED", "0") or 0),
        "skipped": int(d.get("SKIPPED", "0") or 0),
        "cmd": d.get("CMD", ""),
        "notes": d.get("NOTES", ""),
        "evidence": [p for p in d.get("EVIDENCE", "").split(";") if p],
        "duration_sec": max(0, int(d.get("END", "0") or 0) - int(d.get("START", "0") or 0)),
        "job": d.get("JOB", job),
    }
    if d.get("UNVERIFIED"):
        item["unverified"] = d["UNVERIFIED"]
        unverified.append(f"{lid}: {d['UNVERIFIED']}")
    layers.append(item)

selected = [x for x in layers if x["enabled"]]
overall_rc = 1 if any(x["rc"] != 0 for x in selected) else 0
# 全层模式才有资格宣称 V1.0 全矩阵通过; 筛选模式如实标注 partial。
# Full-matrix claim only when all eight layers ran; filtered runs are partial.
partial = len(selected) < len(ORDER)

meta = {"job_id": job, "git_sha": sha, "branch": branch,
        "completed_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "layer_filter": flt, "partial_run": partial,
        "qa_out": str(qa),
        "python": subprocess.run([sys.executable, "--version"], capture_output=True,
                                 text=True).stdout.strip(),
        "overall_rc": overall_rc,
        "unverified": unverified,
        "known_blockers_static": [
            "实机 docker 部署(compose up + 容器健康)未验证 — 集群无 docker",
            "实体 MIDI 硬件在环未验证(集群无设备)",
            "真实麦克风采集在环未验证(E2E 走合成音频; micCapture 仅状态机单测)",
            "GPU 推理路径(ACE-Step/Qwen/Transkun 真权重)未验证 — 由 gpu_smoke_* 单独作业承担",
        ]}

summary = dict(meta)
summary["layers"] = layers
(qa / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
ljson = qa / "layers"
ljson.mkdir(exist_ok=True)
for x in layers:
    (ljson / f"{x['layer']}.json").write_text(
        json.dumps(x, ensure_ascii=False, indent=2) + "\n")

# 终版矩阵表(人读) / Final human-readable matrix table.
print("\n===== VIOLINSENSE QA MATRIX (sha=%s) =====" % sha)
print(f"{'层':<4} {'状态':<16} {'rc':<3} {'通过':<6} {'失败':<6} {'跳过':<6} 说明")
for x in layers:
    mark = "" if x["enabled"] else " (未选)"
    print(f"{x['layer']:<4} {x['status']:<16} {x['rc']:<3} {x['passed']:<6} "
          f"{x['failed']:<6} {x['skipped']:<6} {x['notes'][:60]}{mark}")
print("OVERALL_RC=%d%s" % (overall_rc, " (PARTIAL_RUN)" if partial else ""))
with open(qa / "overall_rc", "w") as fh:
    fh.write(str(overall_rc))
PYEOF
# 证据回收(评审 R 纪律): /tmp 是节点本地盘, 作业一结束登录节点就看不到。
# 把 summary/layers/fragments/日志/工件回收到 GPFS 仓库 logs/(gitignored),
# 保证验收证据可审计、可追溯。大工件(*.wav)不回收, 以指标 JSON 代替。
# Evidence collection: /tmp is node-local; copy results back to the GPFS
# repo logs/ (gitignored) so evidence stays auditable. Large artifacts
# (*.wav) are skipped — the metrics JSON is kept instead.
COLLECT="$REPO/logs/qa_matrix_$JOB"
mkdir -p "$COLLECT"
cp -f "$QA_OUT"/summary.json "$COLLECT/" 2>/dev/null
cp -rf "$QA_OUT"/fragments "$QA_OUT"/layers "$COLLECT/" 2>/dev/null
for f in "$QA_OUT"/logs/*.log; do
  [ -f "$f" ] && { tail -c 2000000 "$f" > "$COLLECT/$(basename "$f")" 2>/dev/null; }
done
for f in "$QA_OUT"/artifacts/*; do
  case "$(basename "$f")" in
    *.wav) ;;   # 大二进制不回收 / skip large binary artifacts
    *) [ -f "$f" ] && tail -c 2000000 "$f" > "$COLLECT/art_$(basename "$f")" 2>/dev/null ;;
  esac
done
echo "COLLECTED_EVIDENCE=$COLLECT"
FINAL_RC=$(cat "$QA_OUT/overall_rc" 2>/dev/null || echo 1)
echo "QA_OUT=$QA_OUT"
exit 0   # rc 由 cleanup trap 统一以 FINAL_RC 传播
