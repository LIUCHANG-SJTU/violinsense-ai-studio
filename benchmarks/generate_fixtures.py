"""Deterministic synthetic fixture generator for ViolinSense-Bench (100% original & legal)."""
from __future__ import annotations

import math
from typing import Any

from engines.score_following.online_align import ScoreTarget
from engines.violin.expressive_pitch import PitchFrame, midi_to_hz
from musicir.models import (
    KeySignature,
    MusicIRDocument,
    Provenance,
    ScoreEvent,
    ScorePart,
    TimeSignature,
)


def build_a_major_scale_doc() -> MusicIRDocument:
    """One-octave A major violin scale (A4..A5) with clean measure structure."""
    pitches = [69, 71, 73, 74, 76, 78, 80, 81]
    events = [
        ScoreEvent(
            event_id=f"e{idx + 1}",
            kind="note",
            measure=(idx // 4) + 1,
            onset_beats=float(idx),
            duration_beats=1.0,
            midi=midi,
        )
        for idx, midi in enumerate(pitches)
    ]
    return MusicIRDocument(
        id="bench_a_major_scale",
        title="A Major Calibration Scale (Synthetic)",
        composer="ViolinSense-Bench",
        tempo_bpm=90.0,
        time_signature=TimeSignature(4, 4),
        key_signature=KeySignature(fifths=3, mode="major"),
        parts=[ScorePart(part_id="P1", name="Violin", instrument="violin", events=events)],
        provenance=Provenance(source_format="synthetic", source_name="violinsense-bench", license="CC0-1.0"),
    )


def build_guitar_arpeggio_phrase() -> list[int]:
    """24-note guitar arpeggio + scale phrase spanning multiple neck positions."""
    return [
        52, 59, 64, 67, 71, 67, 64, 59,
        55, 62, 67, 71, 74, 71, 67, 62,
        57, 64, 69, 72, 76, 72, 69, 64,
    ]


def build_vibrato_frames(
    *,
    center_midi: float = 69.0,
    offset_cents: float = 4.0,
    vibrato_rate_hz: float = 5.8,
    vibrato_extent_cents: float = 28.0,
    duration_sec: float = 2.4,
    hop_sec: float = 0.01,
) -> list[PitchFrame]:
    """Synthesize an expressive violin sustain frame sequence with known ground-truth center & vibrato."""
    frames: list[PitchFrame] = []
    n = int(duration_sec / hop_sec)
    for i in range(n):
        t = i * hop_sec
        env = min(1.0, max(0.0, (t - 0.15) / 0.25))
        cents = offset_cents + env * vibrato_extent_cents * math.sin(2.0 * math.pi * vibrato_rate_hz * t)
        f0 = midi_to_hz(center_midi + cents / 100.0)
        frames.append(PitchFrame(time_sec=round(t, 4), f0_hz=f0, confidence=0.95))
    return frames


def build_alignment_scenario(scenario: str) -> tuple[list[ScoreTarget], list[dict[str, Any]]]:
    """Create score targets and perturbed performance observations for online alignment tests."""
    pitches = [69, 71, 73, 74, 76, 78, 80, 81, 80, 78, 76, 74]
    targets = [
        ScoreTarget(event_id=f"t{i + 1}", midi=m, onset_beats=float(i), duration_beats=1.0)
        for i, m in enumerate(pitches)
    ]
    obs: list[dict[str, Any]] = []
    t = 0.0
    beat_sec = 0.6  # 100 BPM
    for idx, midi in enumerate(pitches):
        if scenario == "pause" and idx == 4:
            for _ in range(3):
                obs.append({"time_sec": round(t, 3), "midi": None, "expected_idx": 4})
                t += 0.6
        if scenario == "wrong_note" and idx == 5:
            obs.append({"time_sec": round(t, 3), "midi": midi - 2, "expected_idx": idx})
            t += beat_sec
            continue
        step = beat_sec * (1.0 + 0.03 * idx) if scenario == "tempo_drift" else beat_sec
        obs.append({"time_sec": round(t, 3), "midi": midi, "expected_idx": idx})
        t += step
    return targets, obs
