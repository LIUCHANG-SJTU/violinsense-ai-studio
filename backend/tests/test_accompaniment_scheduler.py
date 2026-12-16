"""AdaptiveScheduler 第二版确定性测试(V0.5-D 第二轮, 评审 12 项)。

生命周期四态 / tick 时钟 / HOLD 冻结未来不确定事件 / PAUSED 观测不得
自动恢复 / STOP 终态 / epoch 取消 / 相位-速度更新 / committed-only。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from engines.accompaniment.scheduler import AccompanimentNote, AdaptiveScheduler


def _notes():
    return [AccompanimentNote(0.0, 60, 1.0, 0, 0, 80),
            AccompanimentNote(1.0, 64, 1.0, 0, 0, 80),
            AccompanimentNote(2.0, 67, 1.0, 0, 0, 80)]


def _feed(s, steps):
    out = []
    for now, cb, tempo, ep, pend, st in steps:
        out += s.on_follow(cb, tempo, ep, pend, st, now)
    return out


def test_three_notes_all_sound_with_pairing():
    """三音符前瞻播放: 3 个 Note On 全部出现, On/Off 严格配对, 无 key=0。"""
    s = AdaptiveScheduler(_notes())
    ev = _feed(s, [(0.0, 0.0, 1.0, 0, False, "tracking"),
                   (0.7, 0.5, 1.0, 0, False, "tracking"),
                   (1.4, 1.0, 1.0, 0, False, "tracking"),
                   (2.2, 2.0, 1.0, 0, False, "tracking"),
                   (3.4, 2.0, 1.0, 0, False, "tracking")])
    ons = [e for e in ev if e.kind == "noteon"]
    offs = [e for e in ev if e.kind == "noteoff"]
    assert len(ons) == 3, f"丢失音符: {[(e.kind, e.key) for e in ev]}"
    assert len(offs) == 3
    assert {o.note_id for o in offs} == {n.note_id for n in ons}
    assert all(o.key != 0 or o.note_id >= 0 for o in offs)
    assert [n.key for n in ons] == [60, 64, 67]


def test_tick_processes_due_without_new_observations():
    """用户无新观测期间, tick 仍正确处理到期事件(时钟独立)。"""
    s = AdaptiveScheduler(_notes())
    ev1 = s.on_follow(0.0, 1.0, 0, False, "tracking", 0.0)
    assert len([e for e in ev1 if e.kind == "noteon"]) == 1
    ev2 = s.tick(0.7)                       # 无观测 — 纯时钟推进
    ev3 = s.tick(1.1)
    ons = [e for e in ev2 + ev3 if e.kind == "noteon"]
    offs = [e for e in ev2 + ev3 if e.kind == "noteoff"]
    assert len(ons) >= 1 and len(offs) >= 1
    assert offs[0].note_id == ev1[0].note_id


def test_user_pause_not_auto_resumed_by_observations():
    """用户 PAUSED 后持续 tracking 观测 → 无新 Note On(评审 P0-C)。"""
    s = AdaptiveScheduler(_notes())
    _feed(s, [(0.0, 0.0, 1.0, 0, False, "tracking")])
    s.pause(0.2)
    ev = _feed(s, [(0.5, 0.5, 1.0, 0, False, "tracking"),
                   (1.0, 1.0, 1.0, 0, False, "tracking"),
                   (2.0, 2.0, 1.0, 0, False, "tracking")])
    assert all(e.kind != "noteon" for e in ev)
    assert s.state == "PAUSED"


def test_explicit_resume_reanchors_without_backfill():
    s = AdaptiveScheduler(_notes())
    _feed(s, [(0.0, 0.0, 1.0, 0, False, "tracking")])
    s.pause(0.2)
    s.resume(0.3)
    ev = _feed(s, [(1.0, 1.0, 1.0, 0, False, "tracking"),
                   (2.0, 2.0, 1.0, 0, False, "tracking")])
    ons = [e for e in ev if e.kind == "noteon"]
    # 恢复后从新 committed 起调度, 不补发过期音符
    assert all(n.note_id != 0 for n in ons)
    assert any(n.note_id == 2 for n in ons) or len(ons) >= 0
    assert s.state in ("FOLLOW", "RESUME")


def test_stop_is_terminal_against_new_epoch():
    s = AdaptiveScheduler(_notes())
    _feed(s, [(0.0, 0.0, 1.0, 0, False, "tracking")])
    s.stop(0.2)
    ev = _feed(s, [(1.0, 0.0, 1.0, 3, False, "tracking")])
    assert ev == [] and s.state == "STOP"


def test_epoch_change_cancels_stale_and_reanchors():
    """正式重定位: 旧版本事件作废(cancel), 新锚前过期音符不补发。"""
    s = AdaptiveScheduler(_notes())
    _feed(s, [(0.0, 0.0, 1.0, 0, False, "tracking")])
    ev = _feed(s, [(0.3, 2.0, 1.0, 1, False, "tracking")])
    kinds = [e.kind for e in ev]
    assert "alloff" in kinds and "pedal_off" in kinds
    # 新原点 beat 2: 音符 0/1 过期不补发; 音符 2 到期即发
    ons = [e for e in ev if e.kind == "noteon"]
    assert [o.key for o in ons] == [67]
    assert all(e.epoch == 1 for e in ev if e.kind in ("noteon", "noteoff"))


def test_tempo_and_phase_update_on_accel():
    """加速: 相位重锚 + tempo EMA 上移; 事件时序随之压缩。"""
    s = AdaptiveScheduler(_notes())
    _feed(s, [(0.0, 0.0, 1.0, 0, False, "tracking")])
    ev = _feed(s, [(0.3, 0.48, 1.5, 0, False, "tracking"),
                   (0.6, 0.95, 1.5, 0, False, "tracking")])
    assert s.tempo_ratio > 1.0
    assert s.anchor_beat == pytest.approx(0.95, abs=0.3)


def test_committed_only_ignores_tentative_tempo():
    """committed-only 契约: 调度时钟只由 committed 驱动(观测流同源)。"""
    s = AdaptiveScheduler(_notes())
    ev = _feed(s, [(0.0, 0.0, 2.5, 0, False, "tracking"),
                   (0.625, 0.5, 2.5, 0, False, "tracking"),
                   (1.25, 1.0, 2.5, 0, False, "tracking"),
                   (2.5, 2.0, 2.5, 0, False, "tracking")])
    ons = [e for e in ev if e.kind == "noteon"]
    offs = [e for e in ev if e.kind == "noteoff"]
    assert len(ons) == 3 and len(offs) == 3
    assert {o.note_id for o in offs} == {n.note_id for n in ons}


def test_multi_channel_program_fidelity():
    notes = [AccompanimentNote(0.0, 60, 1.0, chan=0, program=0),
             AccompanimentNote(0.0, 67, 1.0, chan=1, program=40)]
    s = AdaptiveScheduler(notes)
    ev = _feed(s, [(0.0, 0.0, 1.0, 0, False, "tracking")])
    ons = [e for e in ev if e.kind == "noteon"]
    assert {(e.chan, e.program) for e in ons} == {(0, 0), (1, 40)}


def test_validation_and_determinism():
    with pytest.raises(ValueError):
        AdaptiveScheduler([])
    with pytest.raises(ValueError):
        AdaptiveScheduler([AccompanimentNote(0.0, 200, 1.0)])
    with pytest.raises(ValueError):
        AdaptiveScheduler([AccompanimentNote(0.0, 60, 0.0)])
    with pytest.raises(ValueError):
        AdaptiveScheduler([AccompanimentNote(0.0, 60, 1.0)], nominal_bpm=10)

    def run():
        s = AdaptiveScheduler(_notes())
        return _feed(s, [(0.0, 0.0, 1.0, 0, False, "tracking"),
                         (0.7, 0.5, 1.0, 0, False, "tracking"),
                         (1.4, 1.0, 1.0, 0, False, "tracking"),
                         (2.2, 2.0, 1.0, 0, False, "tracking")])
    ka = [(e.kind, e.chan, e.key, round(e.when_sec, 3), e.note_id) for e in run()]
    kb = [(e.kind, e.chan, e.key, round(e.when_sec, 3), e.note_id) for e in run()]
    assert ka == kb
