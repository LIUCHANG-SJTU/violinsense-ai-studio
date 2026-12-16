#!/bin/bash
#SBATCH -J fe-build
#SBATCH -p 64c512g
#SBATCH -t 00:20:00
#SBATCH -c 4
#SBATCH --mem=8G
#SBATCH -o logs/fe_build_%j.out
#SBATCH -e logs/fe_build_%j.err

# 前端验收(V0.5-E): tsc 检查 + 生产构建(node_modules 复用已有安装)
set -uo pipefail
cd "$SLURM_SUBMIT_DIR/web"
mkdir -p ../logs
NPM="$HOME/.local/node/bin/npm"
FAIL=0
echo "=== tsc + vite build ==="
"$NPM" run build || FAIL=1
echo "FE_BUILD_DONE FAIL=$FAIL"
exit $FAIL
