#!/bin/bash
#SBATCH -J vs-smoke
#SBATCH -p 64c512g
#SBATCH -t 00:15:00
#SBATCH -c 4
#SBATCH -o logs/smoke_%j.out
#SBATCH -e logs/smoke_%j.err

# ViolinSense V0.2 backend smoke test (cluster-legal: runs on a compute node).
# Usage: sbatch scripts/smoke_backend.sbatch   (from repo root)

set -euo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

VSAI=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
export PYTHONPATH="$SLURM_SUBMIT_DIR"
export VIOLINSENSE_DATA_DIR="$SLURM_SUBMIT_DIR/data"

echo "== engine import check =="
"$VSAI" -c "
from engines.acoustic.pitch import available_engines, extract_pitch, summarize_pitch
import numpy as np
print('engines:', available_engines())
t = np.linspace(0, 2, 44100, endpoint=False)
tr = extract_pitch((0.2*np.sin(2*np.pi*440*t)).astype('float32'), 22050)
s = summarize_pitch(tr, 440.0)
print('engine:', s.engine, 'median cents:', s.median_cents_error, 'voiced:', s.voiced_ratio)
assert abs(s.median_cents_error) < 5 and s.voiced_ratio > 0.9, 'engine failed'
print('ENGINE_OK')
"

echo "== pytest =="
"$VSAI" -m pytest backend/tests -q

echo "== uvicorn boot + health probe =="
"$VSAI" -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8737 --log-level warning &
UVPID=$!
sleep 4
curl -sf http://127.0.0.1:8737/api/v1/health
echo ""
kill $UVPID 2>/dev/null || true

echo "SMOKE_ALL_OK"
