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
    """预加载用户级 libfluidsynth(pyfluidsynth 按名加载前先 CDLL 绝对路径)。

    缺陷修复(工作流 W 验收矩阵 51474365 实证): pyfluidsynth 顶层 import 仍经
    ctypes.util.find_library 按名找库, 而用户级(~/.local/lib64)不在 ldconfig
    缓存 — 进程若未带 LD_LIBRARY_PATH 启动, 文档中的裸 `pytest backend/tests`
    会在 import 处 ImportError(渲染类测试全挂)。修法: CDLL 绝对路径预载后,
    把库目录补进 LD_LIBRARY_PATH 环境变量并重试一次 import(find_library 的
    gcc/ld 子进程继承环境, 可解析用户级目录); 计算节点实证 CASE_B_OK。
    """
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
    try:
        import fluidsynth  # noqa: PLC0415 — 预载后首试(进程已带 LD_LIBRARY_PATH 时即成)
    except ImportError:
        # 用户级目录不在 ld 缓存 → 补环境变量后重试; 失败的 import 不留
        # sys.modules 残留, 直接重新 import 即可完整重执行模块初始化。
        # The user-level dir is not in the ld cache; extend LD_LIBRARY_PATH
        # and retry once — a failed import leaves no sys.modules residue.
        libdir = os.path.dirname(os.path.abspath(soname[0]))
        current = os.environ.get("LD_LIBRARY_PATH", "")
        if libdir not in current.split(os.pathsep):
            os.environ["LD_LIBRARY_PATH"] = (
                f"{libdir}{os.pathsep}{current}" if current else libdir)
        try:
            import fluidsynth  # noqa: PLC0415
        except ImportError as exc:
            raise RuntimeError(
                "pyfluidsynth import 失败(CDLL 预载成功但 find_library 仍找不到) — "
                f"尝试库目录 {libdir}; 请以 LD_LIBRARY_PATH={libdir} 启动进程"
            ) from exc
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
MAX_RENDER_SEC = 600.0   # 总时长上限: 防少量超远时间戳导致巨量内存分配(P0.3)


def render_events_to_wav(events: list[SynthEvent], sample_rate: int = 22050,
                         sf2_path: str | None = None, release_sec: float = 1.2,
                         gain: float = 0.8) -> bytes:
    """统一时间轴事件渲染(P0-A 修正): 全程 frame 单位。

    pyfluidsynth 1.4.0 契约(实证 fluidsynth.py get_samples): n = 音频
    帧数, 立体声返回 2*n 个 int16。旧实现传入交错样本数 → 合成器时钟
    2 倍速、内容被压缩截断(评审抓出; 旧包络测试阈值过松未捕获 —
    duration 正确 ≠ 时序正确)。现在: cursor 全程 frames, 每次
    get_samples(n_frames) 断言返回恰 2*n_frames 样本, 缓冲区赋值只在
    写入阶段换算交错下标。事件严格按全局采样时间执行; 末尾先释放全部
    active 音符与踏板, 再渲染 release 尾音。离线渲染不调 start()。
    """
    if not events:
        raise ValueError("empty event list")
    if len(events) > MAX_EVENTS:
        raise ValueError(f"event count {len(events)} exceeds limit {MAX_EVENTS}")
    if not 8000 <= int(sample_rate) <= 96000:
        raise ValueError(f"sample_rate out of [8000,96000]: {sample_rate}")
    if not 0 < float(gain) <= 1.0:
        raise ValueError(f"gain must be in (0,1]: {gain}")
    if not 0 <= float(release_sec) <= 5.0:
        raise ValueError(f"release_sec out of [0,5]: {release_sec}")
    _ensure_lib()
    import fluidsynth  # noqa: PLC0415 — 预加载后导入

    sf2 = sf2_path or os.environ.get("VIOLINSENSE_SF2") or ""
    if not sf2:
        raise RuntimeError("sf2 未提供 — 设 VIOLINSENSE_SF2 或传 sf2_path")

    # 同刻事件保持输入序(python sort 稳定); 同通道同音高重叠 → retrigger
    seq: list[SynthEvent] = []
    active_build: set[tuple[int, int]] = set()
    for e in sorted(events, key=lambda x: x.time_sec):
        if e.kind == "noteon":
            if (e.channel, e.key) in active_build:
                seq.append(SynthEvent(e.time_sec, "noteoff", e.channel, e.key))
            active_build.add((e.channel, e.key))
        elif e.kind == "noteoff":
            active_build.discard((e.channel, e.key))
        seq.append(e)

    # 音色卫生: 有音符但无 program 事件的通道 → 时间轴起点补 GM 0
    note_chans = {e.channel for e in seq if e.kind in ("noteon", "noteoff")}
    prog_chans = {e.channel for e in seq if e.kind == "program"}
    prelude = [SynthEvent(0.0, "program", c, value=0)
               for c in sorted(note_chans - prog_chans)]
    if prelude:
        seq = prelude + seq

    total_sec = seq[-1].time_sec + release_sec
    if total_sec > MAX_RENDER_SEC:
        raise ValueError(f"渲染总时长 {total_sec:.1f}s 超上限 {MAX_RENDER_SEC}s")
    frames_total = int(total_sec * sample_rate) + 64
    mix = np.zeros(frames_total * 2, dtype=np.float64)
    syn = fluidsynth.Synth(samplerate=sample_rate)
    cursor_frames = 0
    active: set[tuple[int, int]] = set()   # 仍在发声的 (channel, key)
    pedal_down: set[int] = set()           # 踏板踩下的通道
    try:
        if syn.sfload(sf2) == -1:
            raise RuntimeError(f"sfload 失败: {sf2}")

        def _advance_to(target_frames: int) -> None:
            """推进合成器时钟到 target_frames(全程帧单位, 写入才换交错)。"""
            nonlocal cursor_frames
            n_frames = target_frames - cursor_frames
            if n_frames <= 0:
                return
            vals = np.asarray(syn.get_samples(n_frames), dtype=np.int16)
            if vals.size != n_frames * 2:
                raise RuntimeError(
                    f"get_samples 契约破坏: 期望 {n_frames * 2} 样本, "
                    f"实得 {vals.size}(pyfluidsynth API 变更?)")
            start = cursor_frames * 2
            end = target_frames * 2
            mix[start:end] = vals.astype(np.float64) / 32768.0
            cursor_frames = target_frames

        for e in seq:
            target_frames = int(round(e.time_sec * sample_rate))
            _advance_to(min(target_frames, frames_total))
            if e.kind == "program":
                syn.program_change(e.channel, e.value)
            elif e.kind == "noteon":
                syn.noteon(e.channel, e.key, e.value)
                active.add((e.channel, e.key))
            elif e.kind == "noteoff":
                syn.noteoff(e.channel, e.key)
                active.discard((e.channel, e.key))
            else:
                syn.cc(e.channel, e.key, e.value)
                if e.key == 64:
                    if e.value >= 64:
                        pedal_down.add(e.channel)
                    else:
                        pedal_down.discard(e.channel)
        # 结束清理(P0-A-9): 未释放音符/踏板 → 显式释放, 尾音含完整 release
        for chan, key in sorted(active):
            syn.noteoff(chan, key)
        for chan in sorted(pedal_down):
            syn.cc(chan, 64, 0)
        _advance_to(frames_total)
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


MAX_MIDI_EVENTS = 100000   # 解析事件上限(防损坏文件无界分配)


def events_from_midi_file(path: str) -> list[SynthEvent]:
    """标准 MIDI 文件(SMF)→ SynthEvent 列表 — 自含解析, 零网络依赖。

    P0-B 修正(评审实证):
    - _u32 正确读取 p..p+3 四字节(旧版重复 d[p] → >255B chunk 长度错)
    - 全局 Tempo Map: 先收集全部 tempo 变更, 按 Tick 增量累计秒数
      (旧版用当前 tempo 重解释此前全部 tick — 变速后时间错)
    - 同刻优先级: program(0) < cc/noteoff(1) < noteon(2) — Program
      Change 先于同刻 Note On 生效; 同音高 Off 先于 On, 顺序确定
    - Format 0/1 支持; SMPTE 时间基准明确拒绝
    - chunk 长度/文件边界/VLQ/事件数全部设防, 损坏文件快速失败
    """

    def _u16(d, p):
        return (d[p] << 8) | d[p + 1]

    def _u32(d, p):
        return (d[p] << 24) | (d[p + 1] << 16) | (d[p + 2] << 8) | d[p + 3]

    def _varlen(d, p, end):
        v = 0
        for _ in range(4):              # VLQ 最多 4 字节
            if p >= end:
                raise ValueError("VLQ 越界(损坏文件)")
            b = d[p]
            p += 1
            v = (v << 7) | (b & 0x7F)
            if not b & 0x80:
                return v, p
        raise ValueError("VLQ 超过 4 字节(损坏文件)")

    data = open(path, "rb").read()
    if len(data) < 14 or data[:4] != b"MThd":
        raise ValueError("not a Standard MIDI File")
    fmt = _u16(data, 8)
    ntrks = _u16(data, 10)
    division = _u16(data, 12)
    if division & 0x8000:
        raise ValueError(f"SMPTE 时间基准不支持: 0x{division:04X}")
    if division <= 0 or fmt not in (0, 1):
        raise ValueError(f"不支持的 MIDI: format={fmt}, division={division}")

    # 第一遍: 按 Track 收集原始事件(abs_ticks, priority, seq, event 不带时间)
    raw: list[tuple[int, int, int, tuple]] = []
    tempos: list[tuple[int, int]] = []   # (abs_ticks, us_per_beat)
    n_seen = 0
    pos = 14
    for trk_i in range(ntrks):
        if pos + 8 > len(data) or data[pos:pos + 4] != b"MTrk":
            raise ValueError(f"track {trk_i}: MTrk chunk 缺失或越界")
        tlen = _u32(data, pos + 4)
        end = pos + 8 + tlen
        if end > len(data):
            raise ValueError(f"track {trk_i}: chunk 长度 {tlen} 越出文件边界")
        p = pos + 8
        ticks = 0
        running = None
        while p < end:
            delta, p = _varlen(data, p, end)
            ticks += delta
            if p >= end:
                raise ValueError(f"track {trk_i}: 事件越出 chunk 边界")
            if data[p] & 0x80:
                status = data[p]
                p += 1
                running = status
            else:
                if running is None:
                    raise ValueError(f"track {trk_i}: 运行状态缺失")
                status = running
            etype = status & 0xF0
            chan = status & 0x0F
            if etype == 0x90:
                if p + 2 > end:
                    raise ValueError("noteon 数据越界")
                key, vel = data[p], data[p + 1]
                p += 2
                kind = "noteon" if vel > 0 else "noteoff"
                prio = 2 if vel > 0 else 1
                raw.append((ticks, prio, n_seen, (kind, chan, key, vel)))
            elif etype == 0x80:
                if p + 2 > end:
                    raise ValueError("noteoff 数据越界")
                raw.append((ticks, 1, n_seen, ("noteoff", chan, data[p], 0)))
                p += 2
            elif etype == 0xB0:
                if p + 2 > end:
                    raise ValueError("cc 数据越界")
                raw.append((ticks, 1, n_seen, ("cc", chan, data[p], data[p + 1])))
                p += 2
            elif etype == 0xC0:
                if p + 1 > end:
                    raise ValueError("program 数据越界")
                raw.append((ticks, 0, n_seen, ("program", chan, 0, data[p])))
                p += 1
            elif etype in (0xA0, 0xE0):
                p += 2                     # polytouch/pitchbend: 跳过(v1)
            elif status == 0xFF:
                if p + 1 > end:
                    raise ValueError("meta 越界")
                mtype = data[p]
                mlen, p2 = _varlen(data, p + 1, end)
                if mtype == 0x51 and mlen == 3:
                    if p2 + 3 > end:
                        raise ValueError("tempo 元事件越界")
                    us = (data[p2] << 16) | (data[p2 + 1] << 8) | data[p2 + 2]
                    tempos.append((ticks, us))
                elif mtype == 0x2F:
                    p = p2 + mlen
                    break                  # track end
                p = p2 + mlen
                running = None             # meta 事件清除运行状态(SMF 规范)
            elif status in (0xF0, 0xF7):
                mlen, p2 = _varlen(data, p, end)
                p = p2 + mlen
            else:
                raise ValueError(f"track {trk_i}: 未知状态 0x{status:02X}")
            n_seen += 1
            if n_seen > MAX_MIDI_EVENTS:
                raise ValueError(f"事件数超上限 {MAX_MIDI_EVENTS}(损坏文件)")
        pos = end

    # 全局 Tempo Map: 按 Tick 排序去重(同 tick 取后者), 缺省 120BPM 起始
    tempos.sort()
    tempo_map: list[tuple[int, float]] = []   # (tick, us_per_beat)
    for t, us in tempos:
        if tempo_map and tempo_map[-1][0] == t:
            tempo_map[-1] = (t, float(us))
        else:
            tempo_map.append((t, float(us)))
    if not tempo_map or tempo_map[0][0] > 0:
        tempo_map.insert(0, (0, 500000.0))

    def tick_to_sec(tick: int) -> float:
        sec = 0.0
        for i, (t0, us0) in enumerate(tempo_map):
            t1 = tempo_map[i + 1][0] if i + 1 < len(tempo_map) else tick
            seg_end = min(tick, t1)
            if seg_end > t0:
                sec += (seg_end - t0) * us0 / 1e6 / division
            if tick <= t1:
                break
        return sec

    # 合并 + 确定性排序(同刻按优先级 → 输入序), 再换算秒
    raw.sort(key=lambda r: (r[0], r[1], r[2]))
    events: list[SynthEvent] = []
    for ticks, _prio, _i, (kind, chan, key, value) in raw:
        events.append(SynthEvent(tick_to_sec(ticks), kind, chan, key, value))
    if not any(e.kind in ("noteon", "noteoff") for e in events):
        raise ValueError("MIDI 中无音符事件")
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
