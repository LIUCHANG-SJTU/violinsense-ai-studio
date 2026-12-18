#!/bin/bash
#SBATCH -J awq-math
#SBATCH -p 64c512g
#SBATCH -t 00:10:00
#SBATCH -c 2
#SBATCH --mem=16G
#SBATCH -o /dssg/home/acct-lyannan/cyrus.liu/violinsense/r6_gpu/logs/awq_math_%j.out
set -uo pipefail
PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsomni/bin/python
"$PY" /dssg/home/acct-lyannan/cyrus.liu/violinsense/r6_gpu/verify_awq_math.py
rc=$?
echo "AWQ_MATH_DONE rc=$rc"
exit $rc
