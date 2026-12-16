#!/bin/bash
#SBATCH -J vs-tkbp
#SBATCH -p 64c512g
#SBATCH -t 00:30:00
#SBATCH -c 8
#SBATCH --mem=16G
#SBATCH -o logs/tkbp_%j.out
#SBATCH -e logs/tkbp_%j.err

# V1.0 工作流 P: Transkun(真实推理, vsomr 引擎 venv) vs Basic Pitch 受控对比。
# 退出码纪律: python rc 原样透传, echo 绝不掩盖失败。
# Transkun-vs-BasicPitch controlled comparison on synthetic arpeggio audio.
# Exit-code discipline: propagate the python rc verbatim.
# Usage: sbatch scripts/transkun_vs_basicpitch.sbatch
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs
# 压制 onnxruntime 在 cgroup 限核节点上的 pthread affinity 噪声(非致命)
export OMP_NUM_THREADS=8

/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python benchmarks/transkun_vs_basicpitch.py
rc=$?
echo "TKBP_EXIT=$rc"
exit "$rc"
