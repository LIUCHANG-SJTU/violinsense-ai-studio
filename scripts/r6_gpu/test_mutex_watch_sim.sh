#!/bin/bash
# R6.1 P0.2 模拟测试(零 GPU): 用 fake squeue/sacct/scancel/sbatch 注入,
# 驱动 mutex_watch.sh 状态机覆盖 —
#   S1 先后启动(互斥取消)   S2 同时启动(取消 a800 侧)
#   S3 轮询间隙快速失败(备用恢复)  S4 监控重启(状态从 sacct 推导)
#   S5 B 侧先成功(A 被互斥取消后按 B 终态判定成功)
set -uo pipefail
R6=/dssg/home/acct-lyannan/cyrus.liu/violinsense/r6_gpu
T=$(mktemp -d /tmp/mutex_sim_XXXX)
mkdir -p "$T/bin"
PASS=0; FAILN=0
ok()  { echo "[SIM-PASS] $1"; PASS=$((PASS+1)); }
bad() { echo "[SIM-FAIL] $1"; FAILN=$((FAILN+1)); }

# ---- fake 集群命令 ----
cat > "$T/bin/squeue" <<'EOS'
#!/bin/bash
# 语义: squeue -h -j <id> -o "%T" → 状态文件(id=STATE); 无行=不在队列
ST="$MUTEX_SIM_STATES"
id=""
prev=""
for a in "$@"; do case "$prev" in -j) id=$a;; esac; prev=$a; done
[ -z "$id" ] && exit 0
grep -E "^${id}=" "$ST" 2>/dev/null | head -1 | cut -d= -f2
EOS
cat > "$T/bin/sacct" <<'EOS'
#!/bin/bash
ST="$MUTEX_SIM_STATES"
id=""; prev=""
for a in "$@"; do case "$prev" in -j) id=$a;; esac; prev=$a; done
[ -z "$id" ] && exit 0
st=$(grep -E "^${id}=" "$ST" 2>/dev/null | head -1 | cut -d= -f2)
[ -z "$st" ] && exit 0
echo "$st 0:1"
EOS
cat > "$T/bin/scancel" <<'EOS'
#!/bin/bash
for a in "$@"; do
  case "$a" in ''|*[!0-9]*) continue ;; esac
  grep -vE "^${a}=" "$MUTEX_SIM_STATES" > "$MUTEX_SIM_STATES.tmp" 2>/dev/null \
    && mv "$MUTEX_SIM_STATES.tmp" "$MUTEX_SIM_STATES"
  echo "${a}=CANCELLED" >> "$MUTEX_SIM_STATES"
  echo "cancel $a" >> "$MUTEX_SIM_ACTIONS"
done
exit 0
EOS
cat > "$T/bin/sbatch" <<'EOS'
#!/bin/bash
n=$(( $(cat "$MUTEX_SIM_NEXTID") + 1 )); echo "$n" > "$MUTEX_SIM_NEXTID"
echo "${n}=PENDING" >> "$MUTEX_SIM_STATES"
echo "sbatch $n ($*)" >> "$MUTEX_SIM_ACTIONS"
echo "Submitted batch job $n"
EOS
chmod +x "$T/bin/"*

# ---- 状态与断言工具 ----
set_state() {  # 覆盖式写入(同 id 只保留最新状态 — mock 与真实 squeue 语义一致)
  local st="$MUTEX_SIM_STATES"
  grep -vE "^$1=" "$st" > "$st.tmp" 2>/dev/null && mv "$st.tmp" "$st"
  echo "$1=$2" >> "$st"
}
echo "[SIM] T=$T"
reset_states() {
  : > "$T/states"; : > "$T/actions"; echo "" > "$T/mstate.txt"
  echo 20000 > "$T/nextid"
  export MUTEX_SIM_STATES="$T/states" MUTEX_SIM_ACTIONS="$T/actions" MUTEX_SIM_NEXTID="$T/nextid"
}
write_report() {  # write_report <jobid> <ready_true|ready_false|skipped>
  mkdir -p "$T/runs/omni_smoke_$1"
  case "$2" in
    ready_true)   st='"status": "MODEL_READY", "model_ready": true' ;;
    ready_false)  st='"status": "INFERENCE_FAILED", "model_ready": false' ;;
    skipped)      st='"status": "SKIPPED_MUTEX", "model_ready": false' ;;
  esac
  echo "{\"job_id\": \"$1\", \"model_id\": \"qwen2_5_omni_7b_awq\", $st}" > "$T/runs/omni_smoke_$1/smoke_report.json"
}

start_watcher() {  # start_watcher <log> [reuse_state]
  # MUTEX_STATE_FILE 始终显式指向本测试临时目录 — 绝不触碰真实默认路径
  # (真实 mutex_state.txt 属于生产 watcher, 混入会使模拟 source 到线上 ID)
  [ "${2:-}" != "reuse" ] && echo "" > "$T/mstate.txt"
  mkdir -p "$T/runs"
  env MUTEX_STATE_FILE="$T/mstate.txt" MUTEX_PID_FILE="$T/watcher.pid" \
  MUTEX_RUNS_GLOB="$T/runs/*/smoke_report.json" \
  MUTEX_LOG="$1" MUTEX_POLL=1 PATH="$T/bin:$PATH" \
  JOBS_OMNI_A=10001 JOBS_OMNI_B=10002 JOBS_ACE_A=10003 JOBS_ACE_B=10004 \
  setsid "$R6/mutex_watch.sh" </dev/null >/dev/null 2>&1 &
}
stop_watcher() {  # 杀 watcher 自报的 PID($! 指向已退出的 setsid 包装, 不可用)
  kill "$(cat "$T/watcher.pid" 2>/dev/null)" 2>/dev/null; sleep 0.4; true; }
wait_log() {  # wait_log <log> <pattern> <timeout_s>
  local n=0
  while [ $n -lt $(( $3 * 5 )) ]; do
    grep -q "$2" "$1" 2>/dev/null && return 0
    sleep 0.2; n=$((n+1))
  done
  return 1
}

# ===== S1 先后启动: A RUNNING → B 取消 → A 成功 =====
reset_states; L="$T/s1.log"
set_state 10001 PENDING; set_state 10002 PENDING; set_state 10003 PENDING; set_state 10004 PENDING
start_watcher "$L"
set_state 10001 RUNNING
wait_log "$L" "MUTEX: A(10001) RUNNING -> cancelled twin B(10002)" 10 && ok "S1 mutex cancel twin" || bad "S1 mutex cancel twin"
grep -q "^10002=CANCELLED" "$T/states" && ok "S1 twin marked CANCELLED" || bad "S1 twin marked CANCELLED"
set_state 10001 COMPLETED
# 无报告时不得判成功(R6.2 P0.1: COMPLETED 只是必要条件)
sleep 1.5
grep -q "RESOLVED_SUCCESS" "$L" && bad "S1 no-report must NOT resolve" || ok "S1 no-report must NOT resolve"
write_report 10001 ready_true
wait_log "$L" "omni RESOLVED_SUCCESS via A(10001)" 10 && ok "S1 success via A with ready report" || bad "S1 success via A with ready report"
stop_watcher

# ===== S2 同时启动: 双 RUNNING → 取消 B 侧 =====
reset_states; L="$T/s2.log"
set_state 10001 PENDING; set_state 10002 PENDING; set_state 10003 PENDING; set_state 10004 PENDING
start_watcher "$L"
set_state 10001 RUNNING; set_state 10002 RUNNING
wait_log "$L" "SIMULTANEOUS: both RUNNING" 10 && ok "S2 simultaneous cancel B" || bad "S2 simultaneous cancel B"
set_state 10001 COMPLETED
wait_log "$L" "omni RESOLVED_SUCCESS" 10 && ok "S2 resolve" || bad "S2 resolve"
stop_watcher

# ===== S3 轮询间隙快速失败: A 消失且 sacct FAILED → 备用恢复 =====
reset_states; L="$T/s3.log"
set_state 10001 PENDING; set_state 10002 PENDING; set_state 10003 PENDING; set_state 10004 PENDING
start_watcher "$L" reuse
set_state 10001 RUNNING
wait_log "$L" "MUTEX: A(10001)" 10
# A 快速失败: 从队列消失 + sacct FAILED(无 CANCELLED 行 → 监控视为真实失败)
set_state 10001 FAILED
wait_log "$L" "A(10001) dead(FAILED)" 10 && ok "S3 rapid failure detected" || bad "S3 rapid failure detected"
wait_log "$L" "restored twin as 20001" 10 && ok "S3 twin restored (resubmit)" || bad "S3 twin restored (resubmit)"
grep -q "^sbatch 20001" "$T/actions" && ok "S3 resubmit action recorded" || bad "S3 resubmit action recorded"
stop_watcher

# ===== S4 监控重启: 状态文件沿用恢复 ID, 不重复恢复 =====
L="$T/s4.log"; start_watcher "$L" reuse
wait_log "$L" "mutex_watch v2 started" 10 && ok "S4 monitor restart" || bad "S4 monitor restart"
# 新 B(20001) PENDING, A 已终态 FAILED — 重启后不得重复恢复(只缺 B 存续, 不再新 sbatch)
sleep 2
echo "[SIM-DBG] S4 mstate: $(tr '\n' '|' < "$T/mstate.txt" 2>/dev/null)"
echo "[SIM-DBG] S4 s4log: $(tr '\n' '|' < "$T/s4.log" 2>/dev/null | head -c 300)"
# 修正: grep -c 无匹配时输出 0 且退出码 1 — "|| echo 0" 会追加第二个 0
c=$(grep -c "restored twin" "$T/s4.log" 2>/dev/null); c=${c:-0}
[ "$c" = "0" ] && ok "S4 no duplicate restore after restart" || bad "S4 no duplicate restore after restart"
stop_watcher

# ===== S6 SKIPPED_MUTEX 假成功防护(COMPLETED 但报告=skipped → 恢复备用) =====
reset_states; L="$T/s6.log"
set_state 10001 PENDING; set_state 10002 PENDING; set_state 10003 PENDING; set_state 10004 PENDING
start_watcher "$L"
set_state 10001 RUNNING
wait_log "$L" "MUTEX: A(10001) RUNNING" 10
set_state 10001 COMPLETED
write_report 10001 skipped
wait_log "$L" "A(10001) dead(COMPLETED)" 15 && ok "S6 skipped report = dead, not success" || bad "S6 skipped report = dead, not success"
wait_log "$L" "restored twin as" 10 && ok "S6 twin restored after skip" || bad "S6 twin restored after skip"
stop_watcher

# ===== S5 B 侧成功路径 =====
reset_states; L="$T/s5.log"
set_state 10001 PENDING; set_state 10002 PENDING; set_state 10003 PENDING; set_state 10004 PENDING
start_watcher "$L"
set_state 10002 RUNNING
wait_log "$L" "MUTEX: B(10002) RUNNING -> cancelled twin A(10001)" 10 && ok "S5 mutex via B running" || bad "S5 mutex via B running"
set_state 10002 COMPLETED
write_report 10002 ready_true
wait_log "$L" "omni RESOLVED_SUCCESS via B(10002)" 10 && ok "S5 success via B" || bad "S5 success via B"
stop_watcher

echo "==============================="
echo "SIM RESULTS: PASS=$PASS FAIL=$FAILN"
[ "$FAILN" = "0" ] && echo "SIM_VERDICT: ALL_PASS" || echo "SIM_VERDICT: FAILED"
[ "${DEBUG_KEEP:-0}" = "1" ] && echo "KEPT: $T" || rm -rf "$T"
exit $([ "$FAILN" = "0" ] && echo 0 || echo 1)
