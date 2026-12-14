#!/bin/bash
#SBATCH -J vs-bp
#SBATCH -p 64c512g
#SBATCH -t 00:20:00
#SBATCH -c 4
#SBATCH --mem=16G
#SBATCH -o logs/bp_%j.out
#SBATCH -e logs/bp_%j.err

# P1-6.1 Basic Pitch 适配器测试(P0-1.2 退出码纪律版)
# 退出码纪律: 显式捕获 python rc 并以同一 rc 退出 — echo 绝不掩盖失败。
# Exit-code discipline: capture and propagate the python rc verbatim.
# Usage: sbatch scripts/basic_pitch_adapter.sbatch
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs
# 压制 onnxruntime 在 cgroup 限核节点上的 pthread affinity 噪声(非致命)
# Quiet onnxruntime affinity warnings on cgroup-restricted compute nodes.
export OMP_NUM_THREADS=4

/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python scripts/basic_pitch_adapter_test.py
rc=$?
echo "BP_EXIT=$rc"
exit "$rc"
