"""FluidSynth 合成适配器测试(Task 4)。

校验类测试无需库/音色(纯输入校验与换算); 渲染类测试在库+音色齐备的
环境(计算节点)运行, 缺资产时显式 skip 并注明原因 — 不做静默通过。
"""
from __future__ import annotations

import glob
import os
import sys
import wave
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

SF2 = os.path.expanduser("~/violinsense/assets/soundfonts/GeneralUser-GS.sf2")
_LIBS = glob.glob(os.path.expanduser("~/.local/lib*/libfluidsynth.so*"))
RENDER_READY = bool(_LIBS) and os.path.exists(SF2)

from engines.synthesis.fluidsynth_adapter import (  # noqa: E402
    MAX_EVENTS,
    GM_PROGRAMS,
    SynthEvent,
    SynthNote,
    events_from_midi_file,
    events_from_musicir,
    notes_from_piece,
    render_events_to_wav,
    render_to_wav,
)


# ---------------------------------------------------------------------------
# 输入校验(无资产依赖)
# ---------------------------------------------------------------------------

def test_synthnote_validation():
    with pytest.raises(ValueError):
        SynthNote(0, 0, 128, 0.0, 1.0)          # midi 越界
    with pytest.raises(ValueError):
        SynthNote(0, 0, 60, 0.0, 1.0, velocity=0)
    with pytest.raises(ValueError):
        SynthNote(0, 0, 60, 0.0, 0.0)           # 时值非正
    with pytest.raises(ValueError):
        SynthNote(0, 0, 60, -1.0, 1.0)          # 负 onset
    with pytest.raises(ValueError):
        SynthNote(16, 0, 60, 0.0, 1.0)          # 通道越界
    ok = SynthNote(1, 40, 64, 0.5, 1.0, velocity=100)
    assert ok.program == 40 and ok.velocity == 100


def test_notes_from_piece_conversion():
    piece = [(0.0, 60, 1.0), (1.0, 64, 0.5, 1, 40)]
    notes = notes_from_piece(piece, bpm=120.0)
    assert notes[0].track == 0 and notes[0].program == GM_PROGRAMS["piano"]
    assert notes[0].onset_sec == 0.0 and notes[0].dur_sec == pytest.approx(0.5)
    assert notes[1].track == 1 and notes[1].program == 40
    assert notes[1].onset_sec == pytest.approx(0.5)
    notes2 = notes_from_piece([(0.0, 60, 1.0, 2)], program_by_track={2: 24})
    assert notes2[0].program == 24


def test_render_rejects_empty_and_missing_sf2(monkeypatch):
    with pytest.raises(ValueError):
        render_to_wav([])
    monkeypatch.delenv("VIOLINSENSE_SF2", raising=False)
    if not _LIBS:
        pytest.skip("libfluidsynth 未装 — 渲染校验在计算节点跑")
    with pytest.raises((RuntimeError, Exception)):
        render_to_wav([SynthNote(0, 0, 60, 0.0, 0.5)], sf2_path="/nonexistent.sf2")


# ---------------------------------------------------------------------------
# 渲染(需库+音色; 显式 skip 原因)
# ---------------------------------------------------------------------------

@pytest.mark.skipif(not RENDER_READY, reason="需要 libfluidsynth + GeneralUser-GS.sf2")
def test_render_three_instruments_and_ensemble():
    """三乐器单音 + 三声部合奏: WAV 结构/时长/非静音/确定性。"""
    import struct

    melody = notes_from_piece([
        (0.0, 60, 1.0, 0, GM_PROGRAMS["piano"]),
        (1.0, 64, 1.0, 1, GM_PROGRAMS["violin"]),
        (2.0, 67, 1.2, 2, GM_PROGRAMS["guitar"]),
    ], bpm=96.0)
    wav = render_to_wav(melody, sf2_path=SF2)
    with wave.open(io_bytes(wav)) as w:
        assert w.getnchannels() == 2 and w.getsampwidth() == 2
        assert w.getframerate() == 22050
        n = w.getnframes()
        assert 3.0 * 22050 * 0.8 <= n <= 4.5 * 22050
        data = w.readframes(n)
    peak = max(abs(v) for v in struct.unpack(f"<{len(data)//2}h", data))
    assert peak > 500, f"渲染近静音 peak={peak}"

    # 合奏: 钢琴旋律 + 小提琴对声部 + 吉他和弦, 时间重叠必须混音
    ensemble = notes_from_piece([
        (0.0, 60, 1.0, 0, 0), (1.0, 62, 1.0, 0, 0), (2.0, 64, 1.0, 0, 0),
        (0.0, 67, 2.0, 1, 40),
        (0.0, 48, 2.0, 2, 24), (0.0, 52, 2.0, 2, 24), (0.0, 55, 2.0, 2, 24),
    ], bpm=96.0)
    wav2 = render_to_wav(ensemble, sf2_path=SF2)
    assert len(wav2) > 100000

    # 确定性: 同输入同输出(逐字节)
    assert render_to_wav(ensemble, sf2_path=SF2) == wav2


def io_bytes(b):
    import io

    return io.BytesIO(b)


# ---------------------------------------------------------------------------
# P0.3 统一时间轴渲染(事件级语义)
# ---------------------------------------------------------------------------

def _window_rms(wav_bytes: bytes, t0: float, t1: float, sr: int = 22050) -> float:
    import io as _io
    import struct
    import wave

    with wave.open(_io.BytesIO(wav_bytes)) as w:
        n = w.getnframes()
        vals = struct.unpack(f"<{n * 2}h", w.readframes(n))
    a = max(0, int(t0 * sr) * 2)
    b = min(len(vals), int(t1 * sr) * 2)
    seg = vals[a:b]
    return (sum(v * v for v in seg) / len(seg)) ** 0.5 if seg else 0.0


def _single_note_events(onset=0.5, dur=0.5, chan=0, key=60, vel=80):
    return [SynthEvent(onset, "program", chan, value=0),
            SynthEvent(onset, "noteon", chan, key, vel),
            SynthEvent(onset + dur, "noteoff", chan, key)]


@pytest.mark.skipif(not RENDER_READY, reason="需要 libfluidsynth + GeneralUser-GS.sf2")
def test_note_onset_offset_timing():
    """Note On/Off 必须落在事件时刻: 起音前静音, 起音后有声, 离键后衰减。"""
    wav = render_events_to_wav(_single_note_events(0.5, 0.5), sf2_path=SF2,
                               release_sec=1.0)
    before = _window_rms(wav, 0.30, 0.45)
    during = _window_rms(wav, 0.55, 0.90)
    after = _window_rms(wav, 1.60, 1.95)     # 离键 1.1s 后(衰减完成)
    assert before < during * 0.02, f"起音前未静音: {before} vs {during}"
    assert after < during * 0.15, f"离键后未衰减: {after} vs {during}"


@pytest.mark.skipif(not RENDER_READY, reason="需要 libfluidsynth + GeneralUser-GS.sf2")
def test_pedal_sustains_past_noteoff():
    """CC64 踏板按下期间, 离键后能量持续; 对照(无踏板)显著衰减。"""
    base = _single_note_events(0.2, 0.3)
    with_pedal = base + [SynthEvent(0.05, "cc", 0, 64, 127),
                         SynthEvent(1.4, "cc", 0, 64, 0)]
    wav_p = render_events_to_wav(with_pedal, sf2_path=SF2, release_sec=0.8)
    wav_n = render_events_to_wav(base, sf2_path=SF2, release_sec=0.8)
    # 离键 0.75–1.05s 后(踏板仍踩下) — 给自然衰减留足分离度(51398021)
    rp = _window_rms(wav_p, 1.05, 1.35)
    rn = _window_rms(wav_n, 1.05, 1.35)
    assert rp >= rn * 2.0, f"踏板延音不明显: pedal={rp} vs none={rn}"
    r_after = _window_rms(wav_p, 2.0, 2.35)  # 踏板释放并衰减后
    assert r_after < rp * 0.75, "踏板释放后未衰减"


@pytest.mark.skipif(not RENDER_READY, reason="需要 libfluidsynth + GeneralUser-GS.sf2")
def test_velocity_orders_loudness():
    wav_lo = render_events_to_wav(_single_note_events(0.1, 0.6, vel=40),
                                  sf2_path=SF2)
    wav_hi = render_events_to_wav(_single_note_events(0.1, 0.6, vel=110),
                                  sf2_path=SF2)
    assert _window_rms(wav_hi, 0.15, 0.55) >= _window_rms(wav_lo, 0.15, 0.55) * 1.5


@pytest.mark.skipif(not RENDER_READY, reason="需要 libfluidsynth + GeneralUser-GS.sf2")
def test_same_pitch_overlap_retrigger_and_tail():
    """同通道同音高重叠 → retrigger 策略(自动 Note Off), 尾音含于时长。"""
    events = [SynthEvent(0.1, "program", 0, value=0),
              SynthEvent(0.1, "noteon", 0, 64, 90),
              SynthEvent(0.4, "noteon", 0, 64, 90),      # 重叠 → retrigger
              SynthEvent(0.9, "noteoff", 0, 64)]
    wav = render_events_to_wav(events, sf2_path=SF2, release_sec=0.8)
    import io as _io
    import wave

    with wave.open(_io.BytesIO(wav)) as w:
        dur = w.getnframes() / w.getframerate()
    assert 0.9 <= dur <= 1.9, f"时长={dur} (末事件 0.9 + release 0.8)"
    assert _window_rms(wav, 0.2, 0.8) > 50


@pytest.mark.skipif(not RENDER_READY, reason="需要 libfluidsynth + GeneralUser-GS.sf2")
def test_event_limit_and_validation():
    too_many = []
    for i in range(MAX_EVENTS // 2 + 2):
        too_many.append(SynthEvent(float(i) * 0.001, "noteon", 0, 60, 80))
        too_many.append(SynthEvent(float(i) * 0.001 + 0.0005, "noteoff", 0, 60))
    with pytest.raises(ValueError):
        render_events_to_wav(too_many, sf2_path=SF2)
    with pytest.raises(ValueError):
        SynthEvent(0.0, "bogus", 0)
    with pytest.raises(ValueError):
        SynthEvent(-1.0, "noteon", 0, 60, 80)


def test_midi_file_adapter_partitura_asset():
    """官方示例 MIDI(partitura assets)→ 事件适配: 结构合法 + 可渲染非静音。"""
    mid = os.path.expanduser(
        "~/venvs/vsai/lib/python3.12/site-packages/partitura/assets/score_example.mid")
    if not os.path.exists(mid):
        pytest.skip("partitura assets 不在预期路径")
    events = events_from_midi_file(mid)
    assert len(events) > 0 and len(events) % 2 == 0
    assert all(0 <= e.key <= 127 for e in events if e.kind in ("noteon", "noteoff"))
    if RENDER_READY:
        wav = render_events_to_wav(events[:60], sf2_path=SF2, release_sec=0.6)
        # 全窗最大 RMS(乐段起点未必在 0) — 静音则附前 3 事件诊断
        import io as _io
        import struct as _struct
        import wave as _wave

        with _wave.open(_io.BytesIO(wav)) as w:
            n = w.getnframes()
            vals = _struct.unpack(f"<{n * 2}h", w.readframes(n))
        best_rms = 0.0
        for s in range(0, max(1, len(vals) - 4410), 4410):
            seg = vals[s:s + 4410]
            best_rms = max(best_rms,
                           (sum(v * v for v in seg) / len(seg)) ** 0.5)
        noteons = [e for e in events if e.kind == "noteon"][:3]
        from collections import Counter

        hist = Counter((e.kind, e.channel) for e in events)
        assert best_rms > 30, (
            f"渲染近静音 best_rms={best_rms:.2f} "
            f"首3事件={[(round(e.time_sec,2), e.key, e.value) for e in noteons]} "
            f"kind/通道分布={dict(hist)}")


def test_musicir_adapter_duck_typing():
    from types import SimpleNamespace

    ir = SimpleNamespace(
        tempo_bpm=72.0,
        notes=[SimpleNamespace(onset_beats=0.0, midi=60, duration_beats=2.0),
               SimpleNamespace(onset_beats=2.0, midi=64, duration_beats=1.0,
                               track=1, program=40, velocity=70)],
    )
    events = events_from_musicir(ir)
    assert len(events) == 6
    by_kind = [e for e in events if e.kind == "noteon"]
    assert by_kind[0].time_sec == 0.0                      # 0 拍 @72BPM
    assert by_kind[1].time_sec == pytest.approx(2.0 * 60 / 72)
    assert by_kind[1].channel == 1 and by_kind[1].value == 70
    with pytest.raises(ValueError):
        events_from_musicir(SimpleNamespace(notes=[]))
