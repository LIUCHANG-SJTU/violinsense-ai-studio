#!/bin/bash
#SBATCH -J fe-install
#SBATCH -p 64c512g
#SBATCH -t 00:20:00
#SBATCH -c 4
#SBATCH --mem=8G
#SBATCH -o logs/fe_install_%j.out
#SBATCH -e logs/fe_install_%j.err
set -uo pipefail
cd "$SLURM_SUBMIT_DIR/web"
NPM="$HOME/.local/node/bin/npm"
FAIL=0
"$NPM" install --no-audit --no-fund || FAIL=1
"$NPM" run build || FAIL=1
# npm test 验证(多文件编译路径修复 + 四单测套件)
"$NPM" test || FAIL=1
echo "FE_INSTALL_BUILD_DONE FAIL=$FAIL"
exit $FAIL
