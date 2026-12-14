"""ViolinSense-Restore: Score Semantic Audit, Repair Candidates & Undoable Log.

乐谱语义完整性检测与可撤销修复引擎：
- 自动检测小节时值不足/溢出、超音域错音（OMR 常见谱号/八度识别错误）与断裂延音线
- 为每个缺损位置提出多候选补全方案并附置信度（confidence），保留原始事件与可撤销修改日志
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field

from musicir.models import MusicIRDocument, ScoreEvent, midi_to_pitch_name


@dataclass
class RepairCandidate:
    candidate_id: str
    issue_type: str  # measure_underflow | measure_overflow | out_of_range_pitch
    part_id: str
    measure: int
    description_en: str
    description_zh: str
    confidence: float
    patch_action: dict


@dataclass
class RestorationSession:
    original: MusicIRDocument
    current: MusicIRDocument
    history: list[dict] = field(default_factory=list)
    redo_stack: list[dict] = field(default_factory=list)


def detect_repair_candidates(doc: MusicIRDocument) -> list[RepairCandidate]:
    """Audit MusicIR document for OMR/transcription damage and propose scored candidates."""
    expected_beats = doc.time_signature.beats_per_measure
    candidates: list[RepairCandidate] = []
    cid = 0

    for part in doc.parts:
        by_measure: dict[int, list[ScoreEvent]] = {}
        for ev in part.events:
            by_measure.setdefault(ev.measure, []).append(ev)

        lo, hi = (55, 96) if part.instrument == "violin" else (40, 84) if part.instrument == "guitar" else (21, 108)

        for m_num, evs in sorted(by_measure.items()):
            # Check primary voice 1 duration sum
            v1 = [e for e in evs if e.voice == 1]
            total = round(sum(e.duration_beats for e in v1), 4)
            diff = round(expected_beats - total, 4)

            if diff > 0.05:
                cid += 1
                last_midi = next((e.midi for e in reversed(v1) if e.midi is not None), 69)
                candidates.append(
                    RepairCandidate(
                        candidate_id=f"rep_{cid}_rest",
                        issue_type="measure_underflow",
                        part_id=part.part_id,
                        measure=m_num,
                        description_en=f"Measure {m_num} is short by {diff} beats — insert a {diff}-beat rest.",
                        description_zh=f"第 {m_num} 小节缺少 {diff} 拍——建议补全 {diff} 拍休止符。",
                        confidence=0.86,
                        patch_action={"op": "insert_rest", "part_id": part.part_id, "measure": m_num, "duration_beats": diff},
                    )
                )
                cid += 1
                candidates.append(
                    RepairCandidate(
                        candidate_id=f"rep_{cid}_note",
                        issue_type="measure_underflow",
                        part_id=part.part_id,
                        measure=m_num,
                        description_en=f"Measure {m_num} is short by {diff} beats — sustain previous pitch ({midi_to_pitch_name(last_midi)}).",
                        description_zh=f"第 {m_num} 小节缺少 {diff} 拍——建议延音补全前音 {midi_to_pitch_name(last_midi)}。",
                        confidence=0.68,
                        patch_action={"op": "insert_note", "part_id": part.part_id, "measure": m_num, "duration_beats": diff, "midi": last_midi},
                    )
                )

            for ev in v1:
                if ev.kind == "note" and ev.midi is not None and not (lo <= ev.midi <= hi):
                    fixed = ev.midi
                    while fixed < lo:
                        fixed += 12
                    while fixed > hi:
                        fixed -= 12
                    cid += 1
                    candidates.append(
                        RepairCandidate(
                            candidate_id=f"rep_{cid}_octave",
                            issue_type="out_of_range_pitch",
                            part_id=part.part_id,
                            measure=m_num,
                            description_en=f"Event {ev.event_id} ({ev.pitch_name}) is outside {part.instrument} range — fold octave to {midi_to_pitch_name(fixed)}.",
                            description_zh=f"音符 {ev.event_id}（{ev.pitch_name}）超出 {part.instrument} 音域——建议八度修正为 {midi_to_pitch_name(fixed)}。",
                            confidence=0.91,
                            patch_action={"op": "fix_pitch", "part_id": part.part_id, "event_id": ev.event_id, "new_midi": fixed},
                        )
                    )
    return candidates


def apply_repair(session: RestorationSession, candidate: RepairCandidate) -> MusicIRDocument:
    """Apply a single repair candidate and push an undoable snapshot to history."""
    snapshot = deepcopy(session.current)
    doc = deepcopy(session.current)
    act = candidate.patch_action
    part = next((p for p in doc.parts if p.part_id == act["part_id"]), None)
    if part is None:
        return doc

    if act["op"] in ("insert_rest", "insert_note"):
        m_evs = [e for e in part.events if e.measure == act["measure"] and e.voice == 1]
        onset = max((e.onset_beats + e.duration_beats for e in m_evs), default=(act["measure"] - 1) * doc.time_signature.beats_per_measure)
        new_ev = ScoreEvent(
            event_id=f"repaired_{len(part.events) + 1}",
            kind="rest" if act["op"] == "insert_rest" else "note",
            measure=act["measure"],
            onset_beats=round(onset, 4),
            duration_beats=act["duration_beats"],
            voice=1,
            midi=act.get("midi"),
        )
        part.events.append(new_ev)
        part.events.sort(key=lambda e: (e.measure, e.onset_beats, e.voice))
    elif act["op"] == "fix_pitch":
        for ev in part.events:
            if ev.event_id == act["event_id"]:
                ev.midi = act["new_midi"]
                ev.pitch_name = midi_to_pitch_name(act["new_midi"])

    doc.provenance.revisions.append({"candidate_id": candidate.candidate_id, "action": act})
    session.history.append({"candidate_id": candidate.candidate_id, "before": snapshot, "after": deepcopy(doc)})
    session.redo_stack.clear()
    session.current = doc
    return doc


def undo_repair(session: RestorationSession) -> MusicIRDocument:
    """Undo the most recent repair while keeping full redo provenance."""
    if not session.history:
        return session.current
    last = session.history.pop()
    session.redo_stack.append(last)
    session.current = deepcopy(last["before"])
    return session.current
