#!/bin/bash
#SBATCH -J fs-probe
#SBATCH -p 64c512g
#SBATCH -t 00:10:00
#SBATCH -c 2
#SBATCH --mem=4G
#SBATCH -o logs/fs_probe_%j.out
#SBATCH -e logs/fs_probe_%j.err

# FluidSynth 环境探测(Task 4 前置, 仅诊断不构建):
#   1. find_library / ldconfig / 用户级库目录
#   2. sf2 音色文件全.home 有界深度搜索
#   3. pyfluidsynth 可用性 + 实际 Synth() 初始化冒烟
#   4. partitura 自带示例数据盘点(真实乐谱评测臂)
#   5. 构建可行性: cmake / libsndfile / conda-forge 通道
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python

echo "=== 1. libfluidsynth 动态库探测 ==="
"$PY" - <<'EOF'
import ctypes.util
lib = ctypes.util.find_library("fluidsynth")
print("find_library('fluidsynth'):", lib)
EOF
ldconfig -p 2>/dev/null | grep -i fluidsynth || echo "ldconfig: 无 fluidsynth 条目"
for d in ~/.local/lib ~/.local/lib64 ~/miniconda3/envs/*/lib; do
  ls "$d" 2>/dev/null | grep -i "libfluidsynth" && echo "  ^ found in $d"
done || true

echo "=== 2. sf2 音色搜索(home, 深度5, 有界) ==="
timeout 120 find "$HOME" -maxdepth 5 -iname "*.sf2" -not -path "*/.cache/*" 2>/dev/null | head -10
echo "SF2_SEARCH_DONE"

echo "=== 3. pyfluidsynth Synth 初始化冒烟 ==="
"$PY" - <<'EOF' 2>&1 | tail -8
try:
    import fluidsynth
    print("pyfluidsynth module OK:", fluidsynth.__file__)
    try:
        s = fluidsynth.Synth(samplerate=22050)
        print("Synth() init OK")
        s.start()
        s.delete()
    except Exception as e:
        print("Synth() init FAILED:", type(e).__name__, str(e)[:200])
except ImportError as e:
    print("pyfluidsynth import FAILED:", e)
EOF

echo "=== 4. partitura 自带示例数据盘点 ==="
"$PY" - <<'EOF'
import glob
import os

import partitura

base = os.path.dirname(partitura.__file__)
print("partitura", partitura.__version__, "at", base)
for pat in ("tests/data/*.musicxml", "tests/data/*.mid", "assets/*"):
    hits = glob.glob(os.path.join(base, pat))[:6]
    print(f"{pat}: {len(hits)}", [os.path.basename(h) for h in hits])
EOF

echo "=== 5. 构建可行性 ==="
which cmake && cmake --version | head -1 || echo "cmake 缺失"
ls ~/miniconda3/envs 2>/dev/null
for e in ~/miniconda3/envs/*/lib/libsndfile*; do [ -e "$e" ] && echo "libsndfile: $e" && break; done || true
echo "FS_PROBE_DONE"
