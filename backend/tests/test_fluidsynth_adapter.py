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


# ---------------------------------------------------------------------------
# P0-A 帧单位时钟(旧 2× 压缩时钟必败的回归) + 输入校验
# ---------------------------------------------------------------------------

@pytest.mark.skipif(not RENDER_READY, reason="需要 libfluidsynth + GeneralUser-GS.sf2")
def test_frame_clock_sequential_notes_exact_gap():
    """两连音同音高(0.5-0.7 与 1.2-1.4): 间隙(1.0-1.15)必须静音,
    第二音起点(1.25-1.35)必须有声 — 旧交错单位时钟会把内容 2× 压缩,
    间隙被污染(评审 P0-A 回归)。"""
    events = [SynthEvent(0.5, "program", 0, value=0),
              SynthEvent(0.5, "noteon", 0, 60, 90),
              SynthEvent(0.7, "noteoff", 0, 60),
              SynthEvent(1.2, "noteon", 0, 60, 90),
              SynthEvent(1.4, "noteoff", 0, 60)]
    wav = render_events_to_wav(events, sf2_path=SF2, release_sec=0.5)
    gap = _window_rms(wav, 1.00, 1.14)
    second = _window_rms(wav, 1.25, 1.38)
    first = _window_rms(wav, 0.52, 0.68)
    assert gap < first * 0.05, f"间隙泄漏 gap={gap} vs first={first}(时钟 2× 压缩?)"
    assert second >= first * 0.3, f"第二音缺失 second={second} vs first={first}"
    import io as _io
    import wave as _wave

    with _wave.open(_io.BytesIO(wav)) as w:
        dur = w.getnframes() / w.getframerate()
    # 末事件 1.4s + release 0.5s — 帧单位下时长精确
    assert 1.38 <= dur <= 1.98, f"时长={dur}"


def test_render_input_validation():
    notes = [SynthNote(0, 0, 60, 0.0, 0.5)] if RENDER_READY else []
    with pytest.raises(ValueError):
        render_events_to_wav([], sf2_path=SF2)
    if not RENDER_READY:
        return
    with pytest.raises(ValueError):
        render_events_to_wav([SynthEvent(0.0, "noteon", 0, 60, 80)],
                             sample_rate=4000, sf2_path=SF2)
    with pytest.raises(ValueError):
        render_events_to_wav([SynthEvent(0.0, "noteon", 0, 60, 80)],
                             gain=1.5, sf2_path=SF2)
    with pytest.raises(ValueError):
        render_events_to_wav([SynthEvent(0.0, "noteon", 0, 60, 80)],
                             release_sec=9.0, sf2_path=SF2)


# ---------------------------------------------------------------------------
# P0-B SMF 解析 fixture(纯解析, 无需库)
# ---------------------------------------------------------------------------

def _vlq(n: int) -> bytes:
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.insert(0, 0x80 | (n & 0x7F))
        n >>= 7
    return bytes(out)


def _track(body: bytes) -> bytes:
    return b"MTrk" + len(body).to_bytes(4, "big") + body


def _smf(fmt: int, division: int, tracks: list[bytes]) -> bytes:
    return (b"MThd" + (6).to_bytes(4, "big") + fmt.to_bytes(2, "big")
            + len(tracks).to_bytes(2, "big") + division.to_bytes(2, "big")
            + b"".join(tracks))


def _noteon_ev(delta: int, chan: int, key: int, vel: int) -> bytes:
    return _vlq(delta) + bytes([0x90 | chan, key, vel])


def _noteoff_ev(delta: int, chan: int, key: int) -> bytes:
    return _vlq(delta) + bytes([0x80 | chan, key, 0])


def _tempo_ev(delta: int, us: int) -> bytes:
    return _vlq(delta) + bytes([0xFF, 0x51, 0x03,
                                (us >> 16) & 0xFF, (us >> 8) & 0xFF, us & 0xFF])


def test_smf_track_longer_than_255_bytes():
    """Track chunk >255B: 旧 _u32 重复读 d[p] → 长度错(评审 P0-B 回归)。"""
    body = b""
    for i in range(200):                     # 200 对 × ~4-5B ≈ 900B
        body += _noteon_ev(0 if i else 0, 0, 60 + (i % 5), 80)
        body += _noteoff_ev(10, 0, 60 + (i % 5))
    assert len(body) > 255
    events = events_from_midi_file_bytes(_smf(0, 480, [_track(body)]))
    noteons = [e for e in events if e.kind == "noteon"]
    assert len(noteons) == 200


def test_smf_multi_tempo_map_exact():
    """PPQN=480: 前 480 tick @120BPM(0.5s), 后 480 @60BPM(1.0s) —
    第二整拍(tick 960)必须落在 1.5s(评审 tempo map 回归)。"""
    body = (_tempo_ev(0, 500000)
            + _noteon_ev(0, 0, 60, 80)
            + _tempo_ev(480, 1000000)        # tick 480 → 60BPM
            + _noteoff_ev(0, 0, 60)
            + _noteon_ev(480, 0, 62, 80)     # tick 960
            + _noteoff_ev(480, 0, 62))
    events = events_from_midi_file_bytes(_smf(0, 480, [_track(body)]))
    noteons = sorted((e for e in events if e.kind == "noteon"),
                     key=lambda e: e.time_sec)
    assert noteons[0].time_sec == pytest.approx(0.0)
    assert noteons[1].time_sec == pytest.approx(1.5), \
        f"tempo map 错误: {noteons[1].time_sec}(应 1.5)"


def test_smf_format1_multitrack_and_running_status():
    """Format 1 双轨同刻事件 + 运行状态 + vel=0 noteoff。"""
    # 运行状态: noteon(0x90) 后省略状态字节的 note-on vel=0 → 等效 noteoff
    trk0 = _tempo_ev(0, 500000) + _noteon_ev(0, 0, 60, 90) \
        + _vlq(120) + bytes([60, 0])         # 运行状态 vel=0 → noteoff
    trk1 = _noteon_ev(0, 1, 67, 80) + _noteoff_ev(120, 1, 67)
    events = events_from_midi_file_bytes(_smf(1, 480, [_track(trk0), _track(trk1)]))
    noteons = [e for e in events if e.kind == "noteon"]
    assert len(noteons) == 2
    assert {e.channel for e in noteons} == {0, 1}
    offs = [e for e in events if e.kind == "noteoff"]
    assert len(offs) == 2                    # 运行状态 vel=0 计为 noteoff


def test_smf_rejects_smpte_and_corrupt():
    smpte = _smf(0, 0xE250, [_track(_noteon_ev(0, 0, 60, 80))])
    with pytest.raises(ValueError, match="SMPTE"):
        events_from_midi_file_bytes(smpte)
    with pytest.raises(ValueError):
        events_from_midi_file_bytes(b"NOTMIDI" + b"\x00" * 20)
    # VLQ 越界: 声称长 chunk 但内容截断
    body = _vlq(0) + bytes([0x90, 60, 80])
    fake = b"MThd" + (6).to_bytes(4, "big") + (0).to_bytes(2, "big") \
        + (1).to_bytes(2, "big") + (480).to_bytes(2, "big") \
        + b"MTrk" + (9999).to_bytes(4, "big") + body
    with pytest.raises(ValueError):
        events_from_midi_file_bytes(fake)


def events_from_midi_file_bytes(data: bytes):
    """字节级 fixture 入口: 写入临时文件后复用文件解析器(测试本地 helper)。"""
    import tempfile

    with tempfile.NamedTemporaryFile(suffix=".mid", delete=False) as fh:
        fh.write(data)
        tmp = fh.name
    try:
        return events_from_midi_file(tmp)
    finally:
        os.unlink(tmp)
