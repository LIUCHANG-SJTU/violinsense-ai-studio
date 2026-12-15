#!/bin/bash
#SBATCH -J fs-build
#SBATCH -p 64c512g
#SBATCH -t 00:20:00
#SBATCH -c 4
#SBATCH --mem=8G
#SBATCH -o logs/fs_build_%j.out
#SBATCH -e logs/fs_build_%j.err

# FluidSynth 用户级构建 + 渲染冒烟(Task 4, 无 sudo / 不动他人环境):
#   1. sf2 深度搜索(深度 8 — 探测作业深度 5 未命中)
#   2. cmake 配置 external/extracted/fluidsynth-master → ~/.local
#      (禁 sndfile/audio — 渲染走 pyfluidsynth get_samples + wave 模块)
#   3. make -j4 && make install → ~/.local/lib/libfluidsynth.so.*
#   4. 冒烟: 预加载 CDLL → Synth() → 加载 sf2 → 三乐器 noteon 渲染 →
#      写 WAV → 校验 采样率/时长/非静音
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
# 源码根自动发现(zip 解压可能嵌套一层 fluidsynth-master/fluidsynth-master)
FS_ROOT="$HOME/violinsense/external/extracted/fluidsynth-master"
if [ -f "$FS_ROOT/CMakeLists.txt" ]; then
  FS_SRC="$FS_ROOT"
else
  FS_SRC="$(find "$FS_ROOT" -maxdepth 2 -name CMakeLists.txt | head -1 | xargs dirname)"
fi
echo "FS_SRC=$FS_SRC"
BUILD="$HOME/violinsense/external/build-fluidsynth"
FAIL=0

echo "=== 1. sf2 深度搜索(深度 8) ==="
SF2=$(timeout 240 find "$HOME" -maxdepth 8 -iname "*.sf2" -not -path "*/.cache/*" 2>/dev/null | head -1)
if [ -n "$SF2" ]; then
  echo "SF2_FOUND: $SF2"
else
  echo "SF2_NOT_FOUND: 深度 8 全 home 搜索未命中 — 如实上报, 渲染冒烟将跳过音色加载"
fi

echo "=== 2. cmake 配置 ==="
mkdir -p "$BUILD"
cmake -S "$FS_SRC" -B "$BUILD" \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_INSTALL_PREFIX="$HOME/.local" \
  -DBUILD_SHARED_LIBS=ON \
  -Denable-libsndfile=OFF -Denable-audio=OFF -Denable-dbus=OFF \
  -Denable-systemd=OFF -Denable-readline=OFF -Denable-portaudio=OFF \
  -Denable-pulseaudio=OFF -Denable-jack=OFF -Denable-ladspa=OFF \
  || FAIL=1

if [ "$FAIL" = "0" ]; then
  echo "=== 3. make && install ==="
  make -C "$BUILD" -j4 && make -C "$BUILD" install || FAIL=1
  ls -la "$HOME/.local/lib" | grep -i fluidsynth || { echo "安装后未见 libfluidsynth"; FAIL=1; }
fi

if [ "$FAIL" = "0" ]; then
  echo "=== 4. 渲染冒烟(pyfluidsynth + wave 模块) ==="
  export LD_LIBRARY_PATH="$HOME/.local/lib:${LD_LIBRARY_PATH:-}"
  "$PY" - <<EOF || FAIL=1
import ctypes
import glob
import os
import struct
import wave

libs = sorted(glob.glob(os.path.expanduser("~/.local/lib/libfluidsynth.so*")))
print("candidate libs:", libs)
soname = [p for p in libs if ".so." in p and not p.endswith(".dylib")]
ctypes.CDLL(soname[0] if soname else libs[0])
print("CDLL preload OK")
import fluidsynth
syn = fluidsynth.Synth(samplerate=22050)
syn.start()
sf2 = os.environ.get("SF2_PATH") or """$SF2"""
if sf2:
    sid = syn.sfload(sf2)
    assert sid != -1, "sfload 失败"
    print("sf2 loaded:", sf2)
    # 三乐器: 钢琴(0)/小提琴(40)/古典吉他(24), 各 1 音, 力度与时值不同
    for prog, vel, dur in ((0, 100, 1.0), (40, 80, 1.4), (24, 90, 1.2)):
        syn.program_change(0, prog)
        syn.noteon(0, 64, vel)
        n = int(22050 * dur)
        buf = syn.get_samples(n)   # 交错 int16 双声道
        syn.noteoff(0, 64)
        data = bytearray(buf)
        path = f"/tmp/fs_smoke_prog{prog}.wav"
        with wave.open(path, "wb") as w:
            w.setnchannels(2); w.setsampwidth(2); w.setframerate(22050)
            w.writeframes(bytes(data))
        peak = max(abs(v) for v in struct.unpack(f"<{len(data)//2}h", data))
        print(f"prog={prog} vel={vel} dur={dur}s -> {path} peak={peak}")
        assert peak > 100, f"prog={prog} 输出近似静音"
    syn.delete()
    print("FS_SMOKE_OK")
else:
    print("FS_SMOKE_SKIPPED_NO_SF2: 库构建成功但无音色 — 仅验证 Synth 初始化")
    syn.delete()
EOF
fi

echo "FS_BUILD_DONE FAIL=$FAIL"
exit "$FAIL"
