#!/bin/bash
#SBATCH -J vagi-smoke
#SBATCH -p 64c512g
#SBATCH -t 00:20:00
#SBATCH -c 4
#SBATCH --mem=8G
#SBATCH -o logs/vagi_smoke_%j.out
#SBATCH -e logs/vagi_smoke_%j.err

# VAGI 最小冒烟(强制 sbatch 纪律): 语法检查 → 全部单测(vsai venv, 计算节点)
# VAGI minimal smoke: syntax check + full unit tests on a compute node.

set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
FAIL=0

echo "=== 1. 语法检查 py_compile ==="
$PY -m py_compile engines/transcribe/vagi.py backend/tests/test_vagi.py \
  || FAIL=1

echo "=== 2. VAGI 单测(pytest, 真实 numpy 合成信号) ==="
$PY -m pytest backend/tests/test_vagi.py -v --tb=short || FAIL=1

echo "=== 3. 最小端到端(合成谐波音频 + 双模型候选) ==="
$PY - <<'EOF'
import numpy as np, json, sys
sys.path.insert(0, ".")
from engines.transcribe.vagi import CandidateNote, VagiConfig, infer, midi_to_hz

sr = 22050
buf = np.zeros(int(sr * 3.0))
t = np.arange(int(sr * 1.2)) / sr
for m, on in ((60, 0.3), (64, 0.9), (67, 1.5)):
    f = midi_to_hz(m)
    env = np.exp(-2.0 * t) * np.minimum(1.0, t / 0.01)
    tone = sum(k ** -1.0 * np.sin(2 * np.pi * k * f * t) for k in range(1, 6))
    s = int(sr * on)
    buf[s:s + len(t)] += 0.35 * tone * env
cands = [CandidateNote("basic_pitch", 60, 0.30, 1.50),
         CandidateNote("transkun", 60, 0.31, 1.50),
         CandidateNote("basic_pitch", 84, 0.30, 1.50)]  # 幽灵八度(无独立证据)
res = infer(buf, sr, cands, VagiConfig())
print("SMOKE_RESULT", json.dumps({
    "n_nodes": res.n_nodes, "n_kept": len(res.kept),
    "kept_pitches": sorted(d.pitch_midi for d in res.kept),
    "rtf": round(res.rtf(), 4),
    "ghost84_kept": next(bool(d.kept) for d in res.decisions if d.pitch_midi == 84),
    "peak_mb": round(res.peak_memory_mb, 1)}, ensure_ascii=False))
EOF
[ $? -ne 0 ] && FAIL=1

echo "=== SMOKE_RC=$FAIL ==="
exit $FAIL
