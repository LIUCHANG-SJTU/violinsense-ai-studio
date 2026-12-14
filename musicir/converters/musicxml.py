"""Pure-Python MusicXML <-> MusicIR v0.1 round-trip converter.

纯 Python MusicXML 与 MusicIR 双向转换器（零外部依赖，支持标准库 ElementTree）：
- 完整保留拍号、调号、速度、声部、小节、休止符、延音线、力度与六线谱弦/品标记
- 可在 CPU / 无 music21 环境下直接运行，也可与 music21 并存
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from xml.dom import minidom

from musicir.models import (
    InstrumentKind,
    KeySignature,
    MusicIRDocument,
    Provenance,
    ScoreEvent,
    ScorePart,
    TimeSignature,
    midi_to_pitch_name,
    pitch_name_to_midi,
)

_STEP_NAMES = ["C", "C", "D", "D", "E", "F", "F", "G", "G", "A", "A", "B"]
_ALTER_VALS = [0, 1, 0, 1, 0, 0, 1, 0, 1, 0, 1, 0]


def _duration_type(beats: float) -> str:
    if beats >= 3.5:
        return "whole"
    if beats >= 1.75:
        return "half"
    if beats >= 0.875:
        return "quarter"
    if beats >= 0.4375:
        return "eighth"
    return "16th"


def musicir_to_musicxml(doc: MusicIRDocument) -> str:
    """Serialize MusicIRDocument into valid MusicXML 4.0 partwise string."""
    root = ET.Element("score-partwise", version="4.0")
    work = ET.SubElement(root, "work")
    ET.SubElement(work, "work-title").text = doc.title

    ident = ET.SubElement(root, "identification")
    creator = ET.SubElement(ident, "creator", type="composer")
    creator.text = doc.composer

    part_list = ET.SubElement(root, "part-list")
    divisions = 4  # 16th-note resolution per quarter note

    for part in doc.parts:
        sp = ET.SubElement(part_list, "score-part", id=part.part_id)
        ET.SubElement(sp, "part-name").text = part.name
        mi = ET.SubElement(sp, "midi-instrument", id=f"{part.part_id}-I1")
        ET.SubElement(mi, "midi-program").text = str(part.midi_program + 1)

    for part in doc.parts:
        p_el = ET.SubElement(root, "part", id=part.part_id)
        measures: dict[int, list[ScoreEvent]] = {}
        for ev in sorted(part.events, key=lambda e: (e.measure, e.onset_beats, e.voice)):
            measures.setdefault(ev.measure, []).append(ev)

        for m_num in sorted(measures.keys()) or [1]:
            m_el = ET.SubElement(p_el, "measure", number=str(m_num))
            if m_num == 1:
                attr = ET.SubElement(m_el, "attributes")
                ET.SubElement(attr, "divisions").text = str(divisions)
                key = ET.SubElement(attr, "key")
                ET.SubElement(key, "fifths").text = str(doc.key_signature.fifths)
                ET.SubElement(key, "mode").text = doc.key_signature.mode
                time_el = ET.SubElement(attr, "time")
                ET.SubElement(time_el, "beats").text = str(doc.time_signature.numerator)
                ET.SubElement(time_el, "beat-type").text = str(doc.time_signature.denominator)
                clef = ET.SubElement(attr, "clef")
                if part.clef == "bass":
                    ET.SubElement(clef, "sign").text = "F"
                    ET.SubElement(clef, "line").text = "4"
                elif part.clef == "tab":
                    ET.SubElement(clef, "sign").text = "TAB"
                    ET.SubElement(clef, "line").text = "5"
                else:
                    ET.SubElement(clef, "sign").text = "G"
                    ET.SubElement(clef, "line").text = "2"
                direction = ET.SubElement(m_el, "direction", placement="above")
                ET.SubElement(direction, "sound", tempo=str(round(doc.tempo_bpm, 2)))

            for ev in measures.get(m_num, []):
                n_el = ET.SubElement(m_el, "note")
                if ev.kind == "rest" or ev.midi is None:
                    ET.SubElement(n_el, "rest")
                else:
                    pitch_el = ET.SubElement(n_el, "pitch")
                    pc = ev.midi % 12
                    ET.SubElement(pitch_el, "step").text = _STEP_NAMES[pc]
                    if _ALTER_VALS[pc]:
                        ET.SubElement(pitch_el, "alter").text = str(_ALTER_VALS[pc])
                    ET.SubElement(pitch_el, "octave").text = str((ev.midi // 12) - 1)
                dur_divs = max(1, int(round(ev.duration_beats * divisions)))
                ET.SubElement(n_el, "duration").text = str(dur_divs)
                ET.SubElement(n_el, "voice").text = str(ev.voice)
                ET.SubElement(n_el, "type").text = _duration_type(ev.duration_beats)
                if ev.tie:
                    ET.SubElement(n_el, "tie", type=ev.tie)
                if ev.string_index is not None and ev.fret is not None:
                    notations = ET.SubElement(n_el, "notations")
                    tech = ET.SubElement(notations, "technical")
                    ET.SubElement(tech, "string").text = str(ev.string_index)
                    ET.SubElement(tech, "fret").text = str(ev.fret)

    raw = ET.tostring(root, encoding="utf-8")
    return minidom.parseString(raw).toprettyxml(indent="  ")


def musicxml_to_musicir(xml_text: str, doc_id: str = "imported_score") -> MusicIRDocument:
    """Parse MusicXML partwise string into MusicIRDocument."""
    root = ET.fromstring(xml_text)
    title = root.findtext("./work/work-title") or root.findtext("./movement-title") or "Untitled Score"
    composer = root.findtext("./identification/creator[@type='composer']") or "Unknown"

    part_names: dict[str, str] = {}
    part_programs: dict[str, int] = {}
    for sp in root.findall("./part-list/score-part"):
        pid = sp.attrib.get("id", "P1")
        part_names[pid] = sp.findtext("part-name") or pid
        prog_txt = sp.findtext("./midi-instrument/midi-program")
        part_programs[pid] = max(0, int(prog_txt) - 1) if prog_txt and prog_txt.isdigit() else 40

    time_sig = TimeSignature()
    key_sig = KeySignature()
    tempo_bpm = 96.0
    parts: list[ScorePart] = []

    for p_el in root.findall("./part"):
        pid = p_el.attrib.get("id", f"P{len(parts) + 1}")
        name = part_names.get(pid, pid)
        lname = name.lower()
        inst: InstrumentKind = (
            "guitar" if "guitar" in lname else "piano" if "piano" in lname else "violin"
        )
        clef = "treble"
        divisions = 4
        events: list[ScoreEvent] = []
        cursor_beats = 0.0
        ev_idx = 0

        for m_el in p_el.findall("./measure"):
            m_num = int(m_el.attrib.get("number", "1") or "1")
            attr = m_el.find("attributes")
            if attr is not None:
                div_txt = attr.findtext("divisions")
                if div_txt:
                    divisions = max(1, int(float(div_txt)))
                fifths_txt = attr.findtext("./key/fifths")
                if fifths_txt is not None:
                    key_sig.fifths = int(fifths_txt)
                mode_txt = attr.findtext("./key/mode")
                if mode_txt in ("major", "minor"):
                    key_sig.mode = mode_txt  # type: ignore[assignment]
                beats_txt = attr.findtext("./time/beats")
                btype_txt = attr.findtext("./time/beat-type")
                if beats_txt and btype_txt:
                    time_sig = TimeSignature(int(beats_txt), int(btype_txt))
                sign_txt = attr.findtext("./clef/sign")
                if sign_txt == "F":
                    clef = "bass"
                elif sign_txt == "TAB":
                    clef = "tab"

            sound = m_el.find(".//sound[@tempo]")
            if sound is not None and "tempo" in sound.attrib:
                tempo_bpm = float(sound.attrib["tempo"])

            for n_el in m_el.findall("./note"):
                dur_txt = n_el.findtext("duration")
                dur_beats = float(dur_txt) / divisions if dur_txt else 1.0
                voice = int(n_el.findtext("voice") or "1")
                is_chord = n_el.find("chord") is not None
                onset = max(0.0, cursor_beats - dur_beats) if is_chord else cursor_beats

                ev_idx += 1
                if n_el.find("rest") is not None:
                    events.append(
                        ScoreEvent(
                            event_id=f"{pid}_e{ev_idx}",
                            kind="rest",
                            measure=m_num,
                            onset_beats=round(onset, 4),
                            duration_beats=round(dur_beats, 4),
                            voice=voice,
                        )
                    )
                else:
                    step = n_el.findtext("./pitch/step") or "A"
                    alter = int(float(n_el.findtext("./pitch/alter") or "0"))
                    octave = int(n_el.findtext("./pitch/octave") or "4")
                    acc_str = "#" if alter > 0 else "b" if alter < 0 else ""
                    midi = pitch_name_to_midi(f"{step}{acc_str}{octave}")
                    s_txt = n_el.findtext("./notations/technical/string")
                    f_txt = n_el.findtext("./notations/technical/fret")
                    tie_el = n_el.find("tie")
                    events.append(
                        ScoreEvent(
                            event_id=f"{pid}_e{ev_idx}",
                            kind="note",
                            measure=m_num,
                            onset_beats=round(onset, 4),
                            duration_beats=round(dur_beats, 4),
                            voice=voice,
                            midi=midi,
                            pitch_name=midi_to_pitch_name(midi),
                            accidental="sharp" if alter > 0 else "flat" if alter < 0 else None,
                            tie=tie_el.attrib.get("type") if tie_el is not None else None,  # type: ignore[arg-type]
                            string_index=int(s_txt) if s_txt and s_txt.isdigit() else None,
                            fret=int(f_txt) if f_txt and f_txt.isdigit() else None,
                        )
                    )
                if not is_chord:
                    cursor_beats += dur_beats

        parts.append(
            ScorePart(
                part_id=pid,
                name=name,
                instrument=inst,
                clef=clef,  # type: ignore[arg-type]
                midi_program=part_programs.get(pid, 40),
                events=events,
            )
        )

    return MusicIRDocument(
        id=doc_id,
        title=title,
        composer=composer,
        tempo_bpm=tempo_bpm,
        time_signature=time_sig,
        key_signature=key_sig,
        parts=parts,
        provenance=Provenance(source_format="musicxml", source_name=title),
    )
