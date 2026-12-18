#!/bin/bash
#SBATCH -J weight-baseline
#SBATCH -p 64c512g
#SBATCH -t 00:40:00
#SBATCH -c 4
#SBATCH --mem=8G
#SBATCH -o /dssg/home/acct-lyannan/cyrus.liu/violinsense/r6_gpu/logs/weight_baseline_%j.out
#SBATCH -e /dssg/home/acct-lyannan/cyrus.liu/violinsense/r6_gpu/logs/weight_baseline_%j.err

# R6.2 P1.1: 双模型权重内容级 SHA256 本地基线 + safetensors 头解析
# (计算节点执行; tensor 数据体不进内存; 不重下载)
set -uo pipefail
mkdir -p /dssg/home/acct-lyannan/cyrus.liu/violinsense/r6_gpu/{logs,baseline}
export WEIGHT_BASELINE_OUT=/dssg/home/acct-lyannan/cyrus.liu/violinsense/r6_gpu/baseline
PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
"$PY" /dssg/home/acct-lyannan/cyrus.liu/violinsense/r6_gpu/weight_baseline.py
rc=$?
echo "WEIGHT_BASELINE_DONE rc=$rc"
exit $rc
