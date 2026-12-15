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
    GM_PROGRAMS,
    SynthNote,
    notes_from_piece,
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
