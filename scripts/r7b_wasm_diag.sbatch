#!/bin/bash
#SBATCH -J r7b-wasm-diag
#SBATCH -p 64c512g
#SBATCH -t 00:05:00
#SBATCH -c 2
#SBATCH --mem=4G
#SBATCH -o logs/r7b_diag_%j.out
#SBATCH -e logs/r7b_diag_%j.err
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
CHROME=$(ls -d ~/.cache/ms-playwright/chromium-1248/chrome-linux64/chrome 2>/dev/null | head -1)
echo "CHROME=$CHROME"
"$HOME/.local/node/bin/node" -e "console.log(require('$SLURM_SUBMIT_DIR/node_modules/playwright/package.json').version)" 2>/dev/null || echo "playwright-not-at-root"
cd web
CHROMIUM_PATH="$CHROME" node tests/e2e/r7b-wasm-diag.mjs
