"""ViolinSense-Fingering: Playability-Constrained Guitar Fingering Optimizer (V0.4).

EN: Implements Viterbi Dynamic Programming string/fret optimization with:
  - Custom tunings (Standard EADGBE, Drop D, DADGAD, Open G) & Capo support (0..12)
  - Explicit boundary checks and infeasible-pitch detection (never silently hallucinates impossible frets)
  - Greedy lowest-fret baseline for reproducible ablation comparisons
  - Complexity: O(N * K^2) where N = notes and K <= 6 strings per note.
ZH: 吉他物理可演奏性 Viterbi 动态规划指法优化引擎（支持多调弦、变调夹、不可行解检测与贪心基线对比）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

TUNINGS: dict[str, list[int]] = {
    "standard": [64, 59, 55, 50, 45, 40],  # E4 B3 G3 D3 A2 E2 (Strings 1..6)
    "drop_d": [64, 59, 55, 50, 45, 38],
    "dadgad": [62, 57, 55, 50, 45, 38],
    "open_g": [62, 59, 55, 50, 43, 38],
}

STANDARD_TUNING = TUNINGS["standard"]


@dataclass
class FretPosition:
    string: int  # 1..6 (1 = highest string)
    fret: int  # relative to capo (0 = open/capo bar)
    finger: int  # 0 = open, 1..4 = index..pinky
    midi: int = 0
    playable: bool = True


@dataclass
class FingeringResult:
    positions: list[FretPosition]
    total_cost: float
    total_hand_shift: int
    playability_score: float = 100.0
    infeasible_indices: list[int] = field(default_factory=list)
    tuning_name: str = "standard"
    capo: int = 0
    method: str = "viterbi_dp"


def _effective_tuning(tuning_name: str = "standard", capo: int = 0) -> list[int]:
    base = TUNINGS.get(tuning_name, STANDARD_TUNING)
    safe_capo = max(0, min(12, int(capo)))
    return [m + safe_capo for m in base]


def candidate_positions(
    midi: int,
    max_fret: int = 19,
    tuning_name: str = "standard",
    capo: int = 0,
) -> list[FretPosition]:
    """Return all physically playable (string, fret) pairs for a MIDI note under tuning + capo."""
    eff = _effective_tuning(tuning_name, capo)
    eff_max = max(1, max_fret - max(0, capo))
    out: list[FretPosition] = []
    for idx, open_midi in enumerate(eff):
        fret = midi - open_midi
        if 0 <= fret <= eff_max:
            finger = 0 if fret == 0 else ((fret - 1) % 4) + 1
            out.append(FretPosition(string=idx + 1, fret=fret, finger=finger, midi=midi, playable=True))
    return out


def _unary_cost(pos: FretPosition) -> float:
    if not pos.playable:
        return 25.0
    if pos.fret == 0:
        return 0.1
    high_penalty = 1.8 if pos.fret > 12 else 0.0
    return 0.35 * pos.fret + high_penalty


def _transition_cost(prev: FretPosition, curr: FretPosition) -> float:
    if not prev.playable or not curr.playable:
        return 10.0
    fret_jump = 0.4 if (prev.fret == 0 or curr.fret == 0) else abs(curr.fret - prev.fret) * 1.15
    string_jump = abs(curr.string - prev.string) * 0.65
    stretch_penalty = 4.0 if (prev.fret > 0 and curr.fret > 0 and abs(curr.fret - prev.fret) > 4) else 0.0
    return fret_jump + string_jump + stretch_penalty


def optimize_guitar_fingering(
    midi_notes: list[int],
    max_fret: int = 19,
    tuning_name: str = "standard",
    capo: int = 0,
) -> FingeringResult:
    """Global Viterbi DP guitar string/fret assignment minimizing biomechanical hand cost."""
    if not midi_notes:
        return FingeringResult([], 0.0, 0, 100.0, [], tuning_name, capo, "viterbi_dp")

    infeasible: list[int] = []
    layers: list[list[FretPosition]] = []
    for idx, midi in enumerate(midi_notes):
        cands = candidate_positions(midi, max_fret=max_fret, tuning_name=tuning_name, capo=capo)
        if not cands:
            infeasible.append(idx)
            # Mark explicitly unplayable rather than silently shifting pitch
            cands = [FretPosition(string=1, fret=-1, finger=0, midi=midi, playable=False)]
        layers.append(cands)

    dp: list[list[float]] = [[_unary_cost(p) for p in layers[0]]]
    back: list[list[int]] = [[-1 for _ in layers[0]]]

    for t in range(1, len(layers)):
        cur_cost: list[float] = []
        cur_back: list[int] = []
        for curr_pos in layers[t]:
            best_c = float("inf")
            best_i = 0
            u_cost = _unary_cost(curr_pos)
            for i, prev_pos in enumerate(layers[t - 1]):
                c = dp[t - 1][i] + _transition_cost(prev_pos, curr_pos) + u_cost
                if c < best_c:
                    best_c = c
                    best_i = i
            cur_cost.append(best_c)
            cur_back.append(best_i)
        dp.append(cur_cost)
        back.append(cur_back)

    last_row = dp[-1]
    best_last = min(range(len(last_row)), key=lambda j: last_row[j])
    total_cost = round(last_row[best_last], 2)

    path: list[FretPosition] = []
    cur_idx = best_last
    for t in range(len(layers) - 1, -1, -1):
        path.append(layers[t][cur_idx])
        cur_idx = back[t][cur_idx]
    path.reverse()

    shifts = sum(
        abs(path[i].fret - path[i - 1].fret)
        for i in range(1, len(path))
        if path[i].playable and path[i - 1].playable and path[i].fret > 0 and path[i - 1].fret > 0
    )

    infeasible_penalty = len(infeasible) * 18.0
    avg_step_cost = total_cost / max(1, len(midi_notes))
    score = round(max(0.0, min(100.0, 100.0 - avg_step_cost * 5.0 - infeasible_penalty)), 1)

    return FingeringResult(
        positions=path,
        total_cost=total_cost,
        total_hand_shift=shifts,
        playability_score=score,
        infeasible_indices=infeasible,
        tuning_name=tuning_name,
        capo=capo,
        method="viterbi_dp",
    )


def greedy_guitar_fingering(
    midi_notes: list[int],
    max_fret: int = 19,
    tuning_name: str = "standard",
    capo: int = 0,
) -> FingeringResult:
    """Local lowest-fret greedy baseline for quantitative DP ablation."""
    if not midi_notes:
        return FingeringResult([], 0.0, 0, 100.0, [], tuning_name, capo, "greedy_baseline")

    positions: list[FretPosition] = []
    infeasible: list[int] = []
    total_cost = 0.0
    shifts = 0

    for idx, midi in enumerate(midi_notes):
        cands = candidate_positions(midi, max_fret=max_fret, tuning_name=tuning_name, capo=capo)
        if not cands:
            infeasible.append(idx)
            chosen = FretPosition(string=1, fret=-1, finger=0, midi=midi, playable=False)
        else:
            cands.sort(key=lambda p: (p.fret, p.string))
            chosen = cands[0]
        total_cost += _unary_cost(chosen)
        if idx > 0:
            total_cost += _transition_cost(positions[-1], chosen)
            if chosen.playable and positions[-1].playable and chosen.fret > 0 and positions[-1].fret > 0:
                shifts += abs(chosen.fret - positions[-1].fret)
        positions.append(chosen)

    avg_step_cost = total_cost / max(1, len(midi_notes))
    score = round(max(0.0, min(100.0, 100.0 - avg_step_cost * 5.0 - len(infeasible) * 18.0)), 1)
    return FingeringResult(
        positions=positions,
        total_cost=round(total_cost, 2),
        total_hand_shift=shifts,
        playability_score=score,
        infeasible_indices=infeasible,
        tuning_name=tuning_name,
        capo=capo,
        method="greedy_baseline",
    )
