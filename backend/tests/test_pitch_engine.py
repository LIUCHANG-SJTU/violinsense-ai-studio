"""Pitch engine ground-truth tests on synthetic audio.

Both the librosa path and the pure-numpy fallback must pass: the numpy
path is what Local Lite (no-numba CPU installs) will run in production.
"""
import io

import numpy as np
import pytest
import soundfile as sf

from engines.acoustic.feedback import make_feedback
from engines.acoustic.pitch import extract_pitch, summarize_pitch

SR = 22050


def _decode(wav: bytes) -> np.ndarray:
    y, _ = sf.read(io.BytesIO(wav), dtype="float32")
    return y


ENGINES = ["numpy_yin"]  # always present; librosa paths appended if usable


def _usable_engines():
    try:
        import librosa  # noqa: F401
        return ENGINES + ["librosa.pyin", "librosa.yin"]
    except Exception:
        return ENGINES


@pytest.fixture(scope="module", params=_usable_engines())
def engine(request):
    return request.param


def test_sine_440_center(engine, sine_440_wav):
    y = _decode(sine_440_wav)
    track = extract_pitch(y, SR, engine=engine)
    summary = summarize_pitch(track, 440.0)
    assert summary.voiced_ratio > 0.9
    assert abs(summary.median_cents_error) <= 3.0
    assert abs(summary.mean_cents_error) <= 5.0
    assert summary.stable_frames_ratio_within_10cents > 0.95


def test_sharp_443_detected(engine, sine_443_wav):
    """Playing A4 at 443 Hz must read ~+11.8 cents sharp, not 'in tune'."""
    y = _decode(sine_443_wav)
    track = extract_pitch(y, SR, engine=engine)
    summary = summarize_pitch(track, 440.0)
    assert summary.median_cents_error is not None
    assert abs(summary.median_cents_error - 11.76) <= 2.0


def test_vibrato_not_reported_as_error(engine, vibrato_440_wav):
    y = _decode(vibrato_440_wav)
    track = extract_pitch(y, SR, engine=engine)
    summary = summarize_pitch(track, 440.0)
    assert summary.vibrato_detected
    assert 3.0 <= summary.vibrato_rate_hz <= 9.0
    assert 25.0 <= summary.vibrato_extent_cents <= 80.0
    # the intonation CENTER stays near the target despite ±25 cents motion
    assert abs(summary.median_cents_error) <= 8.0


def test_octave_error(engine, sine_440_wav):
    """220 Hz against an A4 target must read -1200 cents (one octave flat)."""
    y = _decode(sine_440_wav)
    track = extract_pitch(y, SR, engine=engine)
    summary = summarize_pitch(track, 880.0)
    assert abs(summary.median_cents_error + 1200.0) <= 5.0


def test_silence_no_pitch(silence_wav):
    y = _decode(silence_wav)
    track = extract_pitch(y, SR, engine="numpy_yin")
    summary = summarize_pitch(track, 440.0)
    assert summary.n_voiced == 0
    verdict = make_feedback(summary, "A4")
    assert verdict.band == "no_pitch"


def test_short_audio_rejected():
    with pytest.raises(ValueError):
        extract_pitch(np.zeros(100, dtype=np.float32), SR)
