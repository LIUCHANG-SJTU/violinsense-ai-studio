#!/bin/bash
# ViolinSense 工作区文件卫生 v2(V0.5 评审加固版)
#
# 安全机制(V0.4 版的风险全部封堵):
#   - 默认 --dry-run; 仅显式 --apply 才删除
#   - 删除前经 sacct/squeue 核对: 任何 RUNNING/PENDING 作业的日志不删
#   - 正式数据库/模型/数据集/用户音频/Git 文件永久排除(白名单外不碰)
#   - 禁止无条件删除固定 pgdata(该路径规则已废除; 测试实例按 Job ID 隔离)
#   - 不清理其他项目与旧备份工作区(旧工作区仅清其 logs/ 下过期文件)
#   - 临时口令文件仅在对应作业已终态后清理
#   - 输出清理清单 + 数量 + 容量 + inode 统计
#
# 用法: bash scripts/cleanup_workspace.sh            (默认 dry-run)
#       bash scripts/cleanup_workspace.sh --apply    (实际删除)
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OLD_WS="$HOME/violinsense/violinsense-ai-studio-main"
MODE="dry"
[ "${1:-}" = "--apply" ] && MODE="apply"

deleted=0; freed_kb=0; would_del=0; would_kb=0

# 运行中的作业集合(其日志与任何产物一律保护)
ACTIVE_JOBS=$(squeue -u "$USER" -h -o "%i" 2>/dev/null | tr '\n' ' ')
job_is_active() {
  local jid="$1"
  for a in $ACTIVE_JOBS; do [ "$a" = "$jid" ] && return 0; done
  return 1
}

delete() {  # delete <path> — 只在实际删除成功时计数(apply 模式); dry 模式单独计
  local p="$1"
  [ -e "$p" ] || return 0
  local sz kb
  sz=$(stat -c%s "$p" 2>/dev/null || echo 0)
  kb=$((sz / 1024))
  if [ "$MODE" = "apply" ]; then
    if rm -rf "$p" 2>/dev/null && [ ! -e "$p" ]; then
      freed_kb=$((freed_kb + kb))
      deleted=$((deleted + 1))
      echo "  DEL  $p (${kb}K)"
    else
      echo "  FAIL $p (deletion failed — NOT counted as success)"
    fi
  else
    would_del=$((would_del + 1))
    would_kb=$((would_kb + kb))
    echo "  WOULD-DEL  $p (${kb}K)"
  fi
  return 0
}

# 日志是否可安全删除(P0 评审 §0 修复):
#   1) 文件名无 Job ID → 无法归因, 一律保护(不确定即不删)
#   2) 作业仍在 squeue → 保护
#   3) sacct -X 查询失败或状态非终态 → 保护(sacct 失败 = 无法确认终态 = 不删)
log_is_safe() {
  local f="$1" jid st
  jid=$(basename "$f" | grep -oE '[0-9]{8,}' | head -1)
  [ -z "$jid" ] && return 1                     # 无法确认归属 → 保护
  squeue -j "$jid" -h >/dev/null 2>&1 || return 1  # squeue 失败 → 保护
  squeue -j "$jid" -h 2>/dev/null | grep -q . && return 1  # 仍在队列 → 保护
  st=$(sacct -X -j "$jid" -n -o State 2>/dev/null | head -1 | awk '{print $1}')
  case "$st" in
    COMPLETED|FAILED|CANCELLED|TIMEOUT|NODE_FAIL|OUT_OF_*) return 0 ;;  # 终态 → 安全
    *) return 1 ;;                                                       # 未知/运行 → 保护
  esac
}

echo "===== cleanup v2 mode=$MODE active_jobs=[$ACTIVE_JOBS] ====="

# --- 1. 逐类日志: 每 Job ID 仅保留最近 2 份; 非终态一律保护 -----------------
echo "== 1. logs (keep latest 2 per class; non-terminal jobs protected) =="
for prefix in ut pg int txi bp pb smoke dl gpu omni ace omnichk probe vfy web ext test mm; do
  files=$(ls -1t "$ROOT/logs"/${prefix}_*.out "$ROOT/logs"/${prefix}_*.err 2>/dev/null)
  n=0
  for f in $files; do
    [ -e "$f" ] || continue
    n=$((n + 1))
    [ "$n" -le 2 ] && continue          # 每类保留最近 2 份
    log_is_safe "$f" || continue        # 修复: 非安全(运行中/查询失败/未知) → 跳过删除
    delete "$f"
  done
done

# --- 2. 缓存目录 --------------------------------------------------------------
# 计数器纪律: while 循环若处于 find|while 管道中会进子 shell, delete() 里的
# 计数自增全部丢失(2026-12-18 R6 实测: 26 项 WOULD-DEL 但 summary 报 0)。
# 用 process substitution 保持循环在主 shell → 计数与删除一一对应。
echo "== 2. caches (__pycache__ / .pytest_cache) =="
while IFS= read -r -d '' d; do
  # 10 分钟内被写入 = 可能有作业正在使用 → 跳过(缓存清理不影响当前作业)
  [ -n "$(find "$d" -maxdepth 0 -mmin -10 2>/dev/null)" ] && { echo "  SKIP $d (touched <10min)"; continue; }
  delete "$d"
done < <(find "$ROOT" -type d \( -name "__pycache__" -o -name ".pytest_cache" \) \
  -not -path "*/node_modules/*" -print0 2>/dev/null)

# --- 3. 测试数据库实例: 仅清理"本仓库创建的 job 隔离实例"且无进程占用 ----------
echo "== 3. job-scoped test DB instances (verify no live process) =="
for d in "$HOME/violinsense"/pgtest-*; do
  [ -e "$d" ] || continue
  jid=$(basename "$d" | grep -oE '[0-9]{8,}' | head -1)
  job_is_active "$jid" && { echo "  SKIP $d (job $jid active)"; continue; }
  # 有 postgres 进程仍在使用 → 跳过
  pgrep -f "$d" >/dev/null 2>&1 && { echo "  SKIP $d (process attached)"; continue; }
  delete "$d"
done
# 固定路径 pgdata 的自动删除规则已废除(V0.4 版风险; 该目录历史归属见
# 2026-12-14 汇报: 旧实例仅含合成测试行, 但规则本身危险, 不再复活)

# --- 4. 临时口令(仅对应作业已终态) --------------------------------------------
echo "== 4. temp password files =="
for f in /tmp/.vsinitpw-* /tmp/.vstxpw-*; do
  [ -e "$f" ] || continue
  jid=$(basename "$f" | grep -oE '[0-9]{8,}' | head -1)
  [ -n "$jid" ] && job_is_active "$jid" && continue
  pgrep -f "$(basename "$f")" >/dev/null 2>&1 && { echo "  SKIP $f (process attached)"; continue; }
  delete "$f"
done

# --- 5. 统计与报告 -------------------------------------------------------------
inodes=$(find "$ROOT" "$OLD_WS" 2>/dev/null | wc -l)
disk=$(du -sk "$ROOT" "$OLD_WS" 2>/dev/null | awk '{s+=$1} END {print s}')
echo "===== summary: apply-mode deleted=$deleted freed=${freed_kb}K; dry-mode would-delete=$would_del (${would_kb}K)"
echo "===== workspace: inodes≈$inodes disk≈${disk}K (violinsense total, mode=$MODE)"
echo "归档要求: 结构化实验证据在 benchmarks/results/(Git 跟踪); 日志不是资产。"
[ "$MODE" = "dry" ] && echo "(dry-run 未实际删除; 确认无误后加 --apply)"
exit 0
