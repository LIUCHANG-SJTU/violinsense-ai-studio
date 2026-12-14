"""Note name parsing: reference pitches (equal temperament, A4=440)."""
import math

import pytest

from engines.acoustic.notes import hz_to_note, note_to_hz


@pytest.mark.parametrize(
    "note,expected_hz",
    [
        ("A4", 440.0),
        ("C4", 261.6255653005986),
        ("F#3", 184.99721135581719),
        ("Bb3", 233.08188075904496),
        ("E5", 659.2551138257396),
    ],
)
def test_note_to_hz(note, expected_hz):
    assert math.isclose(note_to_hz(note), expected_hz, rel_tol=1e-9)


@pytest.mark.parametrize("bad", ["", "H4", "A", "a4x", "440", "A#"])
def test_note_to_hz_rejects(bad):
    with pytest.raises(ValueError):
        note_to_hz(bad)


def test_hz_to_note_roundtrip():
    for note, hz in [("A4", 440.0), ("C4", 261.6256), ("G3", 196.0), ("E6", 1318.51)]:
        assert hz_to_note(hz) == note
