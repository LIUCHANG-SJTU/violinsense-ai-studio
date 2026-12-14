"""ViolinSense-Align: Causal Real-Time Score Follower with Uncertainty Safety Pause (V0.4).

EN: Causal state-space score follower tracking s_t = (score_index, tempo_ratio, beat_phase, state, uncertainty).
Supports tempo drift, pauses, wrong notes, skipped notes, repeat jumps, and safety pause when consecutive
mismatches push alignment uncertainty past threshold.
ZH: 因果实时乐谱跟随引擎：估计乐谱位置、速度倍率、节拍相位与不确定度，支持错音、漏音、停顿、重复恢复及高不确定度安全暂停。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Optional

FollowerState = Literal["tracking", "paused", "wrong_note", "recovered", "safety_pause", "finished"]


@dataclass
class ScoreTarget:
    event_id: str
    midi: int
    onset_beats: float
    duration_beats: float


@dataclass
class AlignmentStep:
    obs_time_sec: float
    obs_midi: Optional[int]
    score_index: int
    score_beats: float
    beat_phase: float  # 0.0..1.0 within current beat
    tempo_ratio: float
    state: FollowerState
    confidence: float
    uncertainty: float  # 0.0 (certain) .. 1.0 (lost)


class CausalScoreFollower:
    """Causal online score follower with pause, wrong-note, repeat recovery, and uncertainty safety pause."""

    def __init__(
        self,
        targets: list[ScoreTarget],
        nominal_bpm: float = 96.0,
        lookahead: int = 4,
        lookback: int = 3,
        pause_threshold_sec: float = 1.4,
        safety_pause_wrong_limit: int = 3,
    ) -> None:
        self.targets = targets
        self.nominal_bpm = max(20.0, nominal_bpm)
        self.lookahead = lookahead
        self.lookback = lookback
        self.pause_threshold_sec = pause_threshold_sec
        self.safety_pause_wrong_limit = max(2, safety_pause_wrong_limit)

        self.cursor: int = 0
        self.tempo_ratio: float = 1.0
        self.last_match_time: Optional[float] = None
        self.last_obs_time: Optional[float] = None
        self.consecutive_wrong: int = 0

    def step(self, obs_time_sec: float, obs_midi: Optional[int]) -> AlignmentStep:
        """Process one causal observation (MIDI integer or None for silence/pause)."""
        if not self.targets:
            return AlignmentStep(obs_time_sec, obs_midi, 0, 0.0, 0.0, 1.0, "finished", 0.0, 1.0)

        if self.cursor >= len(self.targets):
            last = self.targets[-1]
            return AlignmentStep(
                obs_time_sec, obs_midi, len(self.targets) - 1, last.onset_beats, 0.0, self.tempo_ratio, "finished", 1.0, 0.0
            )

        # Silence / hesitation -> pause and hold cursor
        if obs_midi is None:
            gap = (obs_time_sec - self.last_match_time) if self.last_match_time is not None else 0.0
            state: FollowerState = "paused" if gap >= self.pause_threshold_sec else "tracking"
            t = self.targets[self.cursor]
            self.last_obs_time = obs_time_sec
            unc = min(0.85, round(gap / max(1.0, self.pause_threshold_sec * 3.0), 3))
            return AlignmentStep(
                obs_time_sec, None, self.cursor, t.onset_beats, round(t.onset_beats % 1.0, 3), self.tempo_ratio, state, round(1.0 - unc, 3), unc
            )

        # Forward causal window [cursor .. cursor + lookahead]
        best_idx: Optional[int] = None
        best_cost = float("inf")
        hi = min(len(self.targets), self.cursor + self.lookahead + 1)
        for idx in range(self.cursor, hi):
            pitch_err = abs(self.targets[idx].midi - obs_midi)
            step_jump = idx - self.cursor
            if pitch_err == 0:
                cost = 0.25 * step_jump
            elif pitch_err == 12:
                cost = 1.5 + 0.5 * step_jump
            else:
                continue
            if cost < best_cost:
                best_cost = cost
                best_idx = idx

        # Backward repeat recovery if misaligned
        recovered = False
        if best_idx is None and self.consecutive_wrong >= 1:
            lo = max(0, self.cursor - self.lookback)
            for idx in range(lo, self.cursor):
                if self.targets[idx].midi == obs_midi:
                    best_idx = idx
                    recovered = True
                    break

        if best_idx is None:
            self.consecutive_wrong += 1
            cur_t = self.targets[self.cursor]
            self.last_obs_time = obs_time_sec
            unc = min(1.0, round(0.35 + 0.22 * self.consecutive_wrong, 3))
            state_out: FollowerState = (
                "safety_pause" if self.consecutive_wrong >= self.safety_pause_wrong_limit else "wrong_note"
            )
            return AlignmentStep(
                obs_time_sec,
                obs_midi,
                self.cursor,
                cur_t.onset_beats,
                round(cur_t.onset_beats % 1.0, 3),
                self.tempo_ratio,
                state_out,
                round(max(0.05, 1.0 - unc), 3),
                unc,
            )

        # Update local tempo ratio via EMA
        if self.last_match_time is not None and best_idx > self.cursor:
            dt_obs = max(0.05, obs_time_sec - self.last_match_time)
            d_beats = max(0.25, self.targets[best_idx].onset_beats - self.targets[self.cursor].onset_beats)
            expected_dt = d_beats * (60.0 / self.nominal_bpm)
            inst_ratio = max(0.45, min(1.85, expected_dt / dt_obs))
            self.tempo_ratio = round(0.7 * self.tempo_ratio + 0.3 * inst_ratio, 3)

        self.cursor = best_idx
        self.last_match_time = obs_time_sec
        self.last_obs_time = obs_time_sec
        self.consecutive_wrong = 0
        matched = self.targets[self.cursor]
        out_state: FollowerState = "recovered" if recovered else "tracking"
        report_idx = self.cursor
        if self.cursor + 1 < len(self.targets):
            self.cursor += 1
        conf = 0.95 if not recovered else 0.8
        return AlignmentStep(
            obs_time_sec=round(obs_time_sec, 4),
            obs_midi=obs_midi,
            score_index=report_idx,
            score_beats=matched.onset_beats,
            beat_phase=round(matched.onset_beats % 1.0, 3),
            tempo_ratio=self.tempo_ratio,
            state=out_state,
            confidence=conf,
            uncertainty=round(1.0 - conf, 3),
        )
