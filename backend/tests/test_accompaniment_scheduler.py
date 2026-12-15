"""AdaptiveScheduler 确定性测试(V0.5-D Task 2)。

锁定: committed-only 驱动(假设位置不得影响调度)/ HOLD 冻结新音但
放行 Off / epoch 取消+清声部 / On-Off 配对 / 停止零残留 / 原点重建立。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from engines.accompaniment.scheduler import (
    AccompanimentNote,
    AdaptiveScheduler,
)


def _notes():
    return [AccompanimentNote(0.0, 60, 1.0, 0, 0, 80),
            AccompanimentNote(1.0, 64, 1.0, 0, 0, 80),
            AccompanimentNote(2.0, 67, 2.0, 0, 0, 80)]


def _feed(sched, steps):
    """steps: (now_sec, committed_beats, tempo, epoch, pending, align_state)"""
    out = []
    for now, cb, tempo, ep, pend, st in steps:
        out += sched.on_follow(cb, tempo, ep, pend, st, now)
    return out


def test_follow_schedules_committed_only():
    """假设位置故意给错值 — 调度只随 committed 走(评审硬性规则)。"""
    s = AdaptiveScheduler(_notes())
    steps = [(0.0, 0.0, 1.0, 0, False, "tracking"),
             (0.5, 0.5, 1.0, 0, False, "tracking"),
             (1.0, 1.0, 1.0, 0, False, "tracking"),
             (1.5, 1.5, 1.0, 0, False, "tracking"),
             (2.0, 2.0, 1.0, 0, False, "tracking")]
    ev = _feed(s, steps)
    ons = [e for e in ev if e.kind == "noteon"]
    offs = [e for e in ev if e.kind == "noteoff"]
    assert len(ons) == 3
    assert {o.note_id for o in offs} == {o.note_id for o in ons}
    assert ons[0].when_sec == 0.0 and ons[1].when_sec == 1.0
    assert ons[2].when_sec == 1.5          # beat 2 在 committed 1.5 时已到期


def test_hold_freezes_new_ons_but_allows_offs():
    s = AdaptiveScheduler(_notes())
    ev = _feed(s, [(0.0, 0.0, 1.0, 0, False, "tracking"),
                   (0.4, 0.4, 1.0, 0, True, "relocalizing"),
                   (2.0, 0.4, 1.0, 0, True, "relocalizing")])
    ons = [e for e in ev if e.kind == "noteon"]
    offs = [e for e in ev if e.kind == "noteoff"]
    assert len(ons) == 1                   # HOLD 不启新音
    assert len(offs) == 1                  # 已发声音符自然收尾
    assert offs[0].note_id == ons[0].note_id


def test_epoch_cancel_releases_and_reschedules():
    """epoch 跳变: alloff 清声部 + 过去音符跳过 + 新原点起调度。"""
    notes = _notes() + [AccompanimentNote(6.0, 72, 1.0, 0, 0, 80),
                        AccompanimentNote(7.0, 74, 1.0, 0, 0, 80)]
    s = AdaptiveScheduler(notes)
    ev = _feed(s, [(0.0, 0.0, 1.0, 0, False, "tracking"),
                   (0.3, 0.3, 1.0, 0, False, "tracking"),
                   (0.6, 6.0, 1.0, 1, False, "tracking")])
    kinds = [e.kind for e in ev]
    assert "alloff" in kinds
    # 新原点(beat 6)下: 过去音符(0,1,2)跳过; beat 6 到期立即发声
    ons1 = [e for e in ev if e.kind == "noteon" and e.epoch == 1]
    assert len(ons1) == 1 and ons1[0].key == 72
    ev2 = _feed(s, [(2.0, 6.0, 1.0, 1, False, "tracking")])
    ons2 = [e for e in ev2 if e.kind == "noteon" and e.key == 74]
    offs2 = [e for e in ev2 if e.kind == "noteoff" and e.key == 72]
    assert len(ons2) == 1 and len(offs2) == 1


def test_pause_and_stop_zero_residual():
    s = AdaptiveScheduler(_notes())
    _feed(s, [(0.0, 0.0, 1.0, 0, False, "tracking")])
    ev = s.pause(0.2)
    assert any(e.kind == "alloff" for e in ev)
    ev2 = s.stop(0.3)
    assert any(e.kind == "alloff" for e in ev2)
    assert s.state == "STOP"
    tail = _feed(s, [(1.0, 0.0, 1.0, 0, False, "tracking")])
    assert all(e.kind != "noteon" for e in tail)


def test_scheduler_input_validation():
    with pytest.raises(ValueError):
        AdaptiveScheduler([])
    with pytest.raises(ValueError):
        AdaptiveScheduler([AccompanimentNote(0.0, 200, 1.0)])
    with pytest.raises(ValueError):
        AdaptiveScheduler([AccompanimentNote(0.0, 60, 0.0)])


def test_deterministic_replay():
    """同观测序列 → 同事件序列(可重放, 评审要求)。"""
    def run():
        s = AdaptiveScheduler(_notes())
        return _feed(s, [(0.0, 0.0, 1.0, 0, False, "tracking"),
                         (0.5, 0.5, 1.0, 0, False, "tracking"),
                         (1.0, 1.0, 1.0, 0, False, "tracking"),
                         (2.0, 2.0, 1.0, 0, False, "tracking")])
    a = [(e.kind, e.chan, e.key, e.when_sec, e.note_id) for e in run()]
    b = [(e.kind, e.chan, e.key, e.when_sec, e.note_id) for e in run()]
    assert a == b
