#!/bin/bash
#SBATCH -J vs-acad-fe
#SBATCH -p 64c512g
#SBATCH -t 00:30:00
#SBATCH -c 4
#SBATCH --mem=8G
#SBATCH -o logs/academy_fe_%j.out
#SBATCH -e logs/academy_fe_%j.err

# Agent AA: worktree 内 npm install(缺失依赖) + tsc/vite 生产构建
# Agent AA: npm install (missing deps in fresh worktree) + tsc/vite production build
set -uo pipefail
cd "$SLURM_SUBMIT_DIR/web"
NPM="$HOME/.local/node/bin/npm"
FAIL=0
"$NPM" install --no-audit --no-fund || FAIL=1
"$NPM" run build || FAIL=1
echo "ACADEMY_FE_DONE FAIL=$FAIL"
exit $FAIL
