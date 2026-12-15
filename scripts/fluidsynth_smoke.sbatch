#!/bin/bash
#SBATCH -J fs-smoke
#SBATCH -p 64c512g
#SBATCH -t 00:20:00
#SBATCH -c 2
#SBATCH --mem=4G
#SBATCH -o logs/fs_smoke_%j.out
#SBATCH -e logs/fs_smoke_%j.err

# FluidSynth v2(修正 lib64 假阴性) + sf2 资产获取 + 渲染冒烟:
#   1. 验证 ~/.local/lib{,64}/libfluidsynth.so*(51396227 实装 2.6.4)
#   2. sf2 获取: GeneralUser-GS 全 home 确缺(深度8) — 按用户点名资产
#      首次补下载(musical-artifacts / schristiancollins 双源, 拒缓存伪造)
#   3. 冒烟: CDLL 预加载 → Synth() → 三乐器 noteon → WAV → 峰值/时长校验
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

PY=/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python
FAIL=0

echo "=== 1. libfluidsynth 验证(lib+lib64) ==="
LIBDIR=""
for d in "$HOME/.local/lib64" "$HOME/.local/lib"; do
  if ls "$d"/libfluidsynth.so* >/dev/null 2>&1; then
    LIBDIR="$d"; echo "FOUND: $d"; ls "$d" | grep fluidsynth; break
  fi
done
[ -z "$LIBDIR" ] && { echo "libfluidsynth 未找到"; FAIL=1; }

echo "=== 2. sf2 获取(双源候选, 现场解析下载链接) ==="
SF2_DIR="$HOME/violinsense/assets/soundfonts"
mkdir -p "$SF2_DIR"
SF2=""
if ls "$SF2_DIR"/*.sf2 >/dev/null 2>&1; then
  SF2=$(ls "$SF2_DIR"/*.sf2 | head -1)
  echo "SF2_EXISTS: $SF2"
else
  for page in "https://musical-artifacts.com/artifacts/738" \
              "https://www.schristiancollins.com/generaluser.php"; do
    echo "-- page: $page"
    links=$(timeout 30 curl -fsSL "$page" 2>/dev/null \
            | grep -oE '(href|src)="[^"]*\.(sf2|zip)"' \
            | sed 's/.*="//; s/"//' | head -3) || true
    for l in $links; do
      case "$l" in
        http*) url="$l";;
        /*) url="${page%%/artifacts*}$l";;
        *) url="${page%/*}/$l";;
      esac
      echo "-- try: $url"
      f="$SF2_DIR/dl.bin"
      timeout 240 curl -fsSL --maxtime 230 -o "$f" "$url" || { rm -f "$f"; continue; }
      sz=$(stat -c%s "$f" 2>/dev/null || echo 0)
      echo "   downloaded ${sz}B"
      if [ "$sz" -gt 5000000 ] && head -c 4 "$f" | grep -q RIFF; then
        mv "$f" "$SF2_DIR/GeneralUser-GS.sf2"; SF2="$SF2_DIR/GeneralUser-GS.sf2"
        echo "SF2_ACQUIRED: $SF2"; break 2
      fi
      if [ "$sz" -gt 5000000 ] && file "$f" | grep -qi zip; then
        if unzip -o -j "$f" -d "$SF2_DIR" >/dev/null 2>&1 \
           && ls "$SF2_DIR"/*.sf2 >/dev/null 2>&1; then
          rm -f "$f"; SF2=$(ls "$SF2_DIR"/*.sf2 | head -1)
          echo "SF2_ACQUIRED_FROM_ZIP: $SF2"; break 2
        fi
      fi
      rm -f "$f"
    done
  done
  [ -z "$SF2" ] && echo "SF2_ACQUISITION_FAILED: 两源均未命中 — 如实上报 BLOCKED"
fi

echo "=== 3. 渲染冒烟 ==="
if [ -n "$LIBDIR" ]; then
  export LD_LIBRARY_PATH="$LIBDIR:${LD_LIBRARY_PATH:-}"
  export SF2_PATH="$SF2"
  "$PY" - <<'EOF' || FAIL=1
import ctypes
import glob
import os
import struct
import wave

libs = sorted(glob.glob(os.path.expanduser("~/.local/lib*/libfluidsynth.so*")))
soname = [p for p in libs if ".so." in p]
ctypes.CDLL(soname[0] if soname else libs[0])
print("CDLL preload OK")
import fluidsynth

syn = fluidsynth.Synth(samplerate=22050)
syn.start()
print("Synth init OK")

sf2 = os.environ.get("SF2_PATH") or ""
if not sf2:
    print("FS_SMOKE_PARTIAL: 无音色 — 仅验证库加载与 Synth 初始化")
    syn.delete()
    raise SystemExit(0)

assert syn.sfload(sf2) != -1, "sfload 失败"
print("sf2 loaded:", sf2)
ok = True
for prog, vel, dur in ((0, 100, 1.0), (40, 80, 1.4), (24, 90, 1.2)):
    syn.program_change(0, prog)
    syn.noteon(0, 64, vel)
    n = int(22050 * dur)
    buf = syn.get_samples(n)
    syn.noteoff(0, 64)
    data = bytes(bytearray(buf))
    path = f"/tmp/fs_smoke_prog{prog}.wav"
    with wave.open(path, "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(22050)
        w.writeframes(data)
    peak = max(abs(v) for v in struct.unpack(f"<{len(data)//2}h", data))
    print(f"prog={prog} vel={vel} dur={dur}s -> {path} peak={peak}")
    if peak <= 100:
        ok = False
syn.delete()
if not ok:
    raise SystemExit("渲染峰值异常(近静音)")
print("FS_SMOKE_OK")
EOF
fi

echo "FS_SMOKE_DONE FAIL=$FAIL"
exit "$FAIL"
