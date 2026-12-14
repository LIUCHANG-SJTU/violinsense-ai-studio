"""Note-name parsing: "A4", "F#3", "Bb3" -> frequency in Hz (equal temperament)."""
from __future__ import annotations

import re

import numpy as np

# semitone distance from A4 for each natural name
_NATURAL_OFFSET = {"C": -9, "D": -7, "E": -5, "F": -4, "G": -2, "A": 0, "B": 2}
_ACCIDENTAL = {"#": 1, "s": 1, "♯": 1, "b": -1, "f": -1, "♭": -1}

_PATTERN = re.compile(r"^([A-Ga-g])([#s♯b♭f]?)(-?\d+)$")


def note_to_hz(note: str, a4_hz: float = 440.0) -> float:
    """Parse a note name to frequency. Raises ValueError on bad input.

    Examples: A4 -> 440.0, C4 -> 261.63, F#3 -> 185.00, Bb3 -> 233.08.
    """
    m = _PATTERN.match(note.strip()) if note else None
    if not m:
        raise ValueError(
            f"invalid note name {note!r}; expected e.g. 'A4', 'F#3', 'Bb3'"
        )
    name, acc, octave = m.group(1).upper(), m.group(2), int(m.group(3))
    semitones = _NATURAL_OFFSET[name] + (_ACCIDENTAL.get(acc, 0) if acc else 0)
    semitones += (octave - 4) * 12
    return a4_hz * float(2.0 ** (semitones / 12.0))


def hz_to_note(freq: float, a4_hz: float = 440.0) -> str:
    """Nearest equal-tempered note name for a frequency."""
    if freq <= 0:
        raise ValueError("frequency must be positive")
    semitones = 12.0 * np.log2(freq / a4_hz)
    nearest = int(round(semitones))
    names = ["A", "A#", "B", "C", "C#", "D", "D#", "E", "F", "F#", "G", "G#"]
    octave = 4 + (nearest + 9) // 12   # +9: C starts the octave 3 semitones above A
    return f"{names[nearest % 12]}{octave}"
