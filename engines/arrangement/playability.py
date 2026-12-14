"""ViolinSense-Arrangement: Playability-Constrained Cross-Instrument Translation.

跨乐器物理可演奏性约束改编引擎（Research Track 02）：
- 支持 Piano <-> Violin <-> Guitar 互转，提供 4 种模式：
  faithful（忠实转换）、beginner（初学者简化）、performance（专业演奏）、ensemble（合奏分声部）
- 显式施加乐器音域约束、最大复音度（小提琴默认单音/双音）、吉他 DP 弦品优化，并返回可演奏性审计报告
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from typing import Literal

from engines.guitar.fingering import optimize_guitar_fingering
from musicir.models import (
    InstrumentKind,
    MusicIRDocument,
    ScoreEvent,
    ScorePart,
    midi_to_pitch_name,
)

ArrangementMode = Literal["faithful", "beginner", "performance", "ensemble"]

INSTRUMENT_CONSTRAINTS: dict[str, dict] = {
    "violin": {"min_midi": 55, "max_midi": 93, "max_polyphony": 2, "midi_program": 40, "clef": "treble"},
    "piano": {"min_midi": 21, "max_midi": 108, "max_polyphony": 10, "midi_program": 0, "clef": "treble"},
    "guitar": {"min_midi": 40, "max_midi": 83, "max_polyphony": 6, "midi_program": 24, "clef": "tab"},
}


@dataclass
class ArrangementReport:
    target_instrument: InstrumentKind
    mode: ArrangementMode
    transposed_notes: int
    polyphony_pruned: int
    playability_score: float  # 0..100 heuristic playability index
    notes: list[str]


def _fold_into_range(midi: int, lo: int, hi: int) -> tuple[int, bool]:
    changed = False
    while midi < lo:
        midi += 12
        changed = True
    while midi > hi:
        midi -= 12
        changed = True
    return max(lo, min(hi, midi)), changed


def arrange_score(
    doc: MusicIRDocument,
    target_instrument: InstrumentKind,
    mode: ArrangementMode = "faithful",
) -> tuple[MusicIRDocument, ArrangementReport]:
    """Translate a MusicIR document into a playability-constrained target instrument arrangement."""
    spec = INSTRUMENT_CONSTRAINTS.get(target_instrument, INSTRUMENT_CONSTRAINTS["violin"])
    lo, hi = spec["min_midi"], spec["max_midi"]
    max_poly = 1 if (target_instrument == "violin" and mode == "beginner") else spec["max_polyphony"]
    if target_instrument == "violin" and mode == "faithful":
        max_poly = 1

    out = deepcopy(doc)
    out.id = f"{doc.id}_{target_instrument}_{mode}"
    out.provenance.source_format = "arranged"
    out.provenance.revisions.append(
        {"action": "arrange", "target_instrument": target_instrument, "mode": mode}
    )

    # Collect all note events across source parts grouped by onset_beats
    all_notes: list[ScoreEvent] = []
    for part in doc.parts:
        for ev in part.events:
            if ev.kind == "note" and ev.midi is not None:
                all_notes.append(deepcopy(ev))

    by_onset: dict[float, list[ScoreEvent]] = {}
    for ev in all_notes:
        by_onset.setdefault(round(ev.onset_beats, 4), []).append(ev)

    transposed_count = 0
    pruned_count = 0
    lead_events: list[ScoreEvent] = []
    accomp_events: list[ScoreEvent] = []

    for onset in sorted(by_onset.keys()):
        chord = sorted(by_onset[onset], key=lambda e: e.midi or 0, reverse=True)
        # Keep top voice(s) up to max_poly; send remaining notes to accompaniment in ensemble mode
        kept = chord[:max_poly]
        dropped = chord[max_poly:]
        pruned_count += len(dropped)

        for idx, ev in enumerate(kept):
            if ev.midi is None:
                continue
            new_midi, changed = _fold_into_range(ev.midi, lo, hi)
            if changed:
                transposed_count += 1
            ev.midi = new_midi
            ev.pitch_name = midi_to_pitch_name(new_midi)
            if mode == "beginner" and ev.duration_beats < 0.5:
                ev.duration_beats = 0.5
            if target_instrument == "violin":
                ev.bowing = "down" if len(lead_events) % 2 == 0 else "up"
            ev.event_id = f"arr_{len(lead_events) + 1}"
            ev.voice = idx + 1
            lead_events.append(ev)

        if mode == "ensemble":
            for ev in dropped:
                if ev.midi is not None:
                    ev.event_id = f"acc_{len(accomp_events) + 1}"
                    accomp_events.append(ev)

    notes_log: list[str] = []
    if target_instrument == "guitar" and lead_events:
        fing = optimize_guitar_fingering([e.midi or 64 for e in lead_events])
        for ev, pos in zip(lead_events, fing.positions):
            ev.string_index = pos.string
            ev.fret = pos.fret
            ev.finger = pos.finger
        notes_log.append(
            f"DP guitar fingering optimized: total_cost={fing.total_cost}, hand_shifts={fing.total_hand_shift}"
        )

    parts = [
        ScorePart(
            part_id="P1",
            name=f"{target_instrument.title()} ({mode})",
            instrument=target_instrument,
            clef=spec["clef"],
            midi_program=spec["midi_program"],
            events=lead_events,
        )
    ]
    if mode == "ensemble" and accomp_events:
        parts.append(
            ScorePart(
                part_id="P2",
                name="Piano Accompaniment",
                instrument="piano",
                clef="bass",
                midi_program=0,
                events=accomp_events,
            )
        )
        notes_log.append(f"Extracted {len(accomp_events)} harmonic accompaniment notes into P2.")

    out.parts = parts
    total_src = max(1, len(all_notes))
    penalty = (transposed_count * 1.5 + pruned_count * 2.0) / total_src * 20.0
    score = round(max(40.0, min(100.0, 100.0 - penalty)), 1)

    return out, ArrangementReport(
        target_instrument=target_instrument,
        mode=mode,
        transposed_notes=transposed_count,
        polyphony_pruned=pruned_count,
        playability_score=score,
        notes=notes_log,
    )
