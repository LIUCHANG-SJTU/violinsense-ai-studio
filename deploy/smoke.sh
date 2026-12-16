#!/usr/bin/env bash
# ==============================================================================
# 范围声明 / Scope: V1.0 工作流 O(Self-hosted Platform) 新增 — 部署冒烟脚本。
#   New deployment smoke script; reads deploy files only, touches no app code.
#
# ViolinSense AI Studio — deploy/smoke.sh
#
# 做什么 / What it does (docker 实机路径 / real-docker path):
#   1) docker compose config 双重语法校验(cpu 单文件 + gpu override 合并)
#   2) compose up(postgres + backend + frontend, 独立 project=violinsense-smoke)
#   3) 健康检查 /api/v1/health + 关键端点 200(/api/v1/models, 前端 /)
#   4) down -v 清理冒烟卷(独立 project 名 → 不会动正式部署的 pgdata)
#
# 诚实边界 / Honesty boundary (不得虚报 / never fake):
#   - 本集群(HPC/Slurm)无 docker CLI: 走 SKIP 分支并给出 sbatch 替代说明,
#     SKIP 不是 PASS, 验收记录必须如实标注"未实机验收"。
#     On this Slurm cluster there is no docker: the script prints the sbatch
#     alternative and exits 3 (SMOKE_SKIPPED). SKIP is not PASS.
#   - 本脚本只证明 "栈能起 + 健康端点 200", 不证明 GPU 推理/OMR 质量 —
#     那些走 benchmarks(见 docs/DEPLOYMENT.md §6)。
#     This script proves "stack boots + health 200", not GPU/OMR quality.
#
# 退出码 / Exit codes: 0=SMOKE_PASS, 1=SMOKE_FAIL, 3=SMOKE_SKIPPED(no docker)
#
# 用法 / Usage (from repo root):
#   bash deploy/smoke.sh
#   SMOKE_KEEP=1 bash deploy/smoke.sh   # 保留栈在运行 / keep stack running
# ==============================================================================
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECT="violinsense-smoke"
ENV_FILE="$REPO_ROOT/deploy/.env"
ENV_EXAMPLE="$REPO_ROOT/deploy/.env.example"

# 环境文件优先级: deploy/.env(用户私有) > deploy/.env.example(模板默认)。
# Env-file precedence: deploy/.env (private) > deploy/.env.example (template).
COMPOSE_ENV="--env-file $ENV_EXAMPLE"
if [ -f "$ENV_FILE" ]; then
    COMPOSE_ENV="--env-file $ENV_FILE"
fi

COMPOSE_BASE="docker compose -p $PROJECT -f $REPO_ROOT/deploy/docker-compose.yml $COMPOSE_ENV"

cleanup() {
    # 默认清理冒烟栈与卷; SMOKE_KEEP=1 保留(便于人工检查)。
    # Tear down the smoke stack by default; SMOKE_KEEP=1 keeps it for inspection.
    if [ "${SMOKE_KEEP:-0}" != "1" ]; then
        echo "== cleanup: compose down -v (project=$PROJECT) =="
        $COMPOSE_BASE --profile cpu down -v >/dev/null 2>&1 || true
    else
        echo "== SMOKE_KEEP=1 — 保留栈运行(手动清理: docker compose -p $PROJECT --profile cpu down -v)"
    fi
}
trap cleanup EXIT

# --- [0] docker 可用性(诚实分支) / docker availability (honest branch) -------
if ! command -v docker >/dev/null 2>&1; then
    cat <<'EOF'
SMOKE_SKIPPED (exit 3): 本机无 docker CLI — 未做任何 docker 实机验收, 如实记录。
No docker CLI on this machine — no docker acceptance was performed.

HPC/Slurm 替代路径(集群无 docker 时的事实标准) / HPC sbatch alternative:
  1) 后端冒烟(计算节点起 uvicorn + curl /api/v1/health):
       sbatch scripts/smoke_backend.sbatch
     日志落 logs/smoke_<job>.out, 末尾 SMOKE_ALL_OK 才算通过。
  2) 全量回归(对齐/合奏/Score Studio/FluidSynth + benchmark V1.2/V2):
       sbatch scripts/align_regression.sbatch
  3) 集群不提供 docker; 不要把本 SKIP 记为 docker 实机部署验收。
EOF
    exit 3
fi

FAIL=0

# --- [1] compose 配置语法校验 / config syntax validation ---------------------
echo "== [1] docker compose config (cpu) =="
$COMPOSE_BASE --profile cpu config -q || FAIL=1
echo "== [1b] docker compose config (cpu + gpu override 合并) =="
docker compose -p "$PROJECT" \
    -f "$REPO_ROOT/deploy/docker-compose.yml" \
    -f "$REPO_ROOT/deploy/docker-compose.gpu.yml" \
    $COMPOSE_ENV --profile gpu config -q || FAIL=1

# --- [2] 启动栈 / bring the stack up ----------------------------------------
echo "== [2] compose up --build (postgres + backend + frontend) =="
$COMPOSE_BASE --profile cpu up -d --build || { FAIL=1; echo "SMOKE_FAIL: compose up 失败"; exit 1; }

# 从 compose 拿映射端口(不重复解析 .env, 单一事实来源)。
# Resolve mapped ports via compose itself (single source of truth).
BACKEND_HOSTPORT="$($COMPOSE_BASE --profile cpu port backend 8000 2>/dev/null | sed 's/.*://')"
FRONTEND_HOSTPORT="$($COMPOSE_BASE --profile cpu port frontend 80 2>/dev/null | sed 's/.*://')"
BACKEND_URL="http://127.0.0.1:${BACKEND_HOSTPORT:-8000}"
FRONTEND_URL="http://127.0.0.1:${FRONTEND_HOSTPORT:-3000}"
echo "backend=$BACKEND_URL frontend=$FRONTEND_URL"

# --- [3] 健康检查 + 关键端点 / health + key endpoints ------------------------
echo "== [3] wait for /api/v1/health =="
HEALTH_OK=0
for _ in $(seq 1 40); do
    if curl -sf "$BACKEND_URL/api/v1/health" -o /tmp/vs_smoke_health.json; then
        HEALTH_OK=1
        break
    fi
    sleep 3
done
if [ "$HEALTH_OK" = "1" ]; then
    echo "health payload: $(cat /tmp/vs_smoke_health.json)"
    rm -f /tmp/vs_smoke_health.json
else
    echo "SMOKE_FAIL: /api/v1/health 在 120s 内未就绪"
    $COMPOSE_BASE --profile cpu logs --tail=40 backend || true
    FAIL=1
fi

check_200() { # $1=URL  $2=标签
    local code
    code="$(curl -s -o /dev/null -w '%{http_code}' "$1")"
    if [ "$code" = "200" ]; then
        echo "OK 200  $2 $1"
    else
        echo "SMOKE_FAIL: $2 $1 → HTTP $code (期望 200)"
        FAIL=1
    fi
}
check_200 "$BACKEND_URL/api/v1/health" "backend health"
check_200 "$BACKEND_URL/api/v1/models" "backend models registry"
check_200 "$FRONTEND_URL/" "frontend nginx index"
# SPA 回退契约: 深链也应 200 回 index.html(与后端 SPA fallback 行为一致)。
# SPA fallback contract: deep links must also return 200 index.html.
check_200 "$FRONTEND_URL/studio/deep-link-check" "frontend SPA fallback"

# --- [4] 结论 / verdict ------------------------------------------------------
if [ "$FAIL" = "0" ]; then
    echo "SMOKE_PASS (docker 实机验收通过: 栈可启动 + 健康端点 200)"
    exit 0
else
    echo "SMOKE_FAIL (docker 实机验收未通过 — 上方条目为准)"
    exit 1
fi
