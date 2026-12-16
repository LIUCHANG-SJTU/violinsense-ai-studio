#!/bin/bash
#SBATCH -J align-reg
#SBATCH -p 64c512g
#SBATCH -t 00:20:00
#SBATCH -c 4
#SBATCH --mem=8G
#SBATCH -o logs/align_reg_%j.out
#SBATCH -e logs/align_reg_%j.err

# Align 统一回归入口(V2.2 轮):
#   Stage 1  AST 重复定义审计 + pyflakes 未定义名检查(有真实失败门槛)
#   Stage 2  pytest 全部 Align 回归(V2.1 + V2.2 行为锁定, Task 2 边界)
#   Stage 3  Benchmark V1.2(对照回归 — Task 2 修正不得破坏 V2.1 已有结果)
#   Stage 4  Benchmark V2(多乐面族 × 13 场景 × 7 臂, 曲目级划分)
# 任一阶段失败 → 作业退出码非 0(可靠退出码传播)。
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
FAIL=0

echo "=== Stage 1: AST 重复定义审计 + pyflakes ==="
"$PY" - <<'EOF' || FAIL=1
import ast
import glob
import io
import sys

FILES = [
    "engines/score_following/align_v2.py",
    "engines/score_following/align_v22.py",
    "engines/score_following/greedy_v04c.py",
    "benchmarks/align_benchmark_v2.py",
    "backend/tests/test_align_v2.py",
]
bad = 0
for f in FILES:
    tree = ast.parse(open(f).read(), f)
    names = [n.name for n in tree.body
             if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
    dup = sorted({x for x in names if names.count(x) > 1})
    print(f"{f}: {'DUP ' + str(dup) if dup else 'clean'}")
    bad |= bool(dup)
try:
    from pyflakes.api import checkRecursive
    from pyflakes.reporter import Reporter

    for f in FILES:
        out = io.StringIO()
        checkRecursive(Reporter(out, out), [f.rsplit('/', 1)[0]])
        hits = [ln for ln in out.getvalue().splitlines() if "undefined name" in ln]
        if hits:
            bad |= 1
            print(f"pyflakes({f}): 未定义名 —", *hits, sep="\n  ")
        else:
            print(f"pyflakes({f}): OK")
except ImportError:
    print("pyflakes 未安装 — 跳过未定义名检查(如实缺省)")
sys.exit(1 if bad else 0)
EOF

echo "=== Stage 2: pytest Align 回归 + 评价器 + 合成 + 调度器 + Ensemble API + Expression C1 + 考级结构镜像 ==="
export LD_LIBRARY_PATH="$HOME/.local/lib64:${LD_LIBRARY_PATH:-}"
export VIOLINSENSE_SF2="$HOME/violinsense/assets/soundfonts/GeneralUser-GS.sf2"
"$PY" -m pytest backend/tests/test_align_v2.py backend/tests/test_benchmark_evaluator.py backend/tests/test_fluidsynth_adapter.py backend/tests/test_accompaniment_scheduler.py backend/tests/test_ensemble_api.py backend/tests/test_expression.py backend/tests/test_exam_structure.py -v || FAIL=1

echo "=== Stage 3: Benchmark V1.2 对照回归 ==="
"$PY" benchmarks/align_benchmark.py || FAIL=1

echo "=== Stage 4: Benchmark V2(多乐面统一评测, P0.2 坐标口径) ==="
"$PY" benchmarks/align_benchmark_v2.py || FAIL=1

echo "=== Stage 5: SoundFont 锁校验(比对既有 SHA256, 不重写) + 合奏演示回归 ==="
"$PY" - <<'EOF' || FAIL=1
import hashlib
import json
import os

sf2 = os.environ["VIOLINSENSE_SF2"]
h = hashlib.sha256(open(sf2, "rb").read()).hexdigest()
dest = "engines/synthesis/soundfont.lock.json"
if os.path.exists(dest):
    lock = json.load(open(dest))
    if lock.get("sha256") != h:
        print(f"SF2_LOCK_MISMATCH: lock={lock.get('sha256')[:16]} actual={h[:16]}")
        raise SystemExit(1)
    print("SF2_LOCK_VERIFIED", h[:16])
else:
    lock = {"name": "GeneralUser-GS.sf2",
            "version": "2.x (mrbumpy409/GeneralUser-GS mirror)",
            "source": "https://github.com/mrbumpy409/GeneralUser-GS (raw via gh api)",
            "size_bytes": os.path.getsize(sf2), "sha256": h,
            "license": "GeneralUser GS license — royalty-free use and "
                       "redistribution (S. Christian Collins); not committed "
                       "to git (32MB binary)",
            "stored_at": "~/violinsense/assets/soundfonts/GeneralUser-GS.sf2"}
    json.dump(lock, open(dest, "w"), indent=1)
    print("SF2_LOCK_CREATED", h[:16])
EOF
"$PY" - <<'EOF' || FAIL=1
import json
import os
import struct
import sys
import wave

sys.path.insert(0, os.getcwd())
from engines.synthesis.fluidsynth_adapter import (
    GM_PROGRAMS,
    notes_from_piece,
    render_to_wav,
)

sf2 = os.environ["VIOLINSENSE_SF2"]
melody = [60, 62, 64, 65, 67, 69, 71, 72, 71, 69, 67, 65, 64, 62, 60, 60]
piece = [(float(i), p, 1.0, 0, GM_PROGRAMS["piano"]) for i, p in enumerate(melody)]
for i, p in enumerate((67, 69, 71, 72)):
    piece.append((float(i * 4), p, 4.0, 1, GM_PROGRAMS["violin"]))
for bar, root in enumerate((48, 53, 55, 48)):
    piece.append((float(bar * 4), root, 4.0, 2, GM_PROGRAMS["guitar"]))
    piece.append((float(bar * 4), root + 7, 4.0, 2, GM_PROGRAMS["guitar"]))
notes = notes_from_piece(piece, bpm=96.0)
wav = render_to_wav(notes, sf2_path=sf2)
open("/tmp/violinsense_ensemble_demo.wav", "wb").write(wav)
with wave.open("/tmp/violinsense_ensemble_demo.wav") as w:
    frames, rate = w.getnframes(), w.getframerate()
    data = w.readframes(frames)
vals = struct.unpack(f"<{len(data)//2}h", data)
peak = max(abs(v) for v in vals)
rms = (sum(v * v for v in vals) / (len(data) // 2)) ** 0.5
report = {"demo": "piano+violin+guitar 16-beat ensemble (unified timeline)",
          "n_notes": len(notes), "wav_bytes": len(wav),
          "duration_sec": round(frames / rate, 3), "sample_rate": rate,
          "peak": peak, "rms": round(rms, 1),
          "deterministic": render_to_wav(notes, sf2_path=sf2) == wav}
os.makedirs("benchmarks/results/fluidsynth_adapter", exist_ok=True)
json.dump(report, open("benchmarks/results/fluidsynth_adapter/render_report.json", "w"), indent=1)
print("ENSEMBLE_DEMO", json.dumps(report))
# 16 拍 @96BPM = 10s + release 尾音(统一时间轴含完整 release)
assert peak > 500 and frames / rate > 10.0, "演示时长/峰值异常"
EOF

echo "ALIGN_REG_ALL_DONE FAIL=$FAIL"
exit "$FAIL"
