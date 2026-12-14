"""评价协议回归测试(P0 修复锁定): MIDI→Hz 单位、容差语义、MIDI 0 合法性。

这些测试锁定 mir_eval 调用契约 — 上一版直接传 MIDI 编号导致半音被误判
同一音符(60Hz 与 61Hz 仅差 28.6 cents), 全部指标作废。协议错误不允许再犯。
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from engines.transcribe.metrics import dual_protocol_scores, midi_to_hz  # noqa: E402


def _events(pitches, onset=0.0, dur=1.0):
    return [{"pitch_midi": p, "onset_sec": onset, "offset_sec": onset + dur}
            for p in pitches]


def test_midi_to_hz_reference_pitches():
    assert math.isclose(midi_to_hz(69), 440.0, rel_tol=1e-9)
    assert math.isclose(midi_to_hz(60), 261.6256, rel_tol=1e-4)   # C4
    assert math.isclose(midi_to_hz(61), 277.1826, rel_tol=1e-4)   # C#4
    assert midi_to_hz(0) > 0                                      # MIDI 0 → 8.18 Hz, 合法


def test_same_midi_matches_perfect_f1():
    ref = _events([60, 64, 67])
    res = dual_protocol_scores(ref, _events([60, 64, 67]))
    assert res["onset_f1"] == 1.0
    assert res["onset_offset_f1"] == 1.0
    assert (res["tp"], res["fp"], res["fn"]) == (3, 0, 0)


def test_adjacent_semitone_is_not_a_match():
    """半音差 = 100 cents > 50 cents 容差 — 不得匹配(MIDI 域直接比对的致命伤)。"""
    ref = _events([60])
    res = dual_protocol_scores(ref, _events([61]))
    assert res["tp"] == 0 and res["fp"] == 1 and res["fn"] == 1
    assert res["onset_f1"] == 0.0


def test_octave_error_is_not_a_match():
    ref = _events([60])
    res = dual_protocol_scores(ref, _events([72]))
    assert res["tp"] == 0


def test_midi_zero_is_legal():
    """MIDI 0 的 Hz=8.18 恒正 — 不得因'非正音高过滤'被丢弃。"""
    ref = _events([0])
    res = dual_protocol_scores(ref, _events([0]))
    assert res["onset_f1"] == 1.0 and res["tp"] == 1


def test_empty_prediction_returns_zeroed_fields():
    ref = _events([60, 64])
    res = dual_protocol_scores(ref, [])
    assert res["onset_f1"] == 0.0 and res["onset_offset_f1"] == 0.0
    assert (res["tp"], res["fp"], res["fn"]) == (0, 0, 2)


def test_perfect_prediction_on_staggered_onsets():
    """琶音式错开起音 — 事件级 GT 与预测完全一致时 F1 必须= 1(上一版
    琶音 GT 全部起音 0 秒, 完美预测也被判失败)。"""
    ref = [{"pitch_midi": 60, "onset_sec": 0.0, "offset_sec": 0.5},
           {"pitch_midi": 64, "onset_sec": 0.4, "offset_sec": 0.9},
           {"pitch_midi": 67, "onset_sec": 0.8, "offset_sec": 1.3}]
    res = dual_protocol_scores(ref, ref)
    assert res["onset_f1"] == 1.0 and res["onset_offset_f1"] == 1.0


def test_onset_tolerance_window():
    """±40ms 在 50ms 容差内; ±80ms 超出。"""
    ref = [{"pitch_midi": 69, "onset_sec": 1.0, "offset_sec": 2.0}]
    near = [{"pitch_midi": 69, "onset_sec": 1.04, "offset_sec": 2.0}]
    far = [{"pitch_midi": 69, "onset_sec": 1.08, "offset_sec": 2.0}]
    assert dual_protocol_scores(ref, near)["onset_f1"] == 1.0
    assert dual_protocol_scores(ref, far)["onset_f1"] == 0.0
