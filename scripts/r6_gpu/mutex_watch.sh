#!/bin/bash
# R6.1 P0.2 跨分区互斥监控 v2(PI 指令重写):
#   - Omni/ACE 各自独立生命周期, 单模型事件不终止整体监控
#   - squeue(PENDING/RUNNING) + sacct(终态含轮询间隙快速失败) 双状态源
#   - 主作业 RUNNING → 取消另一分区双胞胎(互斥执行)
#   - 主作业终态 FAILED/TIMEOUT/OUT_OF_MEMORY/CANCELLED/非零 COMPLETED
#     → 自动重提双胞胎(恢复备用执行能力; 单笔重提, 不动其余队列 —
#       与 P0.1"不得损失排队机会"的边界: 只恢复已失败模型的备用席位)
#   - 同时 RUNNING → 取消 a800 侧(确定性偏好, 记录)
#   - 幂等可重启: 每轮从 squeue/sacct 推导全部状态, 无本地状态文件
#   - 退出条件: 两模型都拿到成功终态(COMPLETED 且 ExitCode 0:0)
# EN: per-model lifecycle mutex monitor; sacct-backed terminal detection;
# auto-restore twin after primary failure; idempotent/restart-safe.
# 可测性: JobID/POLL/日志/路径可环境覆盖(默认=当前线上队列), 模拟测试注入
# fake squeue/sacct + 假 ID 即可离线驱动整个状态机。
JOBS_OMNI_A=${JOBS_OMNI_A:-51499197} JOBS_OMNI_B=${JOBS_OMNI_B:-51499199}
JOBS_ACE_A=${JOBS_ACE_A:-51499198} JOBS_ACE_B=${JOBS_ACE_B:-51499200}
LOG=${MUTEX_LOG:-/dssg/home/acct-lyannan/cyrus.liu/violinsense/r6_gpu/mutex_log.txt}
# 重启幂等(模拟测试 S4 实证缺口): 重提产生的双胞胎新 ID 持久化到状态文件,
# 监控重启时优先加载 — 否则重启后按默认 ID 误判 CANCELLED → 重复 sbatch。
STATE_FILE=${MUTEX_STATE_FILE:-/dssg/home/acct-lyannan/cyrus.liu/violinsense/r6_gpu/mutex_state.txt}
PID_FILE=${MUTEX_PID_FILE:-/dssg/home/acct-lyannan/cyrus.liu/violinsense/r6_gpu/mutex_watch.pid}
echo $$ > "$PID_FILE"
if [ -f "$STATE_FILE" ]; then
  # shellcheck disable=SC1090
  source "$STATE_FILE"
fi
POLL=${MUTEX_POLL:-30}

save_state() {
  echo "JOBS_OMNI_A=$JOBS_OMNI_A" > "$STATE_FILE"
  echo "JOBS_OMNI_B=$JOBS_OMNI_B" >> "$STATE_FILE"
  echo "JOBS_ACE_A=$JOBS_ACE_A" >> "$STATE_FILE"
  echo "JOBS_ACE_B=$JOBS_ACE_B" >> "$STATE_FILE"
}
REPO=${MUTEX_REPO:-/dssg/home/acct-lyannan/cyrus.liu/violinsense/violinsense-v04-clean}
R6DIR=${MUTEX_R6DIR:-/dssg/home/acct-lyannan/cyrus.liu/violinsense/r6_gpu}
MAX_RESUBMIT=${MUTEX_MAX_RESUBMIT:-2}   # R6.2 P0.1: 自动重提次数上限, 防无限耗 GPU
SMOKE_PY=${SMOKE_PY:-/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python}
log() { echo "$(date +%m%d-%H:%M:%S) $*" >> "$LOG"; }

# job_state <id>: echo "<state> <exitcode>" (squeue 优先, sacct 兜底终态)
job_state() {
  local st
  st=$(squeue -h -j "$1" -o "%T" 2>/dev/null)
  if [ -n "$st" ]; then echo "$st 0:0"; return; fi
  sacct -n -j "$1" -X -o "State%16,ExitCode" 2>/dev/null | head -1 | awk '{print $1, $2}'
}

# report_ready <model> <jobid>: 该 job 的 smoke_report 存在且 model_ready=true → 0
# 无报告/未就绪/SKIPPED_MUTEX → 1。搜索两处 runs 目录(a100 版与 a800 变体)。
report_ready() {
  "$SMOKE_PY" - "$1" "$2" <<'PYR'
import json, sys, glob, os
model, jid = sys.argv[1], sys.argv[2]
if os.environ.get("MUTEX_RUNS_GLOB"):
    pats = os.environ["MUTEX_RUNS_GLOB"].split(",")
else:
    pats = [
        f"/dssg/home/acct-lyannan/cyrus.liu/violinsense/violinsense-v04-clean/runs/{model}_smoke_*/smoke_report.json",
        f"/dssg/home/acct-lyannan/cyrus.liu/violinsense/r6_gpu/runs/{model}_smoke_*/smoke_report.json",
    ]
for pat in pats:
    for f in glob.glob(pat):
        try:
            r = json.load(open(f))
        except Exception:
            continue
        if str(r.get("job_id")) == str(jid):
            ready = (r.get("model_ready") is True and r.get("status") == "MODEL_READY")
            print("1" if ready else "0")
            # R6.2 P0.1 关键: 未就绪必须以非零退出 — 调用方以退出码为准
            sys.exit(0 if ready else 1)
print("0")
sys.exit(1)
PYR
}

model_tick() {  # model_tick <name> <jobA> <jobB> <scriptB>
  local name=$1 ja=$2 jb=$3 script_b=$4
  local sa eb
  sa=$(job_state "$ja"); eb=$(job_state "$jb")
  local sa_s=${sa%% *}; local sa_rc=${sa##* }
  local eb_s=${eb%% *}; local eb_rc=${eb##* }
  local sa_ok=false eb_ok=false
  # R6.2 P0.1: COMPLETED+0:0 只是必要条件 — 还必须找到该 job 的 smoke
  # report 且 model_ready=true(SKIPPED_MUTEX/无报告一律不算成功)
  if [ "$sa_s" = "COMPLETED" ] && [ "$sa_rc" = "0:0" ] && report_ready "$name" "$ja" >/dev/null; then sa_ok=true; fi
  if [ "$eb_s" = "COMPLETED" ] && [ "$eb_rc" = "0:0" ] && report_ready "$name" "$jb" >/dev/null; then eb_ok=true; fi

  # 双 RUNNING: 取消 B 侧(a800), 记录
  if [ "$sa_s" = "RUNNING" ] && [ "$eb_s" = "RUNNING" ]; then
    scancel "$jb" && log "$name SIMULTANEOUS: both RUNNING, cancelled B($jb), A($ja) continues"
    return 1
  fi
  # A RUNNING → 取消 B(PENDING)
  if [ "$sa_s" = "RUNNING" ] && [ "$eb_s" = "PENDING" ]; then
    scancel "$jb" && log "$name MUTEX: A($ja) RUNNING -> cancelled twin B($jb)"
    return 1
  fi
  # B RUNNING(先拿卡)→ 取消 A
  if [ "$eb_s" = "RUNNING" ] && [ "$sa_s" = "PENDING" ]; then
    scancel "$ja" && log "$name MUTEX: B($jb) RUNNING -> cancelled twin A($ja)"
    return 1
  fi

  # 终态成功判定
  if $sa_ok; then log "$name RESOLVED_SUCCESS via A($ja)"; return 0; fi
  if $eb_ok; then log "$name RESOLVED_SUCCESS via B($jb)"; return 0; fi

  # 恢复判定(重提上限内): 一侧已终态且未就绪(失败/被取消/COMPLETED 但
  # 报告未就绪), 另一侧又无法运行(取消/消失/也失败未就绪) → 重提备用。
  # 只看"模型是否还有活路", 不区分哪一侧 — 语义比 v2 的单侧分类更完备。
  local a_dead=false b_dead=false
  case "$sa_s" in
    FAILED|TIMEOUT|OUT_OF_MEMORY|CANCELLED|COMPLETED) [ "$sa_ok" = false ] && a_dead=true ;;
  esac
  case "$eb_s" in
    FAILED|TIMEOUT|OUT_OF_MEMORY|CANCELLED|COMPLETED) [ "$eb_ok" = false ] && b_dead=true ;;
  esac
  local a_pending=false b_pending=false
  [ "$sa_s" = "PENDING" ] && a_pending=true
  [ "$eb_s" = "PENDING" ] && b_pending=true

  if $a_dead && ! $b_pending && ! $eb_ok; then
    local cnt
    cnt=$(resubmit_count "$name" A)
    if [ "$cnt" -ge "$MAX_RESUBMIT" ]; then
      log "$name A($ja) dead($sa_s) and B not pending — resubmit cap $cnt/$MAX_RESUBMIT reached, giving up"
      return 1
    fi
    local new
    new=$(sbatch "$script_b" 2>/dev/null | grep -oE "[0-9]+")
    eval "JOBS_${name^^}_B=$new"
    bump_resubmit "$name" A
    save_state
    log "$name A($ja) dead($sa_s) -> restored twin as $new (attempt $((cnt+1))/$MAX_RESUBMIT)"
    return 1
  fi
  if $b_dead && ! $a_pending && ! $sa_ok; then
    local cnt
    cnt=$(resubmit_count "$name" B)
    if [ "$cnt" -ge "$MAX_RESUBMIT" ]; then
      log "$name B($jb) dead($eb_s) and A not pending — resubmit cap $cnt/$MAX_RESUBMIT reached, giving up"
      return 1
    fi
    local new
    new=$(sbatch "$REPO/scripts/gpu_smoke_${name}.sbatch" 2>/dev/null | grep -oE "[0-9]+")
    eval "JOBS_${name^^}_A=$new"
    bump_resubmit "$name" B
    save_state
    log "$name B($jb) dead($eb_s) -> restored twin as $new (attempt $((cnt+1))/$MAX_RESUBMIT)"
    return 1
  fi
  return 1
}

resubmit_count() {  # resubmit_count <model> <side>
  grep -E "^${1^^}_RESUBMIT_${2}=" "$STATE_FILE" 2>/dev/null | cut -d= -f2
}

bump_resubmit() {  # bump_resubmit <model> <side>
  local c=$(resubmit_count "$1" "$2"); c=${c:-0}
  sed -i "/^${1^^}_RESUBMIT_${2}=/d" "$STATE_FILE"
  echo "${1^^}_RESUBMIT_${2}=$((c+1))" >> "$STATE_FILE"
}

save_state
OMNI_DONE=0; ACE_DONE=0
log "mutex_watch v2 started (omni: $JOBS_OMNI_A/$JOBS_OMNI_B, ace: $JOBS_ACE_A/$JOBS_ACE_B)"
while [ "$OMNI_DONE" -eq 0 ] || [ "$ACE_DONE" -eq 0 ]; do
  [ "$OMNI_DONE" -eq 0 ] && model_tick omni "$JOBS_OMNI_A" "$JOBS_OMNI_B" "${MUTEX_B_SCRIPT_OMNI:-$REPO/scripts/gpu_smoke_omni.sbatch}" && OMNI_DONE=1
  [ "$ACE_DONE" -eq 0 ] && model_tick ace "$JOBS_ACE_A" "$JOBS_ACE_B" "${MUTEX_B_SCRIPT_ACE:-$REPO/scripts/gpu_smoke_ace.sbatch}" && ACE_DONE=1
  sleep "$POLL"
done
log "mutex_watch v2: both models resolved, exiting"
