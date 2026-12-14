"""ViolinSense-Pitch: Expressive Pitch Intelligence (Research Track 01).

表现性感知音准分析模块（纯 Python 可运行基线，不依赖外部重库）：
- 将连续 F0 轨迹分割为音符片段、滑音（glissando）过渡段与静音段
- 对每个音符稳态区间计算中位音准中心（intonation center），避免将揉弦或滑音误判为走音
- 通过零交叉周期分析与峰峰值百分位估计揉弦速率（Hz）、幅度（cents）与置信度
"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from typing import Optional


@dataclass
class PitchFrame:
    time_sec: float
    f0_hz: Optional[float]
    confidence: float = 1.0


@dataclass
class ExpressiveNoteReport:
    start_sec: float
    end_sec: float
    target_midi: int
    steady_center_cents: float
    vibrato_detected: bool
    vibrato_rate_hz: Optional[float]
    vibrato_extent_cents: Optional[float]
    vibrato_confidence: float
    glissando_frames: int
    classification: str  # steady_in_tune | expressive_vibrato | sharp_center | flat_center | glissando


def hz_to_midi_float(f0_hz: float, a4_hz: float = 440.0) -> float:
    return 69.0 + 12.0 * math.log2(f0_hz / a4_hz)


def midi_to_hz(midi: float, a4_hz: float = 440.0) -> float:
    return a4_hz * (2.0 ** ((midi - 69.0) / 12.0))


def analyze_expressive_pitch(
    frames: list[PitchFrame],
    a4_hz: float = 440.0,
    min_note_frames: int = 8,
    glissando_slope_cents_per_sec: float = 450.0,
) -> list[ExpressiveNoteReport]:
    """Segment an F0 track into expressive notes, separating steady center, vibrato, and glissando."""
    if len(frames) < min_note_frames:
        return []

    # 1. Segment voiced contiguous runs and split on semitone jumps (> 85 cents)
    runs: list[list[PitchFrame]] = []
    cur: list[PitchFrame] = []
    for fr in frames:
        if fr.f0_hz is None or fr.f0_hz <= 0 or fr.confidence < 0.25:
            if len(cur) >= min_note_frames:
                runs.append(cur)
            cur = []
            continue
        if cur:
            prev_m = hz_to_midi_float(cur[-1].f0_hz or fr.f0_hz, a4_hz)
            curr_m = hz_to_midi_float(fr.f0_hz, a4_hz)
            if abs(curr_m - prev_m) > 0.85:
                if len(cur) >= min_note_frames:
                    runs.append(cur)
                cur = [fr]
                continue
        cur.append(fr)
    if len(cur) >= min_note_frames:
        runs.append(cur)

    reports: list[ExpressiveNoteReport] = []
    for run in runs:
        midi_vals = [hz_to_midi_float(f.f0_hz or 440.0, a4_hz) for f in run]
        # Exclude edge glissando frames where local pitch slope is both steep AND monotonic
        steady_idx: list[int] = []
        gliss_count = 0
        for i in range(len(run)):
            is_gliss = False
            if 2 <= i < len(run) - 2:
                d_prev = midi_vals[i] - midi_vals[i - 2]
                d_next = midi_vals[i + 2] - midi_vals[i]
                dt = max(1e-4, run[i + 2].time_sec - run[i - 2].time_sec)
                slope = abs((midi_vals[i + 2] - midi_vals[i - 2]) * 100.0) / dt
                # Monotonic steep slide (same direction across neighborhood, not vibrato turnaround)
                if d_prev * d_next > 0 and slope > glissando_slope_cents_per_sec and abs(midi_vals[i + 2] - midi_vals[i - 2]) > 0.35:
                    is_gliss = True
            if is_gliss:
                gliss_count += 1
                continue
            steady_idx.append(i)

        if len(steady_idx) < 4:
            steady_idx = list(range(len(run)))

        steady_midis = [midi_vals[i] for i in steady_idx]
        med_midi = statistics.median(steady_midis)
        target_midi = int(round(med_midi))
        cents_seq = [(midi_vals[i] - target_midi) * 100.0 for i in steady_idx]
        center_cents = statistics.median(cents_seq)
        detrended = [c - center_cents for c in cents_seq]

        # Estimate peak-to-peak vibrato extent (5th..95th percentile) & rate via zero crossings
        sorted_det = sorted(detrended)
        p05 = sorted_det[max(0, int(0.05 * (len(sorted_det) - 1)))]
        p95 = sorted_det[min(len(sorted_det) - 1, int(0.95 * (len(sorted_det) - 1)))]
        extent = p95 - p05

        zero_crossings = 0
        for a, b in zip(detrended, detrended[1:]):
            if (a <= 0 < b) or (a >= 0 > b):
                zero_crossings += 1
        span_sec = max(1e-3, run[steady_idx[-1]].time_sec - run[steady_idx[0]].time_sec)
        est_rate = (zero_crossings / 2.0) / span_sec

        vib_detected = extent >= 16.0 and 3.5 <= est_rate <= 9.0 and span_sec >= 0.35
        vib_conf = min(1.0, (extent / 50.0) * (1.0 - abs(est_rate - 6.0) / 6.0)) if vib_detected else 0.0

        if gliss_count > len(run) * 0.45 and not vib_detected:
            cls = "glissando"
        elif abs(center_cents) <= 10.0:
            cls = "expressive_vibrato" if vib_detected else "steady_in_tune"
        elif center_cents > 10.0:
            cls = "sharp_center"
        else:
            cls = "flat_center"

        reports.append(
            ExpressiveNoteReport(
                start_sec=round(run[0].time_sec, 4),
                end_sec=round(run[-1].time_sec, 4),
                target_midi=target_midi,
                steady_center_cents=round(center_cents, 2),
                vibrato_detected=vib_detected,
                vibrato_rate_hz=round(est_rate, 2) if vib_detected else None,
                vibrato_extent_cents=round(extent, 2) if vib_detected else None,
                vibrato_confidence=round(max(0.0, vib_conf), 3),
                glissando_frames=gliss_count,
                classification=cls,
            )
        )
    return reports
