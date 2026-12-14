#!/bin/bash
# ViolinSense 工作区文件卫生(P0 文件管理纪律)
# 策略: 日志是过程性产物 — 每类只保留最近 N 份与"里程碑证据", 其余删除;
# 缓存目录(__pycache__/.pytest_cache)全删; 测试数据库实例(pgtest-*)全删
# (含 trap 清理遗漏的); 旧工作区只清 logs, 不动代码。
# 用法: bash scripts/cleanup_workspace.sh [--dry-run]
# DRY_RUN=1 时只打印将删除的内容, 不实际删除。
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OLD_WS="$HOME/violinsense/violinsense-ai-studio-main"
DRY="${1:-}"
DRY_RUN=0
[ "$DRY" = "--dry-run" ] && DRY_RUN=1

kept=0; deleted=0; bytes=0

delete() {  # delete <path>
  local p="$1"
  [ -e "$p" ] || return 0
  local sz
  sz=$(du -sk "$p" 2>/dev/null | awk '{print $1}')
  bytes=$((bytes + sz))
  deleted=$((deleted + 1))
  echo "  DEL  $p (${sz}K)"
  [ "$DRY_RUN" -eq 0 ] && rm -rf "$p"
}

keep_latest() {  # keep_latest <dir> <glob> <keep_n>
  local dir="$1" glob="$2" n="$3"
  [ -d "$dir" ] || return 0
  local files
  files=$(ls -1t "$dir"/$glob 2>/dev/null | head -n "$n")
  for f in "$dir"/$glob; do
    [ -e "$f" ] || continue
    case "$files" in
      *"$(basename "$f")"*) kept=$((kept + 1));;   # 保留最近的 N 份
      *) delete "$f";;
    esac
  done
}

echo "== 1. 逐类日志: 每类保留最近 2 份(里程碑证据), 其余删除 =="
for prefix in ut pg int txi bp pb smoke dl gpu omni ace omnichk probe vfy web ext test; do
  keep_latest "$ROOT/logs" "${prefix}_*.out" 2
  keep_latest "$ROOT/logs" "${prefix}_*.err" 2
done
keep_latest "$OLD_WS/logs" "*.out" 2
keep_latest "$OLD_WS/logs" "*.err" 2
keep_latest "$OLD_WS/logs" "*.log" 2

echo "== 2. 缓存目录全删 =="
find "$ROOT" "$OLD_WS" -type d \( -name "__pycache__" -o -name ".pytest_cache" \) \
  -not -path "*/node_modules/*" -print0 2>/dev/null | while IFS= read -r -d '' d; do
  delete "$d"
done

echo "== 3. 遗留测试数据库实例(pgtest-*, 含 trap 遗漏) =="
for d in "$HOME/violinsense"/pgtest-*; do
  [ -e "$d" ] || continue
  # 超过 1 天未触碰才删(在跑的作业实例可能仍被引用)
  if [ -n "$(find "$d" -maxdepth 0 -mtime +0 2>/dev/null)" ]; then
    delete "$d"
  fi
done
delete "$HOME/violinsense/pgdata"   # 旧固定目录(已被 job 隔离方案取代)

echo "== 4. 临时口令/杂项 =="
for f in /tmp/.vsinitpw-* /tmp/.vstxpw-*; do
  [ -e "$f" ] && delete "$f"
done

echo "== 汇总: 保留 $kept 份(每类最近 2 份), 删除 $deleted 项, 约 ${bytes}K =="
echo "提示: 里程碑证据(.out 的最终 PASS/FAIL 段)如需长期保存, 请归档进 docs/evidence/"
