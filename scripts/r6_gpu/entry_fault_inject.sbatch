#!/bin/bash
#SBATCH -J entry-fi
#SBATCH -p 64c512g
#SBATCH -t 00:30:00
#SBATCH -c 2
#SBATCH --mem=4G
#SBATCH -o /dssg/home/acct-lyannan/cyrus.liu/violinsense/r6_gpu/logs/entry_fi_%j.out
set -uo pipefail
R6=/dssg/home/acct-lyannan/cyrus.liu/violinsense/r6_gpu
REPO=/dssg/home/acct-lyannan/cyrus.liu/violinsense/violinsense-v04-clean
OUT="$R6/logs"
cd "$REPO"
PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
PASS=0; FAIL=0
chk() { [ "$2" = "$3" ] && { echo "[FI-PASS] $1"; PASS=$((PASS+1)); } || { echo "[FI-FAIL] $1 (got $2 want $3)"; FAIL=$((FAIL+1)); }; }

# FI-1: ACE 模型目录不存在 → 早退非零(入口校验路径)
rm -rf /dssg/home/acct-lyannan/cyrus.liu/violinsense/r6_gpu/logs/fi_ace_out*
ACE_STEP_MODEL_PATH=/nonexistent_model_dir_xyz SMOKE_OUT_DIR=/dssg/home/acct-lyannan/cyrus.liu/violinsense/r6_gpu/logs/fi_ace_out \
  /dssg/home/acct-lyannan/cyrus.liu/venvs/vsace/bin/python scripts/smoke_ace_step.py >/dev/null 2>&1
chk "FI-1 ace invalid model root exits nonzero" "$?" "1"
[ -f /dssg/home/acct-lyannan/cyrus.liu/violinsense/r6_gpu/logs/fi_ace_out/ace_smoke_report.json ] && { echo "[FI-PASS] FI-1b structured report written"; PASS=$((PASS+1)); } || { echo "[FI-FAIL] FI-1b no report"; FAIL=$((FAIL+1)); }
python3 -c "
import json; r=json.load(open('/dssg/home/acct-lyannan/cyrus.liu/violinsense/r6_gpu/logs/fi_ace_out/ace_smoke_report.json'))
assert r.get('status')=='MODEL_LOAD_FAILED', r.get('status')
assert r.get('model_ready') is False, r.get('model_ready')
print('[FI-PASS] FI-1c report status honest')" 2>/dev/null && { PASS=$((PASS+1)); } || { FAIL=$((FAIL+1)); echo "[FI-FAIL] FI-1c status"; }

# FI-2: Omni 权重目录不存在 → 早退非零
OMNI_BAD=/nonexistent_omni_xyz SMOKE_OUT_DIR=/dssg/home/acct-lyannan/cyrus.liu/violinsense/r6_gpu/logs/fi_omni_out \
QWEN_OMNI_MODEL_PATH=/nonexistent_omni_xyz \
  /dssg/home/acct-lyannan/cyrus.liu/venvs/vsomni/bin/python scripts/smoke_qwen_omni.py >/dev/null 2>&1
chk "FI-2 omni invalid model root exits nonzero" "$?" "1"

# FI-3: 生产函数直接驱动 + mock subprocess 控制 squeue 返回(PI P0.1-4:
# 禁止复制生产表达式单独测试 — 这里 exec 的是生产脚本中的真实函数体,
# 依赖以 mock subprocess.run 注入, 返回值可控)
$PY - <<'PYEOF'
import os, sys, types

SCRIPT = "/dssg/home/acct-lyannan/cyrus.liu/violinsense/violinsense-v04-clean/scripts/smoke_ace_step.py"
src = open(SCRIPT).read()
# 切片只取函数体(顶层 if 守卫引用 Path/sys.exit 且会真查 squeue — 排除)
start = src.index("def _twin_running_elsewhere")
end = src.index("\n\nif _twin_running_elsewhere", start)
ns = {"os": os, "sys": sys}
exec(src[start:end], ns)
f = ns["_twin_running_elsewhere"]

# mock 注入: 函数体内 import subprocess 走 sys.modules 解析 → 假模块接管,
# 生产行为不变(mock 的只是外部依赖 squeue 的返回)
class FakeCompleted:
    def __init__(self, stdout): self.stdout = stdout

def with_squeue(rows, jid, fn):
    fake = types.ModuleType("subprocess")
    fake.run = lambda *a, **k: FakeCompleted(rows)
    saved = sys.modules.get("subprocess")
    sys.modules["subprocess"] = fake
    os.environ["SLURM_JOB_ID"] = jid
    try:
        return fn()
    finally:
        if saved is not None:
            sys.modules["subprocess"] = saved

r1 = with_squeue("100,RUNNING\n199,RUNNING\n", "200", f)
assert r1 == "SKIPPED_MUTEX", f"scenario1: {r1}"
r2 = with_squeue("20001,RUNNING\n30001,RUNNING\n", "200", f)
assert r2 is None, f"scenario2: {r2}"
r3 = with_squeue("100,RUNNING\n300,RUNNING\n", "200", f)
assert r3 == "SKIPPED_MUTEX", f"scenario3(PI counterexample): {r3}"
r4 = with_squeue("", "200", f)
assert r4 is None, f"scenario4: {r4}"
r5 = with_squeue("local,RUNNING\n", "200", f)
assert r5 is None, f"scenario5(non-numeric local): {r5}"
print("FI-3 production function + mocked squeue: 5 scenarios OK")
PYEOF
[ $? -eq 0 ] && { PASS=$((PASS+1)); } || { FAIL=$((FAIL+1)); echo "[FI-FAIL] FI-3"; }

echo "ENTRY_FI_RESULTS PASS=$PASS FAIL=$FAIL"
[ $FAIL -eq 0 ] && echo "ENTRY_FI_VERDICT: ALL_PASS" || echo "ENTRY_FI_VERDICT: FAILED"
exit $([ $FAIL -eq 0 ] && echo 0 || echo 1)
