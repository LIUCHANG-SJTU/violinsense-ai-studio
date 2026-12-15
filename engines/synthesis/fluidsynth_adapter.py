"""ViolinSense 合成适配器 — FluidSynth + SoundFont 的确定性 MIDI→WAV。

设计(评审 Task 4):
  - 单一可复用适配器 — 不建第二套合成引擎(仓库治理)
  - 用户级 libfluidsynth(~/.local/lib 或 lib64)CDLL 预加载, 免 sudo,
    不动其他项目环境
  - 渲染走 pyfluidsynth get_samples + 标准库 wave — 无 libsndfile 依赖
  - 支持: 多声部 GM program(钢琴 0 / 小提琴 40 / 古典吉他 24)、力度、
    时值、速度(BPM)、Program Change、多轨合奏混音
  - 确定性: 同输入 → 同 WAV(固定合成路径, 无随机源)
  - 输入校验与 Align 同纪律: 非法值直接 ValueError, 不静默

诚实边界: 每音符独立捕获后缓冲叠加 — 尾音截断于 tail_sec(长 release
泛音不完整); 非实时路径(离线渲染), 不宣称实时合成性能。
"""
from __future__ import annotations

import ctypes
import glob
import io
import os
import wave
from dataclasses import dataclass

import numpy as np

GM_PROGRAMS = {"piano": 0, "violin": 40, "guitar": 24}

_LIB_LOADED = False


def _ensure_lib() -> None:
    """预加载用户级 libfluidsynth(pyfluidsynth 按名加载前先 CDLL 绝对路径)。"""
    global _LIB_LOADED
    if _LIB_LOADED:
        return
    candidates = sorted(glob.glob(
        os.path.expanduser("~/.local/lib*/libfluidsynth.so*")))
    soname = [p for p in candidates if ".so." in p] or candidates
    if not soname:
        raise RuntimeError(
            "libfluidsynth 未找到(~/.local/lib*) — 先跑 scripts/fluidsynth_build.sbatch")
    ctypes.CDLL(soname[0])
    _LIB_LOADED = True


@dataclass
class SynthNote:
    """单个合成音符: 轨道(=MIDI 通道)、GM 乐器、音高、绝对时间、力度。"""
    track: int
    program: int
    midi: int
    onset_sec: float
    dur_sec: float
    velocity: int = 80

    def __post_init__(self) -> None:
        if not 0 <= self.midi <= 127:
            raise ValueError(f"midi out of [0,127]: {self.midi}")
        if not 1 <= self.velocity <= 127:
            raise ValueError(f"velocity out of [1,127]: {self.velocity}")
        if self.dur_sec <= 0:
            raise ValueError(f"dur_sec must be > 0: {self.dur_sec}")
        if self.onset_sec < 0:
            raise ValueError(f"onset_sec must be >= 0: {self.onset_sec}")
        if not 0 <= self.track <= 15:
            raise ValueError(f"track must be a MIDI channel 0..15: {self.track}")


def notes_from_piece(piece, bpm: float = 96.0,
                     program_by_track=None) -> list[SynthNote]:
    """(onset_beats, midi, dur_beats[, track, program]) 元组组 → SynthNote 列表。"""
    spb = 60.0 / bpm
    out: list[SynthNote] = []
    for item in piece:
        onset_beats, midi, dur_beats = item[0], item[1], item[2]
        track = item[3] if len(item) > 3 else 0
        program = item[4] if len(item) > 4 else GM_PROGRAMS["piano"]
        if program_by_track and track in program_by_track:
            program = program_by_track[track]
        out.append(SynthNote(track=track, program=program, midi=midi,
                             onset_sec=onset_beats * spb,
                             dur_sec=dur_beats * spb))
    return out


def render_to_wav(notes: list[SynthNote], sample_rate: int = 22050,
                  sf2_path: str | None = None, tail_sec: float = 0.4,
                  gain: float = 0.8) -> bytes:
    """渲染音符列表 → 立体声 WAV 字节(确定性, 离线)。

    每音符独立 noteon→get_samples(n+tail)→noteoff→flush: 尾音只计入
    本音符块一次(flush 丢弃剩余 release, 避免泄入后续捕获), 多音符
    时间重叠由 numpy 缓冲叠加完成。
    """
    if not notes:
        raise ValueError("empty note list")
    _ensure_lib()
    import fluidsynth  # noqa: PLC0415 — 预加载后导入(pyfluidsynth 按名找库)

    sf2 = sf2_path or os.environ.get("VIOLINSENSE_SF2") or ""
    if not sf2:
        raise RuntimeError("sf2 未提供 — 设 VIOLINSENSE_SF2 或传 sf2_path")

    tail = max(1, int(tail_sec * sample_rate))
    total_sec = max(n.onset_sec + n.dur_sec for n in notes) + tail_sec
    frames = int(total_sec * sample_rate) + tail
    mix = np.zeros(frames * 2, dtype=np.float64)

    syn = fluidsynth.Synth(samplerate=sample_rate)
    try:
        syn.start()
        if syn.sfload(sf2) == -1:
            raise RuntimeError(f"sfload 失败: {sf2}")
        for note in sorted(notes, key=lambda x: (x.onset_sec, x.track)):
            syn.program_change(note.track, note.program)
            n_samples = int(note.dur_sec * sample_rate)
            syn.noteon(note.track, note.midi, note.velocity)
            block = syn.get_samples(n_samples + tail)
            syn.noteoff(note.track, note.midi)
            syn.get_samples(tail)          # flush 剩余 release(丢弃)
            start = int(note.onset_sec * sample_rate) * 2
            vals = np.frombuffer(bytes(bytearray(block)), dtype=np.int16)
            end = min(start + vals.shape[0], mix.shape[0])
            if end > start:
                mix[start:end] += vals[: end - start] / 32768.0
    finally:
        syn.delete()

    peak = float(np.max(np.abs(mix)))
    norm = min(1.0, gain / peak) if peak > gain else 1.0
    ints = (np.clip(mix * norm, -1.0, 1.0) * 32767).astype(np.int16)

    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(ints.tobytes())
    return out.getvalue()
