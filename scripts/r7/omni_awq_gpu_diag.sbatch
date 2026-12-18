#!/bin/bash
#SBATCH -J omni-awq-diag
#SBATCH -p a100
#SBATCH -t 00:20:00
#SBATCH --gres=gpu:1
#SBATCH --mem=64G
#SBATCH -o logs/omni_awq_diag_%j.out
#SBATCH -e logs/omni_awq_diag_%j.err

# R7.0 A3: Omni AWQ GPU 兼容定点诊断 — 版本矩阵/量化配置/逐张量审计/
# CUDA 试载完整 traceback。只用已有权重与环境。vsomni = AWQ 原生路径环境。
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs
export PYTHONPATH="$SLURM_SUBMIT_DIR"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
/dssg/home/acct-lyannan/cyrus.liu/venvs/vsomni/bin/python -u scripts/r7/omni_awq_gpu_diag.py
echo "OMNI_AWQ_DIAG_DONE rc=$?"
