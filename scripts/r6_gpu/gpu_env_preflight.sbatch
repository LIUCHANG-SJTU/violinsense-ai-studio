#!/bin/bash
#SBATCH -J gpu-env-preflight
#SBATCH -p 64c512g
#SBATCH -t 00:30:00
#SBATCH -c 4
#SBATCH --mem=32G
#SBATCH -o /dssg/home/acct-lyannan/cyrus.liu/violinsense/r6_gpu/logs/preflight_%j.out
#SBATCH -e /dssg/home/acct-lyannan/cyrus.liu/violinsense/r6_gpu/logs/preflight_%j.err

# R6 GPU 环境预检(PI 紧急修复指令 §3-9): 双 venv 各自在自己的解释器下跑
# 入口导入/配置加载/权重核查/pip check — CPU 分区先行, 双 PASS 才重提 GPU。
# EN: per-venv preflight in each interpreter; both must PASS before any
# GPU resubmission.
set -uo pipefail
mkdir -p /dssg/home/acct-lyannan/cyrus.liu/violinsense/r6_gpu/logs
R6=/dssg/home/acct-lyannan/cyrus.liu/violinsense/r6_gpu

echo "===== vsomni (Qwen2.5-Omni) ====="
PREFLIGHT_SECTION=omni /dssg/home/acct-lyannan/cyrus.liu/venvs/vsomni/bin/python "$R6/gpu_env_preflight.py"
OMNI_RC=$?
echo "OMNI_PREFLIGHT_RC=$OMNI_RC"

echo "===== vsace (ACE-Step) ====="
PREFLIGHT_SECTION=ace /dssg/home/acct-lyannan/cyrus.liu/venvs/vsace/bin/python "$R6/gpu_env_preflight.py"
ACE_RC=$?
echo "ACE_PREFLIGHT_RC=$ACE_RC"

if [ "$OMNI_RC" -eq 0 ] && [ "$ACE_RC" -eq 0 ]; then
  echo "PREFLIGHT_ALL_PASS"
  exit 0
fi
echo "PREFLIGHT_FAILED"
exit 1
