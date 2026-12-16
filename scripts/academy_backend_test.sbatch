#!/bin/bash
#SBATCH -J vs-acad-py
#SBATCH -p 64c512g
#SBATCH -t 00:15:00
#SBATCH -c 4
#SBATCH --mem=8G
#SBATCH -o logs/academy_pytest_%j.out
#SBATCH -e logs/academy_pytest_%j.err

# Agent AA: academy 后端严格测试(计算节点纪律: python 一律 sbatch)
# Agent AA: academy backend tests (HPC discipline: python via sbatch only)
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
export PYTHONPATH="$SLURM_SUBMIT_DIR" OMP_NUM_THREADS=2
FAIL=0
"$PY" -m pytest backend/tests/test_academy.py -q --tb=short 2>&1 | tail -80 || FAIL=1
# 回归: 既有套件不破坏 / regression: existing suites stay green
"$PY" -m pytest backend/tests/test_exam_structure.py backend/tests/test_maestro.py \
  backend/tests/test_expression.py backend/tests/test_workspace.py -q 2>&1 | tail -4 || FAIL=1
echo "ACADEMY_PYTEST_DONE FAIL=$FAIL"
exit $FAIL
