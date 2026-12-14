"""ViolinSense acoustic pitch engine (V0.2).

Engine selection (auto, first available):
  1. librosa.pyin  — probabilistic YIN, best quality, needs numba.
  2. librosa.yin   — deterministic YIN + energy/periodicity voicing.
  3. numpy_yin     — pure-numpy YIN (no librosa), keeps Local Lite (CPU-only)
                     viable without heavy dependencies.

Default search range covers the violin: G3 (196 Hz) .. A6 (1760 Hz).
All functions take plain numpy arrays — no file I/O here.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

try:  # optional — engine degrades gracefully without librosa
    import librosa as _librosa
except Exception:  # pragma: no cover - depends on env
    _librosa = None

VIOLIN_FMIN_HZ = 196.0   # G3, lowest violin note
VIOLIN_FMAX_HZ = 1760.0  # A6, practical upper range


def cents_error(f_hz: float, target_hz: float) -> float:
    """Interval from ``target_hz`` to ``f_hz`` in cents."""
    if f_hz is None or f_hz <= 0 or target_hz <= 0:
        return float("nan")
    return 1200.0 * math.log2(f_hz / target_hz)


@dataclass
class PitchTrack:
    """Frame-level pitch track. ``f0`` is NaN where unvoiced."""

    times: np.ndarray           # (n_frames,) seconds
    f0: np.ndarray              # (n_frames,) Hz, NaN = unvoiced
    voiced: np.ndarray          # (n_frames,) bool
    confidence: np.ndarray      # (n_frames,) 0..1
    engine: str                 # e.g. "librosa.pyin"
    sample_rate: int
    hop_length: int
    frame_length: int

    @property
    def duration_sec(self) -> float:
        return float(self.times[-1]) if len(self.times) else 0.0

    @property
    def voiced_ratio(self) -> float:
        return float(np.mean(self.voiced)) if len(self.voiced) else 0.0

    def voiced_f0(self) -> np.ndarray:
        return self.f0[self.voiced & ~np.isnan(self.f0)]


# ---------------------------------------------------------------------------
# Pure-numpy YIN (de Cheveigné & Kawahara 2002)
# ---------------------------------------------------------------------------

def _cmnd_curve(frame: np.ndarray, threshold: float = 0.1) -> tuple[np.ndarray, int]:
    """CMND curve d'(tau) for one frame, plus the raw integer lag choice.

    d(tau) = e0 + e_tau - 2*acf(tau), computed via FFT autocorrelation.
    Lag choice: first dip below threshold, descended to its local minimum;
    global minimum otherwise. ``cmnd[0]`` is 1 by convention.
    """
    w = frame.size
    n_fft = 1 << int(np.ceil(np.log2(2 * w)))
    spec = np.fft.rfft(frame, n_fft)
    acf = np.fft.irfft(spec * np.conj(spec), n_fft)[:w]

    energy = np.cumsum(frame * frame)
    e0 = energy[-1]
    shifted = np.concatenate(([0.0], energy))          # sliding window energy
    e_tau = shifted[w:] - shifted[:w]

    d = np.maximum(e0 + e_tau - 2.0 * acf, 0.0)
    d[0] = 0.0
    cmnd = np.ones(w, dtype=np.float64)
    tau_range = np.arange(1, w)
    with np.errstate(divide="ignore", invalid="ignore"):
        cmnd[1:] = d[1:] * tau_range / np.maximum(np.cumsum(d[1:]), 1e-12)

    below = np.nonzero(cmnd[1:] < threshold)[0] + 1
    if below.size:
        tau = int(below[0])
        while tau + 1 < w and cmnd[tau + 1] < cmnd[tau]:
            tau += 1
    else:
        tau = int(np.argmin(cmnd[1:])) + 1
    return cmnd, tau


def _parabolic_shift(vals: np.ndarray, i: int) -> float:
    """Sub-sample refinement of a valley at index ``i``; shift in (-0.5, 0.5)."""
    if i <= 0 or i >= vals.size - 1:
        return 0.0
    a, b, c = vals[i - 1], vals[i], vals[i + 1]
    denom = a - 2.0 * b + c
    if abs(denom) < 1e-12:
        return 0.0
    return float(0.5 * (a - c) / denom)


def _numpy_yin(
    y: np.ndarray,
    sr: int,
    fmin: float,
    fmax: float,
    frame_length: int = 2048,
    hop_length: int = 256,
    threshold: float = 0.1,
) -> PitchTrack:
    """Pure-numpy YIN with RMS + periodicity based voicing.

    Uses librosa's ``center=True`` frame convention (zero-pad by
    frame_length//2 on both sides) so all engines share one time grid:
    frame i is centered at t = i * hop_length / sr.
    """
    if y.ndim > 1:  # mono mixdown
        axis = 0 if y.shape[0] < y.shape[-1] else -1
        y = y.mean(axis=axis)

    tau_min = max(2, int(sr / fmax))
    tau_max = min(frame_length // 2 - 1, int(sr / fmin))

    pad = frame_length // 2
    y = np.concatenate((np.zeros(pad, dtype=y.dtype), y, np.zeros(pad, dtype=y.dtype)))
    n_frames = 1 + (y.size - frame_length) // hop_length

    f0 = np.full(n_frames, np.nan)
    periodicity = np.zeros(n_frames)
    rms = np.zeros(n_frames)

    for i in range(n_frames):
        frame = y[i * hop_length : i * hop_length + frame_length].astype(np.float64)
        if frame.size < frame_length:
            break
        rms[i] = float(np.sqrt(np.mean(frame * frame)))
        cmnd, tau = _cmnd_curve(frame, threshold=threshold)
        if not (tau_min <= tau <= tau_max):
            continue
        tau_f = tau + _parabolic_shift(cmnd, tau)
        f0[i] = sr / tau_f
        periodicity[i] = max(0.0, min(1.0, 1.0 - cmnd[tau]))

    times = np.arange(n_frames) * hop_length / sr
    # voicing: audible enough AND reasonably periodic AND not a lag artifact
    rms_ref = np.median(rms[rms > 0]) if np.any(rms > 0) else 1.0
    voiced = (rms > 0.05 * rms_ref) & (periodicity > 0.6) & ~np.isnan(f0)
    f0 = np.where(voiced, f0, np.nan)
    confidence = np.where(voiced, periodicity, 0.0)

    return PitchTrack(
        times=times,
        f0=f0,
        voiced=voiced,
        confidence=confidence,
        engine="numpy_yin",
        sample_rate=sr,
        hop_length=hop_length,
        frame_length=frame_length,
    )


# ---------------------------------------------------------------------------
# librosa paths
# ---------------------------------------------------------------------------

def _librosa_pyin(
    y: np.ndarray, sr: int, fmin: float, fmax: float,
    frame_length: int = 2048, hop_length: int = 256,
) -> PitchTrack:
    if y.ndim > 1:
        axis = 0 if y.shape[0] < y.shape[-1] else -1
        y = y.mean(axis=axis)
    f0, voiced_flag, voiced_prob = _librosa.pyin(
        y, fmin=fmin, fmax=fmax, sr=sr,
        frame_length=frame_length, hop_length=hop_length, fill_na=np.nan,
    )
    times = np.arange(f0.size) * hop_length / sr  # center=True convention
    voiced = np.asarray(voiced_flag, dtype=bool)
    f0 = np.where(voiced, f0, np.nan)
    return PitchTrack(
        times=times, f0=f0, voiced=voiced,
        confidence=np.nan_to_num(np.asarray(voiced_prob), nan=0.0),
        engine="librosa.pyin", sample_rate=sr,
        hop_length=hop_length, frame_length=frame_length,
    )


def _librosa_yin(
    y: np.ndarray, sr: int, fmin: float, fmax: float,
    frame_length: int = 2048, hop_length: int = 256,
) -> PitchTrack:
    if y.ndim > 1:
        axis = 0 if y.shape[0] < y.shape[-1] else -1
        y = y.mean(axis=axis)
    f0 = _librosa.yin(
        y, fmin=fmin, fmax=fmax, sr=sr,
        frame_length=frame_length, hop_length=hop_length,
    )
    times = np.arange(f0.size) * hop_length / sr  # center=True convention
    # librosa.yin has no voicing flag — add RMS + periodicity sanity via numpy_yin
    fallback = _numpy_yin(y, sr, fmin, fmax, frame_length, hop_length)
    voiced = fallback.voiced & ~np.isnan(f0)
    f0 = np.where(voiced, f0, np.nan)
    return PitchTrack(
        times=times, f0=f0, voiced=voiced,
        confidence=np.where(voiced, fallback.confidence, 0.0),
        engine="librosa.yin", sample_rate=sr,
        hop_length=hop_length, frame_length=frame_length,
    )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

_EXTRACTORS = {
    "librosa.pyin": _librosa_pyin,
    "librosa.yin": _librosa_yin,
    "numpy_yin": _numpy_yin,
}

_AUTO_ORDER = ("librosa.pyin", "librosa.yin", "numpy_yin")


def available_engines() -> list[str]:
    """Engine names usable in this environment, best first."""
    out = []
    if _librosa is not None:
        try:
            _librosa.pyin(np.zeros(4096, dtype=np.float32), fmin=80.0, fmax=300.0, sr=22050)
            out += ["librosa.pyin", "librosa.yin"]
        except Exception:
            pass  # numba missing etc. — fall through to numpy
    out.append("numpy_yin")
    return out


def extract_pitch(
    y: np.ndarray,
    sr: int,
    fmin: float = VIOLIN_FMIN_HZ,
    fmax: float = VIOLIN_FMAX_HZ,
    engine: str = "auto",
) -> PitchTrack:
    """Extract a frame-level pitch track.

    ``engine``: "auto" (best available), or one of ``available_engines()``.
    """
    if engine == "auto":
        engine = available_engines()[0]
    if engine not in _EXTRACTORS:
        raise ValueError(f"unknown engine {engine!r}; valid: {sorted(_EXTRACTORS)}")
    y = np.asarray(y, dtype=np.float32).ravel()
    if y.size < 2048:
        raise ValueError(f"audio too short: {y.size} samples (need >= 2048)")
    if sr <= 0:
        raise ValueError("sample rate must be positive")
    if not (0 < fmin < fmax):
        raise ValueError("require 0 < fmin < fmax")
    return _EXTRACTORS[engine](y, sr, fmin, fmax)


# ---------------------------------------------------------------------------
# Summary metrics (backend API layer builds the final JSON from these)
# ---------------------------------------------------------------------------

@dataclass
class PitchSummary:
    n_frames: int
    n_voiced: int
    voiced_ratio: float
    mean_f0_hz: float | None = None
    median_f0_hz: float | None = None
    std_f0_hz: float | None = None
    mean_cents_error: float | None = None
    median_cents_error: float | None = None
    stable_frames_ratio_within_10cents: float = 0.0
    vibrato_detected: bool = False
    vibrato_rate_hz: float | None = None
    vibrato_extent_cents: float | None = None
    engine: str = ""
    notes: list[str] = field(default_factory=list)


def summarize_pitch(track: PitchTrack, target_hz: float) -> PitchSummary:
    """Summary statistics of a track against a reference frequency.

    Vibrato handling: the intonation center is the median over voiced
    frames; if a periodic modulation (typical vibrato 3-9 Hz, >= 15 cents
    peak-to-peak) is detected, it is reported separately and NOT counted
    as intonation error — expressive pitch motion is a feature, not a bug.
    """
    f0v = track.voiced_f0()
    n = len(track.times)
    summary = PitchSummary(
        n_frames=n,
        n_voiced=int(f0v.size),
        voiced_ratio=track.voiced_ratio,
        engine=track.engine,
    )
    if f0v.size == 0:
        summary.notes.append("no_voiced_frames")
        return summary

    cents = np.array([cents_error(f, target_hz) for f in f0v])
    finite = cents[np.isfinite(cents)]
    summary.mean_f0_hz = float(np.mean(f0v))
    summary.median_f0_hz = float(np.median(f0v))
    summary.std_f0_hz = float(np.std(f0v))
    if finite.size:
        summary.mean_cents_error = float(np.mean(finite))
        summary.median_cents_error = float(np.median(finite))
        summary.stable_frames_ratio_within_10cents = float(np.mean(np.abs(finite) <= 10.0))

    # vibrato estimation on the longest voiced segment, detrended by its median
    idx = np.nonzero(track.voiced & ~np.isnan(track.f0))[0]
    if idx.size >= 20:
        segments = np.split(idx, np.nonzero(np.diff(idx) != 1)[0] + 1)
        seg = max(segments, key=len)
        if seg.size >= 20:
            c = np.array([cents_error(track.f0[i], target_hz) for i in seg])
            c = c[np.isfinite(c)]
            detrended = c - np.median(c)
            extent = float(np.percentile(detrended, 95) - np.percentile(detrended, 5))
            dt = float(np.mean(np.diff(track.times[seg])))
            rate: float | None = None
            if detrended.size >= 16 and dt > 0:
                spec = np.abs(np.fft.rfft(detrended * np.hanning(detrended.size)))
                freqs = np.fft.rfftfreq(detrended.size, d=dt)
                band = (freqs >= 3.0) & (freqs <= 9.0)
                if np.any(band):
                    k = np.argmax(spec[band])
                    peak = freqs[band][k]
                    total = float(np.sum(spec[band])) + 1e-12
                    if spec[band][k] / total > 0.25:  # dominant periodic modulation
                        rate = float(peak)
            if rate is not None and extent >= 15.0:
                summary.vibrato_detected = True
                summary.vibrato_rate_hz = rate
                summary.vibrato_extent_cents = extent
    return summary
