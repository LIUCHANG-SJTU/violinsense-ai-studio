#!/bin/bash
#SBATCH -J vs-acad-ut
#SBATCH -p 64c512g
#SBATCH -t 00:10:00
#SBATCH -c 4
#SBATCH --mem=8G
#SBATCH -o logs/academy_unittest_%j.out
#SBATCH -e logs/academy_unittest_%j.err

# Agent AA 收尾核查: 仓库顶层 unittest 套件(AGENTS.md 验证命令)不受影响
# Agent AA final check: repo-root unittest suite (AGENTS.md verification)
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
export PYTHONPATH="$SLURM_SUBMIT_DIR"
FAIL=0
"$PY" -m unittest discover -s tests -v 2>&1 | tail -5 || FAIL=1
echo "ACADEMY_UNITTEST_DONE FAIL=$FAIL"
exit "$FAIL"
