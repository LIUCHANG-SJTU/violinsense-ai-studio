#!/bin/bash
#SBATCH -J vs-acad-base
#SBATCH -p 64c512g
#SBATCH -t 00:20:00
#SBATCH -c 4
#SBATCH --mem=8G
#SBATCH -o logs/academy_baseline_%j.out
#SBATCH -e logs/academy_baseline_%j.err

# Agent AA 基线冒烟: 既有 exam/maestro/expression 后端测试 + 前端构建全绿才动手
# Agent AA baseline smoke: existing backend tests + frontend build must be green first
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs
PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
NPM="$HOME/.local/node/bin/npm"
FAIL=0

export PYTHONPATH="$SLURM_SUBMIT_DIR" OMP_NUM_THREADS=2
echo "== backend pytest (exam/maestro/expression/ensemble/workspace) =="
"$PY" -m pytest backend/tests/test_exam_structure.py backend/tests/test_maestro.py \
  backend/tests/test_expression.py backend/tests/test_ensemble_api.py \
  backend/tests/test_workspace.py -q 2>&1 | tail -6 || FAIL=1

echo "== frontend build =="
(cd web && "$NPM" run build) >/dev/null 2>&1 || { echo "WEB_BUILD_FAIL"; FAIL=1; }
if [ "$FAIL" = 0 ]; then echo "BASELINE_GREEN"; else echo "BASELINE_FAIL"; fi
exit "$FAIL"
