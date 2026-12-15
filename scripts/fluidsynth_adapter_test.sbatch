#!/bin/bash
#SBATCH -J fs-adapter
#SBATCH -p 64c512g
#SBATCH -t 00:15:00
#SBATCH -c 2
#SBATCH --mem=4G
#SBATCH -o logs/fs_adapter_%j.out
#SBATCH -e logs/fs_adapter_%j.err

# 合成适配器验证(Task 4 交付): 校验类测试 + 渲染类测试
# (三乐器单音 WAV 结构/非静音 + 多声部合奏混音 + 逐字节确定性) +
# 合奏演示产物指标归档(benchmarks/results/fluidsynth_adapter/, 小 JSON)。
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
FAIL=0

export LD_LIBRARY_PATH="$HOME/.local/lib64:${LD_LIBRARY_PATH:-}"
export VIOLINSENSE_SF2="$HOME/violinsense/assets/soundfonts/GeneralUser-GS.sf2"

echo "=== SoundFont 锁定(来源/版本/SHA256/许可证) ==="
"$PY" - <<'EOF' || FAIL=1
import hashlib
import json
import os

sf2 = os.environ["VIOLINSENSE_SF2"]
h = hashlib.sha256(open(sf2, "rb").read()).hexdigest()
lock = {
    "name": "GeneralUser-GS.sf2",
    "version": "2.x (mrbumpy409/GeneralUser-GS mirror)",
    "source": "https://github.com/mrbumpy409/GeneralUser-GS (raw via gh api)",
    "size_bytes": os.path.getsize(sf2),
    "sha256": h,
    "license": "GeneralUser GS license — royalty-free use and redistribution "
               "(S. Christian Collins); not committed to git (32MB binary)",
    "stored_at": "~/violinsense/assets/soundfonts/GeneralUser-GS.sf2",
}
dest = "engines/synthesis/soundfont.lock.json"
old = json.load(open(dest)) if os.path.exists(dest) else None
json.dump(lock, open(dest, "w"), indent=1)
print("SF2_LOCK sha256=", h[:16], "size=", lock["size_bytes"],
      "unchanged=" + str(bool(old and old.get("sha256") == h)))
EOF

echo "=== 适配器测试 ==="
"$PY" -m pytest backend/tests/test_fluidsynth_adapter.py -v || FAIL=1

echo "=== 合奏演示(Triodule: 钢琴+小提琴+古典吉他 16 小节) ==="
"$PY" - <<'EOF' || FAIL=1
import json
import os
import sys
import wave
from pathlib import Path

sys.path.insert(0, os.getcwd())
from engines.synthesis.fluidsynth_adapter import (
    GM_PROGRAMS,
    notes_from_piece,
    render_to_wav,
)

sf2 = os.environ["VIOLINSENSE_SF2"]
# C 大调 16 拍三声部: 钢琴旋律 / 小提琴长音对声部 / 吉他和弦根音-五音
melody = [60, 62, 64, 65, 67, 69, 71, 72, 71, 69, 67, 65, 64, 62, 60, 60]
piece = []
for i, p in enumerate(melody):
    piece.append((float(i), p, 1.0, 0, GM_PROGRAMS["piano"]))
for i, p in enumerate((67, 69, 71, 72)):
    piece.append((float(i * 4), p, 4.0, 1, GM_PROGRAMS["violin"]))
for bar, root in enumerate((48, 53, 55, 48)):
    piece.append((float(bar * 4), root, 4.0, 2, GM_PROGRAMS["guitar"]))
    piece.append((float(bar * 4), root + 7, 4.0, 2, GM_PROGRAMS["guitar"]))

notes = notes_from_piece(piece, bpm=96.0)
wav = render_to_wav(notes, sf2_path=sf2)
out = Path("/tmp/violinsense_ensemble_demo.wav")
out.write_bytes(wav)
with wave.open(str(out)) as w:
    frames, rate = w.getnframes(), w.getframerate()
    data = w.readframes(frames)
import struct

peak = max(abs(v) for v in struct.unpack(f"<{len(data)//2}h", data))
rms = (sum(v * v for v in struct.unpack(f"<{len(data)//2}h", data))
       / (len(data) // 2)) ** 0.5
report = {
    "demo": "piano+violin+guitar 16-beat ensemble",
    "n_notes": len(notes),
    "wav_bytes": len(wav),
    "duration_sec": round(frames / rate, 3),
    "sample_rate": rate,
    "peak": peak,
    "rms": round(rms, 1),
    "deterministic": render_to_wav(notes, sf2_path=sf2) == wav,
    "sf2_sha256_first8": __import__("hashlib").sha256(
        open(sf2, "rb").read()).hexdigest()[:8],
}
dest = Path("benchmarks/results/fluidsynth_adapter")
dest.mkdir(parents=True, exist_ok=True)
(dest / "render_report.json").write_text(json.dumps(report, indent=1))
print("ENSEMBLE_DEMO", json.dumps(report))
# 16 拍 @96BPM = 10s + 尾音 0.4s ≈ 10.4s(51396442 实证 10.8s)
assert peak > 500 and frames / rate > 10.0, "演示时长/峰值异常"
EOF

echo "FS_ADAPTER_DONE FAIL=$FAIL"
exit "$FAIL"
