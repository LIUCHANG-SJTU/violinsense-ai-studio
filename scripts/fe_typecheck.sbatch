#!/bin/bash
#SBATCH -J fe-tsc
#SBATCH -p 64c512g
#SBATCH -c 4
#SBATCH --mem=16G
#SBATCH -t 00:10:00
#SBATCH -o logs/fe_tsc_%j.out
cd /dssg/home/acct-lyannan/cyrus.liu/violinsense/r6_integ2/web
export PATH="$HOME/.local/node/bin:$PATH"
npx tsc --noEmit 2>&1 | head -40
echo "TSC_RC=${PIPESTATUS[0]}"
