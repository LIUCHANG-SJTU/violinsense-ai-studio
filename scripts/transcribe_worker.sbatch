#!/bin/bash
#SBATCH -J vs-txw
#SBATCH -p 64c512g
#SBATCH -t 08:00:00
#SBATCH -c 4
#SBATCH --mem=16G
#SBATCH -o logs/txw_%j.out
#SBATCH -e logs/txw_%j.err

# P1-A: Basic Pitch 转录常驻 Worker(与后端通过 PostgreSQL 队列解耦)
# 数据库 DSN 由提交方 export DATABASE_URL 提供; 默认拒绝无 DSN 启动(get_job_queue 语义)。
# Usage: DATABASE_URL=... sbatch scripts/transcribe_worker.sbatch

set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs data/midi

export PYTHONPATH="$SLURM_SUBMIT_DIR"
export OMP_NUM_THREADS=4

/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python backend/workers/transcribe_worker.py
rc=$?
echo "TXW_EXIT=$rc"
exit "$rc"
