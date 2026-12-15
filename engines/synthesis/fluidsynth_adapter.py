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


@dataclass(frozen=True)
class SynthEvent:
    """MIDI 事件(统一采样时间轴渲染的最小单位)。

    kind: "program"(value=GM 号) | "noteon"(key=音高, value=力度)
          | "noteoff"(key=音高) | "cc"(key=控制器, value=值; 踏板=64)
    """
    time_sec: float
    kind: str
    channel: int = 0
    key: int = 0
    value: int = 0

    def __post_init__(self) -> None:
        import math

        if self.kind not in ("program", "noteon", "noteoff", "cc"):
            raise ValueError(f"unsupported event kind: {self.kind}")
        if not math.isfinite(self.time_sec) or self.time_sec < 0:
            raise ValueError(f"bad time_sec: {self.time_sec}")
        if not 0 <= self.channel <= 15:
            raise ValueError(f"channel out of [0,15]: {self.channel}")
        if self.kind in ("noteon", "noteoff") and not 0 <= self.key <= 127:
            raise ValueError(f"pitch out of [0,127]: {self.key}")
        if self.kind == "noteon" and not 1 <= self.value <= 127:
            raise ValueError(f"velocity out of [1,127]: {self.value}")
        if self.kind == "program" and not 0 <= self.value <= 127:
            raise ValueError(f"program out of [0,127]: {self.value}")
        if self.kind == "cc" and not (0 <= self.key <= 127 and 0 <= self.value <= 127):
            raise ValueError(f"cc controller/value out of [0,127]")


MAX_EVENTS = 20000   # 资源上限: 超限直接拒绝(评审 P0.3)


def render_events_to_wav(events: list[SynthEvent], sample_rate: int = 22050,
                         sf2_path: str | None = None, release_sec: float = 1.2,
                         gain: float = 0.8) -> bytes:
    """统一时间轴事件渲染(P0.3): 单一 Synth 实例 + 全局采样时钟。

    在相邻事件之间 get_samples 推进时钟 → Note Off 严格落在其事件时刻,
    踏板/多通道控制器/声部交互在共享合成器内真实生效; 末尾统一渲染
    release 尾音。同通道同音高重叠采用 retrigger 策略(新 Note On 前自动
    补 Note Off, 明示语义)。离线渲染不调用 start() — 免音频驱动初始化
    (get_samples 直通 write_s16, 不依赖 audio_driver)。
    """
    if not events:
        raise ValueError("empty event list")
    if len(events) > MAX_EVENTS:
        raise ValueError(f"event count {len(events)} exceeds limit {MAX_EVENTS}")
    _ensure_lib()
    import fluidsynth  # noqa: PLC0415 — 预加载后导入

    sf2 = sf2_path or os.environ.get("VIOLINSENSE_SF2") or ""
    if not sf2:
        raise RuntimeError("sf2 未提供 — 设 VIOLINSENSE_SF2 或传 sf2_path")

    # 同刻事件保持输入序(python sort 稳定); 同通道同音高重叠 → retrigger
    seq: list[SynthEvent] = []
    active: set[tuple[int, int]] = set()
    for e in sorted(events, key=lambda x: x.time_sec):
        if e.kind == "noteon":
            if (e.channel, e.key) in active:
                seq.append(SynthEvent(e.time_sec, "noteoff", e.channel, e.key))
            active.add((e.channel, e.key))
        elif e.kind == "noteoff":
            active.discard((e.channel, e.key))
        seq.append(e)

    # 音色卫生: 有音符但无 program 事件的通道 → 时间轴起点补 GM 0
    # (实证 51398316: 无 program 的通道在本构建下静音)
    note_chans = {e.channel for e in seq if e.kind in ("noteon", "noteoff")}
    prog_chans = {e.channel for e in seq if e.kind == "program"}
    prelude = [SynthEvent(0.0, "program", c, value=0)
               for c in sorted(note_chans - prog_chans)]
    if prelude:
        seq = prelude + seq

    frames = int((seq[-1].time_sec + release_sec) * sample_rate) + 128
    mix = np.zeros(frames * 2, dtype=np.float64)
    syn = fluidsynth.Synth(samplerate=sample_rate)
    try:
        if syn.sfload(sf2) == -1:
            raise RuntimeError(f"sfload 失败: {sf2}")
        cursor = 0   # 已渲染到的交错样本位置

        def _advance(n_interleaved: int) -> None:
            nonlocal cursor
            if n_interleaved <= 0:
                return
            vals = np.frombuffer(bytes(bytearray(syn.get_samples(n_interleaved))),
                                 dtype=np.int16)
            end = min(cursor + vals.shape[0], mix.shape[0])
            if end > cursor:
                mix[cursor:end] += vals[: end - cursor] / 32768.0
            cursor += n_interleaved

        for e in seq:
            target = int(round(e.time_sec * sample_rate)) * 2
            _advance(max(0, target - cursor))
            if e.kind == "program":
                syn.program_change(e.channel, e.value)
            elif e.kind == "noteon":
                syn.noteon(e.channel, e.key, e.value)
            elif e.kind == "noteoff":
                syn.noteoff(e.channel, e.key)
            else:
                syn.cc(e.channel, e.key, e.value)
        _advance(int(release_sec * sample_rate) * 2)   # 统一 release 尾音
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


def render_to_wav(notes: list[SynthNote], sample_rate: int = 22050,
                  sf2_path: str | None = None, tail_sec: float = 0.4,
                  gain: float = 0.8) -> bytes:
    """音符列表 → 统一时间轴事件 → WAV(兼容入口; 单引擎 render_events_to_wav)。"""
    if not notes:
        raise ValueError("empty note list")
    events: list[SynthEvent] = []
    for note in sorted(notes, key=lambda x: (x.onset_sec, x.track)):
        events.append(SynthEvent(note.onset_sec, "program", note.track,
                                 value=note.program))
        events.append(SynthEvent(note.onset_sec, "noteon", note.track,
                                 key=note.midi, value=note.velocity))
        events.append(SynthEvent(note.onset_sec + note.dur_sec, "noteoff",
                                 note.track, key=note.midi))
    return render_events_to_wav(events, sample_rate=sample_rate,
                                sf2_path=sf2_path,
                                release_sec=max(tail_sec, 0.4), gain=gain)


def events_from_midi_file(path: str) -> list[SynthEvent]:
    """标准 MIDI 文件(SMF)→ SynthEvent 列表 — 自含解析(零网络/API 依赖;
    partitura 加载器会尝试 URL 下载, 不用于本地路径, 51398021 实证)。

    支持 format 0/1、运行状态、tempo 元事件换算秒; noteon/noteoff/cc/
    program 全部映射为显式事件, 时长由事件对自然形成。
    """

    def _u16(d, p):
        return (d[p] << 8) | d[p + 1]

    def _u32(d, p):
        return (d[p] << 24) | (d[p] << 16) | (d[p] << 8) | d[p + 3]

    def _varlen(d, p):
        v = 0
        while True:
            b = d[p]
            p += 1
            v = (v << 7) | (b & 0x7F)
            if not b & 0x80:
                return v, p

    data = open(path, "rb").read()
    if data[:4] != b"MThd":
        raise ValueError("not a Standard MIDI File")
    ntrks = _u16(data, 10)
    division = _u16(data, 12) & 0x7FFF
    if division <= 0:
        raise ValueError(f"bad MIDI division: {division}")
    tempo_us = 500000.0        # 缺省 120BPM; tempo 元事件覆盖
    events: list[SynthEvent] = []
    pos = 14
    for _trk in range(ntrks):
        if pos + 8 > len(data) or data[pos:pos + 4] != b"MTrk":
            break
        end = pos + 8 + _u32(data, pos + 4)
        p = pos + 8
        ticks = 0
        running = None
        while p < end:
            delta, p = _varlen(data, p)
            ticks += delta
            if data[p] & 0x80:
                status = data[p]
                p += 1
                running = status
            else:
                status = running or 0
            etype = status & 0xF0
            sec = ticks * tempo_us / 1e6 / division
            chan = status & 0x0F
            if etype == 0x90:
                key, vel = data[p], data[p + 1]
                p += 2
                if vel > 0:
                    events.append(SynthEvent(sec, "noteon", chan, key, vel))
                else:
                    events.append(SynthEvent(sec, "noteoff", chan, key))
            elif etype == 0x80:
                events.append(SynthEvent(sec, "noteoff", chan, data[p]))
                p += 2
            elif etype == 0xB0:
                events.append(SynthEvent(sec, "cc", chan, data[p], data[p + 1]))
                p += 2
            elif etype == 0xC0:
                events.append(SynthEvent(sec, "program", chan, value=data[p]))
                p += 1
            elif etype in (0xA0, 0xE0):
                p += 2                     # polytouch/pitchbend: 跳过(v1)
            elif status == 0xFF:
                mtype = data[p]
                mlen, p = _varlen(data, p + 1)
                if mtype == 0x51 and mlen == 3:
                    tempo_us = (data[p] << 16) | (data[p + 1] << 8) | data[p + 2]
                if mtype == 0x2F:
                    break                  # track end
                p += mlen
            elif status in (0xF0, 0xF7):
                mlen, p = _varlen(data, p)
                p += mlen
            else:
                break                      # 未知状态: 弃本轨剩余(如实截断)
        pos = end
    if not events:
        raise ValueError("no note events parsed from MIDI")
    return events


def events_from_musicir(musicir, bpm: float | None = None) -> list[SynthEvent]:
    """MusicIR → SynthEvent(鸭子类型: notes[].onset_beats/midi/duration_beats
    [+ track/program]; tempo 取参数或 musicir.tempo_bpm, 缺省 96)。"""
    notes = getattr(musicir, "notes", None)
    if not notes:
        raise ValueError("musicir.notes 为空或缺失")
    tempo = float(bpm or getattr(musicir, "tempo_bpm", 0) or 96.0)
    spb = 60.0 / tempo
    events: list[SynthEvent] = []
    for n in notes:
        on = float(getattr(n, "onset_beats", getattr(n, "onset", 0.0))) * spb
        dur = float(getattr(n, "duration_beats", getattr(n, "duration", 1.0))) * spb
        midi = int(getattr(n, "midi", getattr(n, "pitch", 60)))
        track = int(getattr(n, "track", getattr(n, "channel", 0))) % 16
        prog = int(getattr(n, "program", GM_PROGRAMS["piano"]))
        events.append(SynthEvent(on, "program", track, value=prog))
        events.append(SynthEvent(on, "noteon", track, midi,
                                 max(1, min(127, int(getattr(n, "velocity", 80))))))
        events.append(SynthEvent(on + dur, "noteoff", track, midi))
    return events
