"""ViolinSense-Arrange: editable-score export (JSON/MusicIR, MIDI, MusicXML).

EN: Export helpers for MOArrangeResult / ParetoResult produced by
    engines/arrange/multi_objective.py. Three formats:
      - to_musicir:   editable MusicIR-style dict (flat notes + provenance +
                      violation records + SHA-256 of original & arrangement);
      - midi_bytes:   Standard MIDI File (format 0, 480 ticks/quarter, GM
                      program per target instrument), pure stdlib — directly
                      renderable by FluidSynth (`fluidsynth out.mid`);
      - musicxml_str: MusicXML via partitura (already a pinned dependency);
                      partitura is imported lazily so the engine core stays
                      numpy+stdlib-only. The emitted document is parseable by
                      partitura.load_musicxml (validated in tests).
    Traceability contract: to_musicir keeps the ORIGINAL score (original_notes
    with input_index), the arrangement version (ARRANGEMENT_VERSION), the
    per-note modification source (kept/transposed/reassigned/revoiced) and the
    machine-readable violation list. Determinism: MIDI bytes depend only on
    (notes, bpm, program); no timestamps.

ZH: engines/arrange/multi_objective.py 结果的三格式导出:
      - to_musicir:  可编辑 MusicIR 形态(扁平音符 + provenance + 违规记录 +
                     原谱/编配双 SHA-256);
      - midi_bytes:  标准 MIDI 文件(format 0, 480 tick/四分音符, 按 GM 音色),
                     纯标准库实现, FluidSynth 可直接渲染;
      - musicxml_str: MusicXML 经 partitura(已在依赖中)导出; partitura 延迟
                     导入, 引擎核心保持 numpy+标准库。产物可被
                     partitura.load_musicxml 复读(测试中验证)。
    可追溯契约: to_musicir 保留原始曲谱(带 input_index)、编配版本、逐音修改
    来源(kept/transposed/reassigned/revoiced)与机器可读违规列表。
    确定性: MIDI 字节只依赖 (音符, bpm, 音色), 无时间戳。
"""
from __future__ import annotations

import hashlib
import json
import struct

from .instruments import pitch_name
from .multi_objective import ARRANGEMENT_VERSION, ENGINE_ID, MOArrangeResult, ParetoResult

# General MIDI 单音色映射(与 fixtures 中 program 约定一致)
# / General MIDI program per target (same convention as the repo fixtures).
GM_PROGRAMS = {"violin": 40, "piano": 0, "guitar": 24}
_TICKS_PER_QUARTER = 480


# ---------------------------------------------------------------------------
# MusicIR(可编辑乐谱 JSON) / MusicIR (editable score JSON)
# ---------------------------------------------------------------------------
def _sha256_of(notes: list[dict]) -> str:
    """音符表规范 JSON 的 SHA-256(键排序, 无空白) / SHA-256 of the canonical
    note-list JSON (sorted keys, no whitespace) — binds evidence to content."""
    canonical = json.dumps(notes, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def to_musicir(result: MOArrangeResult, title: str | None = None) -> dict:
    """编配结果 → 可编辑 MusicIR 形态(全量可追溯) / Result → editable MusicIR
    shape with full traceability."""
    original = []
    for raw in result.original_notes:
        original.append({
            "midi": raw["midi"],
            "onset_beats": float(raw["onset_beats"]),
            "dur_beats": float(raw["dur_beats"]),
            "pitch_name": pitch_name(raw["midi"]),
        })
    return {
        "engine": ENGINE_ID,
        "arrangement_version": ARRANGEMENT_VERSION,
        "format": "musicir-arrangement",
        "title": title or f"VS-Arrange ({result.target}, {result.solver})",
        "target": result.target,
        "solver": result.solver,
        "profile": result.profile,
        "weights": {k: v for k, v in vars(result.weights).items()},
        "metrics": result.metrics,
        "violations": result.violations,
        "original_score": original,
        "original_score_sha256": _sha256_of(result.original_notes),
        "arrangement_sha256": _sha256_of(
            [{"midi": n["midi_arranged"], "onset_beats": n["onset_beats"],
              "dur_beats": n["dur_beats"]} for n in result.notes]),
        "notes": [dict(n) for n in result.notes],
    }


def pareto_to_musicir(pareto: ParetoResult, title: str | None = None) -> list[dict]:
    """Pareto 三候选 → 可编辑 MusicIR 列表 / The three Pareto candidates →
    editable MusicIR list (one entry per direction)."""
    return [to_musicir(c, title=f"{title or 'VS-Arrange'} [{c.profile}]")
            for c in pareto.candidates]


# ---------------------------------------------------------------------------
# MIDI(标准库实现, FluidSynth 可渲染) / MIDI (stdlib writer, FluidSynth-renderable)
# ---------------------------------------------------------------------------
def _varlen(value: int) -> bytes:
    """MIDI 变长数量编码 / MIDI variable-length quantity encoding."""
    value = max(0, int(value))
    chunk = [value & 0x7F]
    value >>= 7
    while value:
        chunk.append((value & 0x7F) | 0x80)
        value >>= 7
    return bytes(reversed(chunk))


def midi_bytes(result: MOArrangeResult, bpm: float = 96.0) -> bytes:
    """编配结果 → 标准 MIDI 文件字节(format 0) / Result → Standard MIDI File
    bytes (format 0, one track). Rhythm is taken verbatim from the arrangement
    (onsets/durations are never altered by the engine)."""
    program = GM_PROGRAMS.get(result.target, 0)
    us_per_quarter = int(round(60_000_000.0 / bpm))

    events: list[tuple[int, int, bytes]] = []  # (tick, sort_class, raw_bytes)

    def _msg(tick: int, cls: int, status: int, *data: int) -> None:
        events.append((int(tick), cls, bytes([status, *data])))

    _msg(0, 0, 0xFF, 0x51, 0x03,
         (us_per_quarter >> 16) & 0xFF, (us_per_quarter >> 8) & 0xFF, us_per_quarter & 0xFF)
    _msg(0, 1, 0xC0, program)  # program change / 音色

    for n in result.notes:
        if n.get("unplayable"):
            continue  # 不可演奏音不进 MIDI, 其记录保留在 JSON/MusicIR 导出中
            # (unplayable notes are excluded from MIDI; their records live in
            #  the JSON/MusicIR export)
        tick_on = int(round(n["onset_beats"] * _TICKS_PER_QUARTER))
        tick_off = int(round((n["onset_beats"] + n["dur_beats"]) * _TICKS_PER_QUARTER))
        midi = int(n["midi_arranged"])
        _msg(tick_off, 2, 0x80, midi, 0)   # note off(同拍先关后开) / off before on at same tick
        _msg(tick_on, 3, 0x90, midi, 80)   # note on / 起音

    # 排序: tick → 事件类(tempo < program < noteoff < noteon)
    # / Sort: tick → class (tempo < program < note-off < note-on).
    events.sort(key=lambda e: (e[0], e[1]))

    track = bytearray()
    prev = 0
    for tick, _, raw in events:
        track += _varlen(tick - prev)
        track += raw
        prev = tick
    track += _varlen(0) + bytes([0xFF, 0x2F, 0x00])  # end of track / 曲终

    header = b"MThd" + struct.pack(">IHHH", 6, 0, 1, _TICKS_PER_QUARTER)  # format 0, 1 track
    chunk = b"MTrk" + struct.pack(">I", len(track)) + bytes(track)
    return header + chunk


# ---------------------------------------------------------------------------
# MusicXML(partitura) / MusicXML via partitura
# ---------------------------------------------------------------------------
def musicxml_str(result: MOArrangeResult, title: str | None = None) -> str:
    """编配结果 → MusicXML 字符串(partitura 导出; 不可演奏音如实转为休止,
    其记录保留在 JSON/MusicIR 导出中)
    / Result → MusicXML string via partitura. Unplayable notes honestly become
    rests by exclusion; their records live on in the JSON/MusicIR export.
    partitura API verified against installed 1.9.1: score.Note(step, octave,
    alter), Part.add(note, start, end) in divs, score.TimeSignature + score.
    add_measures, save_musicxml; reload via load_musicxml is the test path."""
    import tempfile
    import os

    import partitura
    import partitura.score as sc

    playable = [n for n in result.notes if not n.get("unplayable")]
    if not playable:
        raise ValueError("no playable notes in the arrangement; nothing to export as MusicXML")

    part = sc.Part("P1", part_name=title or f"VS-Arrange {result.target}")
    # 4/4 拍号 + 小节线让导出的乐谱结构完整(探测确认 add_measures 需要)
    # / A 4/4 time signature + measures give the exported score complete
    #   structure (probe confirmed add_measures needs one).
    part.add(sc.TimeSignature(4, 4), 0)
    for n in playable:
        step, alter = _step_alter(int(n["midi_arranged"]))
        octave = int(n["midi_arranged"]) // 12 - 1
        note = sc.Note(step=step, octave=octave, alter=alter, voice=1, staff=1)
        start = int(round(float(n["onset_beats"]) * _TICKS_PER_QUARTER))
        end = int(round((float(n["onset_beats"]) + max(float(n["dur_beats"]), 1e-6))
                        * _TICKS_PER_QUARTER))
        part.add(note, start=start, end=end)
    sc.add_measures(part)

    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "arrangement.musicxml")
        partitura.save_musicxml(part, path)
        with open(path, "r", encoding="utf-8") as fh:
            xml = fh.read()
    marker = (f"<!-- VS-Arrange title: {title or result.target} | engine {ENGINE_ID}"
              f" | version {ARRANGEMENT_VERSION} -->")
    # 注释附在文档之后: XML 声明必须是文档首字节(前置注释会破坏声明位置)
    # / Comment appended AFTER the document: the XML declaration must be the
    #   first bytes; a leading comment would break parsers (observed in lxml).
    return xml + "\n" + marker + "\n"


_SHARP_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


def _step_alter(midi: int) -> tuple[str, int]:
    """MIDI 音高 → (音名, 升降号) / MIDI pitch class → (step letter, alter)."""
    name = _SHARP_NAMES[midi % 12]
    return (name.rstrip("#"), name.count("#"))
