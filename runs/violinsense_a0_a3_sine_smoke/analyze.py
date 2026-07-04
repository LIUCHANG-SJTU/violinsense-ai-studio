"""
ViolinSense A0-A3 Sine Smoke Test
本地声学分析 pipeline 秒级验证：生成 A4=440Hz 正弦波 → librosa 提取 F0 → 计算 metrics。
不下载模型、不 clone、不安装重依赖。
"""
import json
import math
from pathlib import Path

import numpy as np
import soundfile as sf
import librosa

OUT = Path(__file__).parent
SR = 22050
DURATION = 3.0
F_TARGET = 440.0  # A4
AMP = 0.2

# ---- A0: 生成 3 秒 A4 正弦波 ----
n = int(SR * DURATION)
t = np.linspace(0.0, DURATION, n, endpoint=False)
y = AMP * np.sin(2.0 * np.pi * F_TARGET * t).astype(np.float32)

wav_path = OUT / "a4_440_sine.wav"
sf.write(wav_path, y, SR, subtype="FLOAT")

# ---- A1/A2: F0 提取 ----
# 把搜索范围收窄到 A3(220) - A5(880)，干净包住 440，对纯正弦波更稳
fmin = librosa.note_to_hz("A3")
fmax = librosa.note_to_hz("A5")

f0_pyin, voiced_flag, _voiced_prob = librosa.pyin(
    y, fmin=fmin, fmax=fmax, sr=SR, fill_na=np.nan
)
f0_yin = librosa.yin(y, fmin=fmin, fmax=fmax, sr=SR)


def cents_of(f_hz: float, target: float = F_TARGET) -> float:
    return 1200.0 * math.log2(f_hz / target)


def summarize(name: str, f0_frame, voiced_mask):
    voiced_mask = np.asarray(voiced_mask, dtype=bool)
    f0_v = np.asarray(f0_frame)[voiced_mask]
    if f0_v.size == 0:
        return {
            "engine": name,
            "frames_total": int(len(f0_frame)),
            "frames_voiced": 0,
            "voiced_ratio": 0.0,
            "mean_f0_hz": None,
            "median_f0_hz": None,
            "std_f0_hz": None,
            "mean_cents_error": None,
            "median_cents_error": None,
            "stable_frames_ratio_within_10cents": 0.0,
        }
    cents = np.array([cents_of(f) for f in f0_v])
    return {
        "engine": name,
        "frames_total": int(len(f0_frame)),
        "frames_voiced": int(f0_v.size),
        "voiced_ratio": round(float(f0_v.size / len(f0_frame)), 4),
        "mean_f0_hz": round(float(np.mean(f0_v)), 3),
        "median_f0_hz": round(float(np.median(f0_v)), 3),
        "std_f0_hz": round(float(np.std(f0_v)), 3),
        "mean_cents_error": round(float(np.mean(cents)), 3),
        "median_cents_error": round(float(np.median(cents)), 3),
        "stable_frames_ratio_within_10cents": round(float(np.mean(np.abs(cents) <= 10.0)), 4),
    }


pyin_stats = summarize("librosa.pyin", f0_pyin, voiced_flag)
yin_stats = summarize("librosa.yin", f0_yin, ~np.isnan(f0_yin))

result = {
    "test": "violinsense_a0_a3_sine_smoke",
    "input": {
        "waveform": "sine",
        "target_frequency_hz": F_TARGET,
        "target_note": "A4",
        "sample_rate": SR,
        "duration_sec": DURATION,
        "amplitude": AMP,
        "fmin_hz": float(fmin),
        "fmax_hz": float(fmax),
    },
    "outputs": {
        "wav": str(wav_path.name),
    },
    "primary": pyin_stats,
    "fallback": yin_stats,
}

result_path = OUT / "result.json"
result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(result, ensure_ascii=False, indent=2))
