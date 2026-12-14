"""MusicIR v0.1 core data structures (Python).

统一音乐中间表示（MusicIR v0.1）核心数据模型：
- 严格区分符号乐谱事件（ScoreEvent）与声学演奏音高偏差（PitchDeviation）
- 保留声部、拍号、调号、PPQ、有理数时值、升降号、连音、力度、指法及来源元数据
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from fractions import Fraction
from typing import Literal, Optional

InstrumentKind = Literal["violin", "piano", "guitar", "cello", "voice", "ensemble"]
ClefKind = Literal["treble", "bass", "alto", "tab"]
EventKind = Literal["note", "rest", "chord"]

_NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
_STEP_TO_SEMI = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def midi_to_pitch_name(midi: int) -> str:
    """Convert MIDI note number (69 -> A4) to canonical pitch name."""
    octave = (midi // 12) - 1
    return f"{_NOTE_NAMES[midi % 12]}{octave}"


def pitch_name_to_midi(name: str) -> int:
    """Parse pitch name like 'C4', 'F#5', 'Bb3' to MIDI integer."""
    s = name.strip()
    step = s[0].upper()
    rest = s[1:]
    alter = 0
    if rest.startswith("#"):
        alter = 1
        rest = rest[1:]
    elif rest.startswith("b"):
        alter = -1
        rest = rest[1:]
    octave = int(rest)
    return (octave + 1) * 12 + _STEP_TO_SEMI[step] + alter


@dataclass
class TimeSignature:
    numerator: int = 4
    denominator: int = 4

    @property
    def beats_per_measure(self) -> float:
        return self.numerator * (4.0 / self.denominator)


@dataclass
class KeySignature:
    fifths: int = 0
    mode: Literal["major", "minor"] = "major"


@dataclass
class ScoreEvent:
    event_id: str
    kind: EventKind
    measure: int
    onset_beats: float
    duration_beats: float
    voice: int = 1
    midi: Optional[int] = None
    pitch_name: Optional[str] = None
    duration_rational: Optional[str] = None
    accidental: Optional[Literal["sharp", "flat", "natural"]] = None
    tie: Optional[Literal["start", "stop", "continue"]] = None
    slur: Optional[Literal["start", "stop"]] = None
    dynamic: Optional[str] = None
    velocity: int = 80
    string_index: Optional[int] = None  # 1..6 (1 = highest string)
    fret: Optional[int] = None
    finger: Optional[int] = None
    bowing: Optional[Literal["up", "down"]] = None

    def __post_init__(self) -> None:
        if self.kind == "note" and self.midi is not None and not self.pitch_name:
            self.pitch_name = midi_to_pitch_name(self.midi)
        if not self.duration_rational and self.duration_beats > 0:
            frac = Fraction(self.duration_beats).limit_denominator(64)
            self.duration_rational = f"{frac.numerator}/{frac.denominator}"


@dataclass
class PitchDeviation:
    """Acoustic observation aligned against a score — kept separate from score events."""

    time_sec: float
    f0_hz: Optional[float]
    cents_offset: Optional[float]
    event_id: Optional[str] = None
    confidence: float = 1.0


@dataclass
class ScorePart:
    part_id: str
    name: str
    instrument: InstrumentKind = "violin"
    clef: ClefKind = "treble"
    midi_program: int = 40  # GM 40 = Violin
    events: list[ScoreEvent] = field(default_factory=list)


@dataclass
class Provenance:
    source_format: Literal["musicxml", "midi", "synthetic", "omr", "transcription", "arranged"] = "synthetic"
    source_name: str = "violinsense"
    license: str = "CC0-1.0"
    revisions: list[dict] = field(default_factory=list)


@dataclass
class MusicIRDocument:
    id: str
    title: str
    composer: str = "ViolinSense Lab"
    version: str = "0.1.0"
    ppq: int = 480
    tempo_bpm: float = 96.0
    time_signature: TimeSignature = field(default_factory=TimeSignature)
    key_signature: KeySignature = field(default_factory=KeySignature)
    parts: list[ScorePart] = field(default_factory=list)
    pitch_deviations: list[PitchDeviation] = field(default_factory=list)
    provenance: Provenance = field(default_factory=Provenance)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "MusicIRDocument":
        ts = data.get("time_signature") or {}
        ks = data.get("key_signature") or {}
        prov = data.get("provenance") or {}
        parts: list[ScorePart] = []
        for p in data.get("parts", []):
            events = [
                ScoreEvent(
                    event_id=e.get("event_id", f"ev_{i + 1}"),
                    kind=e.get("kind", "note"),
                    measure=int(e.get("measure", 1)),
                    onset_beats=float(e.get("onset_beats", 0.0)),
                    duration_beats=float(e.get("duration_beats", 1.0)),
                    voice=int(e.get("voice", 1)),
                    midi=e.get("midi"),
                    pitch_name=e.get("pitch_name"),
                    duration_rational=e.get("duration_rational"),
                    accidental=e.get("accidental"),
                    tie=e.get("tie"),
                    slur=e.get("slur"),
                    dynamic=e.get("dynamic"),
                    velocity=int(e.get("velocity", 80)),
                    string_index=e.get("string_index"),
                    fret=e.get("fret"),
                    finger=e.get("finger"),
                    bowing=e.get("bowing"),
                )
                for i, e in enumerate(p.get("events", []))
            ]
            parts.append(
                ScorePart(
                    part_id=p.get("part_id", "P1"),
                    name=p.get("name", "Part 1"),
                    instrument=p.get("instrument", "violin"),
                    clef=p.get("clef", "treble"),
                    midi_program=int(p.get("midi_program", 40)),
                    events=events,
                )
            )
        deviations = [
            PitchDeviation(
                time_sec=float(d["time_sec"]),
                f0_hz=d.get("f0_hz"),
                cents_offset=d.get("cents_offset"),
                event_id=d.get("event_id"),
                confidence=float(d.get("confidence", 1.0)),
            )
            for d in data.get("pitch_deviations", [])
        ]
        return cls(
            id=str(data.get("id", "score_import")),
            title=str(data.get("title", "Untitled Score")),
            composer=str(data.get("composer", "ViolinSense Lab")),
            version=str(data.get("version", "0.1.0")),
            ppq=int(data.get("ppq", 480)),
            tempo_bpm=float(data.get("tempo_bpm", 96.0)),
            time_signature=TimeSignature(
                numerator=int(ts.get("numerator", 4)),
                denominator=int(ts.get("denominator", 4)),
            ),
            key_signature=KeySignature(
                fifths=int(ks.get("fifths", 0)),
                mode=ks.get("mode", "major"),
            ),
            parts=parts,
            pitch_deviations=deviations,
            provenance=Provenance(
                source_format=prov.get("source_format", "synthetic"),
                source_name=prov.get("source_name", "violinsense"),
                license=prov.get("license", "CC0-1.0"),
                revisions=list(prov.get("revisions", [])),
            ),
        )

    def validate(self) -> list[str]:
        """Structural integrity checks on MusicIR v0.1 document."""
        errors: list[str] = []
        if not self.id:
            errors.append("missing document id")
        if self.ppq < 24:
            errors.append(f"ppq too small: {self.ppq}")
        if not (20 <= self.tempo_bpm <= 320):
            errors.append(f"tempo_bpm out of range: {self.tempo_bpm}")
        if not self.parts:
            errors.append("document has no parts")
        for p in self.parts:
            for ev in p.events:
                if ev.duration_beats <= 0:
                    errors.append(f"{p.part_id}/{ev.event_id}: non-positive duration")
                if ev.kind == "note" and ev.midi is None:
                    errors.append(f"{p.part_id}/{ev.event_id}: note missing midi pitch")
                if ev.midi is not None and not (0 <= ev.midi <= 127):
                    errors.append(f"{p.part_id}/{ev.event_id}: midi out of range {ev.midi}")
        return errors
