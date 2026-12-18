#!/bin/bash
#SBATCH -J preview-verify
#SBATCH -p 64c512g
#SBATCH -t 00:20:00
#SBATCH -c 4
#SBATCH --mem=8G
#SBATCH -o logs/preview_verify_%j.out
#SBATCH -e logs/preview_verify_%j.err

# R6-P3 发布验收: vite preview 静态形态 + loopback uvicorn 双形态核验。
# 形态 A = vite preview(等价 Cloudflare Pages 纯静态托管): 无后端时首页进
#   Browser Local Mode、SPA 深链可渲染不白屏、服务端专属页给自托管文案。
# 形态 B = loopback uvicorn(零环境变量, 挂同一 dist): /workspace 无 PG 返回
#   503 database_unavailable, 浏览器端如实降级为本地存储(不白屏不伪造)。
# 另含: dist 完整性 + 产物安全扫描 + backend/tests skip 审计(-rs)独立复跑。
# R6-P3 release acceptance: vite preview (Pages-like static) and loopback
# uvicorn (zero-env) both serve the same dist; no-backend must land in
# Browser Local Mode honestly, SPA deep links must render, server-only
# panels must state self-host requirements. Plus dist integrity/secret scan
# and an independent backend/tests skip audit.
#
# npm 布局注意 / npm layout note: 仓库根是 npm workspace 根(workspaces=["web"]),
# 依赖提升到 <repo>/node_modules — vite/playwright 的 .bin 都在根, web/ 下没有。

set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

NPM="$HOME/.local/node/bin/npm"
PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
CHROME=$(ls -d "$HOME"/.cache/ms-playwright/chromium-*/chrome-linux64/chrome 2>/dev/null | head -1)
JOB="$SLURM_JOB_ID"
PREVIEW_PORT=$((18000 + JOB % 500))
UVI_PORT=$((19000 + JOB % 500))
PREVIEW_BASE="http://127.0.0.1:$PREVIEW_PORT"
UVI_BASE="http://127.0.0.1:$UVI_PORT"
OUTD="$SLURM_SUBMIT_DIR/logs/preview_verify_$JOB"
export OUTD
mkdir -p "$OUTD"
RC=0
PVPID=""; UVIPID=""

# workspace 提升: vite / playwright 都从依赖提升根找 / hoisted deps live at root
VITE_BIN="$SLURM_SUBMIT_DIR/node_modules/.bin/vite"
[ -x "$VITE_BIN" ] || VITE_BIN="$SLURM_SUBMIT_DIR/web/node_modules/.bin/vite"
PW_DIR="$SLURM_SUBMIT_DIR/node_modules/playwright"
[ -d "$PW_DIR" ] || PW_DIR="$SLURM_SUBMIT_DIR/web/node_modules/playwright"

wait_url() { # $1=url $2=expect_code $3=name — 冷节点首导入可能远超 6s, 轮询不盲睡
  local url="$1" expect="$2" name="$3" code="" i
  for i in $(seq 1 45); do
    code=$(curl -s -o /dev/null -w "%{http_code}" "$url" 2>/dev/null)
    if [ "$code" = "$expect" ]; then echo "${name}_UP try=$i"; return 0; fi
    sleep 2
  done
  echo "${name}_TIMEOUT last_code=$code"
  return 1
}

cleanup() {
  [ -n "$PVPID" ] && kill "$PVPID" 2>/dev/null || true
  [ -n "$UVIPID" ] && kill "$UVIPID" 2>/dev/null || true
  echo "PREVIEW_VERIFY_DONE rc=$RC"
  exit "$RC"
}
trap cleanup EXIT

stage() { echo "== $1 =="; }

# ---- A. 前端构建(纯本地模式: 不设 VITE_API_BASE_URL) ------------------------
stage "A) frontend build (Browser-Local build, VITE_API_BASE_URL unset)"
cd "$SLURM_SUBMIT_DIR/web"
"$NPM" install --prefer-offline --no-audit --no-fund > "$OUTD/npm_install.log" 2>&1
NPM_RC=$?
echo "NPM_INSTALL_RC=$NPM_RC"
[ "$NPM_RC" = "0" ] || { RC=1; tail -5 "$OUTD/npm_install.log"; exit 1; }
unset VITE_API_BASE_URL
"$NPM" run build > "$OUTD/fe_build.log" 2>&1
BUILD_RC=$?
echo "FE_BUILD_RC=$BUILD_RC"
[ "$BUILD_RC" = "0" ] || { RC=1; tail -10 "$OUTD/fe_build.log"; exit 1; }

# ---- B. dist 完整性 + 产物安全扫描 ------------------------------------------
stage "B) dist integrity + built-artifact secret scan"
DIST="$SLURM_SUBMIT_DIR/web/dist"
[ -f "$DIST/index.html" ] || { echo "DIST_INDEX_MISSING"; RC=1; exit 1; }
N_ASSETS=$(find "$DIST/assets" -type f 2>/dev/null | wc -l)
echo "DIST_ASSET_FILES=$N_ASSETS"
[ "$N_ASSETS" -gt 0 ] || { echo "DIST_ASSETS_EMPTY"; RC=1; exit 1; }
[ -f "$DIST/_redirects" ] && echo "DIST_REDIRECTS=present ($(cat "$DIST/_redirects" | tr -s ' '))" \
  || { echo "DIST_REDIRECTS=MISSING"; RC=1; }
INDEX_REFS=$(grep -o 'assets/[A-Za-z0-9._-]*' "$DIST/index.html" | sort -u)
REF_OK=1
for f in $INDEX_REFS; do
  [ -f "$DIST/$f" ] || { echo "INDEX_REF_MISSING=$f"; REF_OK=0; }
done
echo "INDEX_REFS_RESOLVED=$REF_OK"
[ "$REF_OK" = "1" ] || RC=1
SECRET_HITS=$(grep -rlE "/dssg|cyrus\.liu|pi\.sjtu|sjtu\.edu|node0[0-9]{2,}|BEGIN (RSA|OPENSSH|EC) PRIVATE|ssh-rsa AAAA" \
  "$DIST" 2>/dev/null | wc -l)
echo "DIST_SECRET_HITS=$SECRET_HITS (expect 0)"
[ "$SECRET_HITS" = "0" ] || { RC=1; grep -rlE "/dssg|cyrus\.liu" "$DIST" | head -5; }
echo "DIST_SIZE_MB=$(du -sm "$DIST" | cut -f1)"
echo "DIST_FILES=$(find "$DIST" -type f | wc -l)"

# ---- C. 形态 A: vite preview 纯静态 + chromium -------------------------------
stage "C) vite preview (static, NO backend) — local mode + SPA deep links"
cd "$SLURM_SUBMIT_DIR/web"
[ -x "$VITE_BIN" ] || { echo "VITE_BIN_MISSING ($VITE_BIN)"; RC=1; exit 1; }
"$VITE_BIN" preview --host 127.0.0.1 --port "$PREVIEW_PORT" --strictPort \
  > "$OUTD/vite_preview.log" 2>&1 &
PVPID=$!
if wait_url "$PREVIEW_BASE/" 200 PREVIEW; then :; else RC=1; tail -10 "$OUTD/vite_preview.log"; fi
# SPA 深链(vite preview appType=spa 历史回退; Cloudflare Pages 由 _redirects 承担)
DEEP_OK=1
for route in /ensemble /workspace /scores /maestro /models /practice /studio-music /upload /exams; do
  code=$(curl -s -o /dev/null -w "%{http_code}" -H "Accept: text/html" "$PREVIEW_BASE$route")
  ctype=$(curl -s -o /dev/null -w "%{content_type}" -H "Accept: text/html" "$PREVIEW_BASE$route")
  echo "DEEP_LINK $route -> $code $ctype"
  { [ "$code" = "200" ] && printf '%s' "$ctype" | grep -q "text/html"; } || DEEP_OK=0
done
echo "PREVIEW_DEEP_LINK_OK=$DEEP_OK"
[ "$DEEP_OK" = "1" ] || RC=1

# /api/* 在纯静态托管上的行为(实测): vite preview 的 SPA 回退与 Cloudflare
# Pages 的 _redirects 一样, 把未知路径回成 index.html(200 HTML)。
# 前端探测契约: 非 JSON/非健康响应一律解析失败 → null → 本地模式(不白屏)。
API404=$(curl -s -o /dev/null -w "%{http_code}" "$PREVIEW_BASE/api/v1/health")
echo "PREVIEW_API_HEALTH_NOHTML=$API404 (SPA fallback, same as Pages _redirects; app must stay in local mode)"

if [ -n "$CHROME" ] && [ -f "$PW_DIR/package.json" ]; then
  export CHROME_BIN="$CHROME" PW_MODULE="$PW_DIR" PREVIEW_BASE
  node - > "$OUTD/preview_browser.json" 2> "$OUTD/preview_browser.err" <<'NODEEOF'
const { chromium } = require(process.env.PW_MODULE);
(async () => {
  const base = process.env.PREVIEW_BASE;
  const b = await chromium.launch({ executablePath: process.env.CHROME_BIN,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const results = {};
  const routes = ['/', '/ensemble', '/workspace', '/scores', '/maestro',
    '/models', '/practice', '/studio-music', '/upload'];
  for (const r of routes) {
    const p = await b.newPage();
    const errs = [];
    p.on('pageerror', (e) => errs.push(String(e).slice(0, 100)));
    await p.goto(base + r, { waitUntil: 'load', timeout: 30000 });
    await p.waitForTimeout(1200);
    const text = await p.evaluate(() => document.body.innerText);
    results[r] = {
      chars: text.length,
      pageErrors: errs,
      localMode: /Browser Local Mode|浏览器本地模式/.test(text),
      selfHostCopy: /self-?host|自托管|Backend Required|后端未连接|未连接后端|No backend configured|not connected/i.test(text),
    };
    await p.close();
  }
  console.log('PREVIEW_BROWSER_JSON=' + JSON.stringify(results));
  await b.close();
})().catch((e) => { console.error('BROWSER_FAIL', String(e).slice(0, 300)); process.exit(1); });
NODEEOF
  BROWSER_RC=$?
  echo "PREVIEW_BROWSER_RC=$BROWSER_RC"
  [ "$BROWSER_RC" = "0" ] || { RC=1; tail -5 "$OUTD/preview_browser.err"; }
  # 断言: 各路由非空渲染(>200 字符, 非白屏) + 零 pageerror + 首页本地模式
  node - <<'NODEEOF'
const fs = require('fs');
const line = fs.readFileSync(process.env.OUTD + '/preview_browser.json', 'utf8');
const m = line.match(/PREVIEW_BROWSER_JSON=(\{.*\})/s);
if (!m) { console.error('NO_BROWSER_JSON'); process.exit(1); }
const r = JSON.parse(m[1]);
let fail = 0;
const minChars = { '/': 400 };
for (const [route, info] of Object.entries(r)) {
  const need = minChars[route] || 200;
  const blank = info.chars < need;
  const errs = info.pageErrors.length > 0;
  console.log(`ROUTE ${route} chars=${info.chars} pageErrors=${info.pageErrors.length} localMode=${info.localMode} selfHostCopy=${info.selfHostCopy}`);
  if (blank || errs) fail = 1;
}
if (!r['/'].localMode) { console.log('HOME_NOT_LOCAL_MODE'); fail = 1; }
for (const route of ['/maestro', '/studio-music', '/upload', '/scores']) {
  if (!r[route].selfHostCopy) { console.log(`NO_SELFHOST_COPY ${route}`); fail = 1; }
}
process.exit(fail);
NODEEOF
  ASSERT_RC=$?
  echo "PREVIEW_ASSERT_RC=$ASSERT_RC"
  [ "$ASSERT_RC" = "0" ] || RC=1
else
  echo "CHROME_OR_PLAYWRIGHT_MISSING — browser stage honestly UNVERIFIED"
  echo "  chrome=[$CHROME] pw_dir=[$PW_DIR]"
  RC=1
fi
kill "$PVPID" 2>/dev/null || true
PVPID=""

# ---- D. 形态 B: loopback uvicorn(零环境, 无 PG) → 503 诚实降级 ---------------
stage "D) loopback uvicorn (zero-env, no PG) — raw 503 contract + browser degradation"
cd "$SLURM_SUBMIT_DIR"
env -i HOME="$HOME" PATH="/usr/bin:/bin:$HOME/.local/node/bin" \
  LD_LIBRARY_PATH="$HOME/.local/lib64" PYTHONPATH="$SLURM_SUBMIT_DIR" \
  VIOLINSENSE_DIST_DIR="$DIST" \
  "$PY" -m uvicorn backend.app.main:app --host 127.0.0.1 --port "$UVI_PORT" \
  --log-level warning > "$OUTD/uvicorn.log" 2>&1 &
UVIPID=$!
UVI_OK=0
if wait_url "$UVI_BASE/api/v1/health" 200 UVI; then UVI_OK=1; else RC=1; tail -20 "$OUTD/uvicorn.log"; fi
WS_RAW=$(curl -s -w "\n%{http_code}" "$UVI_BASE/api/v1/workspace/assets")
WS_CODE=$(printf '%s' "$WS_RAW" | tail -1)
WS_BODY=$(printf '%s' "$WS_RAW" | head -1)
echo "UVI_WORKSPACE_CODE=$WS_CODE (expect 503)"
echo "UVI_WORKSPACE_BODY=${WS_BODY:0:160}"
printf '%s' "$WS_BODY" | grep -q "database_unavailable" || { echo "WS_NO_MACHINE_REASON"; RC=1; }
[ "$WS_CODE" = "503" ] || RC=1
# 同源 SPA 深链(uvicorn 静态挂载形态)
SPA_CODE=$(curl -s -o /dev/null -w "%{http_code}" -H "Accept: text/html" "$UVI_BASE/ensemble")
echo "UVI_SPA_DEEP_ENSEMBLE=$SPA_CODE (expect 200)"
[ "$SPA_CODE" = "200" ] || RC=1
# 浏览器: workspace 503 → 诚实降级文案; 不白屏
if [ -n "$CHROME" ] && [ -f "$PW_DIR/package.json" ]; then
  export CHROME_BIN="$CHROME" PW_MODULE="$PW_DIR" UVI_BASE
  node - > "$OUTD/uvi_browser.json" 2>> "$OUTD/preview_browser.err" <<'NODEEOF'
const { chromium } = require(process.env.PW_MODULE);
(async () => {
  const b = await chromium.launch({ executablePath: process.env.CHROME_BIN,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', (e) => errs.push(String(e).slice(0, 100)));
  // 注入 api base 指向本 uvicorn(同源) — 否则空 base = 直接本地模式, 走不到 503 分支。
  // Inject api base pointing at this uvicorn (same-origin); empty base would
  // short-circuit to local mode and never exercise the 503 degradation branch.
  await p.addInitScript(
    (v) => window.localStorage.setItem('violinsense_api_base', v),
    process.env.UVI_BASE,
  );
  await p.goto(process.env.UVI_BASE + '/workspace', { waitUntil: 'load', timeout: 30000 });
  await p.waitForTimeout(2500);
  const text = await p.evaluate(() => document.body.innerText);
  console.log('UVI_BROWSER_JSON=' + JSON.stringify({
    chars: text.length,
    pageErrors: errs,
    degraded503: /503 database_unavailable|degraded to browser-local|降级为浏览器本地/.test(text),
  }));
  await b.close();
})().catch((e) => { console.error('BROWSER_FAIL', String(e).slice(0, 300)); process.exit(1); });
NODEEOF
  UVI_BROWSER_RC=$?
  echo "UVI_BROWSER_RC=$UVI_BROWSER_RC"
  [ "$UVI_BROWSER_RC" = "0" ] || { RC=1; tail -3 "$OUTD/preview_browser.err"; }
  node - <<'NODEEOF'
const fs = require('fs');
const line = fs.readFileSync(process.env.OUTD + '/uvi_browser.json', 'utf8');
const m = line.match(/UVI_BROWSER_JSON=(\{.*\})/s);
if (!m) { console.error('NO_UVI_JSON'); process.exit(1); }
const r = JSON.parse(m[1]);
console.log(`UVI_WORKSPACE chars=${r.chars} pageErrors=${r.pageErrors.length} degraded503=${r.degraded503}`);
let fail = 0;
if (r.chars < 200) fail = 1;
if (r.pageErrors.length > 0) fail = 1;
if (!r.degraded503) { console.log('NO_503_DEGRADED_COPY'); fail = 1; }
process.exit(fail);
NODEEOF
  UVI_ASSERT_RC=$?
  echo "UVI_ASSERT_RC=$UVI_ASSERT_RC"
  [ "$UVI_ASSERT_RC" = "0" ] || RC=1
else
  echo "CHROME_OR_PLAYWRIGHT_MISSING (stage D) — honestly UNVERIFIED"
  RC=1
fi
kill "$UVIPID" 2>/dev/null || true
UVIPID=""

# ---- E. backend/tests skip 审计(独立复跑, 本 worktree @ 3213567) ------------
stage "E) backend/tests skip audit (pytest -rs, independent re-run)"
cd "$SLURM_SUBMIT_DIR"
PYTHONPATH="$SLURM_SUBMIT_DIR" LD_LIBRARY_PATH="$HOME/.local/lib64" \
  "$PY" -m pytest backend/tests -q -rs > "$OUTD/pytest_rs.log" 2>&1
PYTEST_RC=$?
echo "PYTEST_RC=$PYTEST_RC"
grep "^SKIPPED" "$OUTD/pytest_rs.log" > "$OUTD/skip_lines.txt" || true
echo "SKIP_LINES=$(wc -l < "$OUTD/skip_lines.txt")"
tail -2 "$OUTD/pytest_rs.log"
[ "$PYTEST_RC" = "0" ] || RC=1

# ---- 汇总 --------------------------------------------------------------------
stage "SUMMARY"
cat > "$OUTD/summary.json" <<EOF
{
  "job": $JOB,
  "sha": "$(git -C "$SLURM_SUBMIT_DIR" rev-parse --short HEAD 2>/dev/null || echo unknown)",
  "npm_install_rc": $NPM_RC,
  "fe_build_rc": $BUILD_RC,
  "dist_asset_files": $N_ASSETS,
  "dist_secret_hits": $SECRET_HITS,
  "preview_deep_link_ok": $DEEP_OK,
  "preview_browser_rc": ${BROWSER_RC:-null},
  "preview_assert_rc": ${ASSERT_RC:-null},
  "uvi_health_up": $UVI_OK,
  "uvi_workspace_503": "${WS_CODE:-}",
  "uvi_browser_rc": ${UVI_BROWSER_RC:-null},
  "uvi_assert_rc": ${UVI_ASSERT_RC:-null},
  "pytest_rc": $PYTEST_RC,
  "skip_count": $(wc -l < "$OUTD/skip_lines.txt"),
  "overall_rc": $RC
}
EOF
cat "$OUTD/summary.json"
echo "PREVIEW_VERIFY_RC=$RC"
