"""Note-level pitch-center / vibrato / glide analysis (V0.6 C1 Performance Intelligence base).

EN: Pure-numpy, deterministic analysis of ONE note's F0 series against a
    reference frequency. Input is a frame-level pitch series (already
    extracted by engines/acoustic — this module never touches audio or files):
      - cents deviation series: 1200 * log2(f0 / ref_hz);
      - steady-state window: drops the first ONSET_TRIM_SEC (attack) and the
        last RELEASE_TRIM_SEC (release);
      - pitch center: median of steady-state cents (vibrato-robust intonation);
      - cents RMS over the steady-state window (raw deviation about ref_hz,
        plus a second RMS about the detected center);
      - vibrato: periodic modulation of the DETRENDED steady cents — rFFT peak
        inside 4-9 Hz whose robust peak-to-peak extent exceeds 15 cents;
      - glide: continuous one-way motion inside the onset window whose net
        change exceeds 80 cents (small counter-movement allowed for noise).
    No I/O, no RNG, no global state: identical inputs always produce an
    identical dict. Relationships/consumers: mirrored by
    backend/app/api/expression.py (POST /api/v1/expression/analyze).

ZH: 音符级音准中心/揉弦/滑音分析引擎(V0.6 C1 表现力智能基础)。输入单音的
    帧级 F0 序列与参考频率(音高提取由 engines/acoustic 负责, 本模块不接触
    音频与文件):
      - 音分偏差序列: 1200 * log2(f0 / ref_hz);
      - 稳态段: 去除前 80ms 起音与末 50ms 收音;
      - 音高中心: 稳态音分中位数(抗揉弦的音准度量);
      - 音分偏差 RMS: 稳态段对 ref_hz 的 RMS, 另附对中心的 RMS;
      - 揉弦: 稳态段去趋势后 rFFT 主峰落在 4-9Hz 且鲁棒峰峰幅度 >15 音分;
      - 滑音: 起音窗内连续单向变化 >80 音分(允许少量噪声反向位移)。
    全纯函数、无 I/O、无随机源, 同输入必得同输出; 由
    backend/app/api/expression.py 端点镜像消费。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

ENGINE_ID = "expression.pitch_center.v1"

# --- Structural windows (task spec: 80 ms onset / 50 ms release trim) -------
ONSET_TRIM_SEC = 0.08     # 前端起音瞬态不参与稳态统计
RELEASE_TRIM_SEC = 0.05   # 末尾收音/衰减不参与稳态统计

# --- Vibrato gates (任务规格: 主峰 4-9Hz, 幅度 >15 cents) --------------------
VIBRATO_RATE_MIN_HZ = 4.0
VIBRATO_RATE_MAX_HZ = 9.0
VIBRATO_MIN_EXTENT_CENTS = 15.0
# Hann 窗把单频能量摊到主瓣 3-4 个 bin 上, 纯调制的主峰占带内能量约 0.4-0.6;
# 0.25 挡住宽带噪声/非周期漂移被误报为揉弦。
VIBRATO_MIN_DOMINANCE = 0.25
VIBRATO_MIN_STEADY_SEC = 0.5    # 至少覆盖带内最低速率的两个周期, 保证 FFT 分辨率
VIBRATO_MIN_STEADY_FRAMES = 16

# --- Glide gates (任务规格: 起音段连续单向 >80 cents) ------------------------
GLIDE_MIN_NET_CENTS = 80.0
# 允许 ≤10% 的反向位移(追踪噪声), 超过即不视为"连续单向"。
GLIDE_MAX_COUNTER_FRACTION = 0.10
GLIDE_MIN_FRAMES = 4


@dataclass(frozen=True)
class NotePitchAnalysis:
    """Immutable result of one note's pitch-series analysis.

    EN: Frozen dataclass — the API layer serializes it via ``to_dict()``.
    ZH: 冻结数据类; 端点层经 ``to_dict()`` 序列化为 JSON。
    """

    engine: str
    n_frames: int
    n_steady_frames: int
    steady_start_sec: float | None
    steady_end_sec: float | None
    cents_series: tuple[float, ...]          # full-length deviation vs ref_hz
    steady_cents: tuple[float, ...]          # deviation inside steady window
    pitch_center_cents: float | None         # steady median
    pitch_center_hz: float | None            # ref_hz * 2^(center/1200)
    cents_rms: float | None                  # RMS of steady cents vs ref_hz
    cents_rms_about_center: float | None     # RMS after removing the center
    vibrato_detected: bool
    vibrato_rate_hz: float | None
    vibrato_extent_cents: float | None       # robust p95-p5 of detrended cents
    vibrato_peak_dominance: float            # peak / band-total spectral share
    glide_detected: bool
    glide_direction: str | None              # "up" | "down" | None
    glide_net_cents: float | None            # signed net change over onset
    notes: tuple[str, ...] = field(default=())

    def to_dict(self) -> dict:
        """JSON-ready dict (tuples → lists, numpy scalars → floats).

        ZH: 输出可直接 JSON 序列化的 dict(元组转列表, numpy 标量转 float)。
        """
        return {
            "engine": self.engine,
            "n_frames": self.n_frames,
            "n_steady_frames": self.n_steady_frames,
            "steady_start_sec": _plain(self.steady_start_sec),
            "steady_end_sec": _plain(self.steady_end_sec),
            "cents_series": [_plain(c) for c in self.cents_series],
            "steady_cents": [_plain(c) for c in self.steady_cents],
            "pitch_center_cents": _plain(self.pitch_center_cents),
            "pitch_center_hz": _plain(self.pitch_center_hz),
            "cents_rms": _plain(self.cents_rms),
            "cents_rms_about_center": _plain(self.cents_rms_about_center),
            "vibrato_detected": self.vibrato_detected,
            "vibrato_rate_hz": _plain(self.vibrato_rate_hz),
            "vibrato_extent_cents": _plain(self.vibrato_extent_cents),
            "vibrato_peak_dominance": _plain(self.vibrato_peak_dominance),
            "glide_detected": self.glide_detected,
            "glide_direction": self.glide_direction,
            "glide_net_cents": _plain(self.glide_net_cents),
            "notes": list(self.notes),
        }


def _plain(value):
    """numpy scalar → Python float/int; None passes through (JSON safety).

    ZH: numpy 标量转 Python 原生类型(None 透传), 保证 JSON 可序列化。
    """
    if value is None:
        return None
    if isinstance(value, (float, int)) and not isinstance(value, (np.floating, np.integer)):
        return value
    if isinstance(value, np.floating):
        return float(value)
    if isinstance(value, np.integer):
        return int(value)
    return value


# ---------------------------------------------------------------------------
# Validation (trust boundary — also used by the API layer via ValueError)
# 输入校验(信任边界 — 端点层也经 ValueError 复用)
# ---------------------------------------------------------------------------

def _as_float_array(name: str, values) -> np.ndarray:
    try:
        arr = np.asarray(values, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name}: not convertible to float ({exc})") from exc
    if arr.ndim != 1:
        raise ValueError(f"{name}: expected a 1-D series, got shape {arr.shape}")
    if arr.size == 0:
        raise ValueError(f"{name}: must be non-empty")
    if not np.all(np.isfinite(arr)):
        raise ValueError(f"{name}: all values must be finite (no NaN/Inf)")
    return arr


def _validate_inputs(f0_hz, times, ref_hz: float) -> tuple[np.ndarray, np.ndarray]:
    """Validate the series contract; return float64 arrays.

    EN: f0_hz must be positive & finite; times finite and strictly increasing
        (an arbitrary absolute start offset is allowed — windows are relative
        to ``times[0]``).
    ZH: f0_hz 必须为正且有限; times 有限且严格递增(允许任意绝对起始时刻 —
        窗口相对 times[0] 计算)。
    """
    f0 = _as_float_array("f0_hz", f0_hz)
    ts = _as_float_array("times", times)
    if f0.size != ts.size:
        raise ValueError(
            f"f0_hz and times must have equal length ({f0.size} vs {ts.size})"
        )
    if f0.size < 2:
        raise ValueError("need at least 2 frames to analyze a pitch series")
    if np.any(f0 <= 0.0):
        raise ValueError("f0_hz: all values must be > 0 Hz")
    if np.any(np.diff(ts) <= 0.0):
        raise ValueError("times: must be strictly increasing")
    if not math.isfinite(ref_hz) or ref_hz <= 0.0:
        raise ValueError("ref_hz: must be finite and > 0 Hz")
    return f0, ts


# ---------------------------------------------------------------------------
# Pure numeric helpers
# ---------------------------------------------------------------------------

def _linear_detrend(y: np.ndarray) -> np.ndarray:
    """Residual after removing the least-squares line (pure numpy).

    ZH: 去除最小二乘线性趋势后的残差(揉弦检测用, 防慢漂移抬升基线)。
    """
    n = y.size
    x = np.arange(n, dtype=np.float64)
    slope, intercept = np.polyfit(x, y, 1)
    return y - (slope * x + intercept)


def _robust_extent(detrended: np.ndarray) -> float:
    """Robust peak-to-peak modulation depth: p95 - p5 in cents.

    EN: Same semantics as engines/acoustic/pitch.py so vibrato extents stay
        comparable across engines; 5/95 percentiles reject clipping spikes.
    ZH: 与 engines/acoustic/pitch.py 同口径(跨引擎可比); 5/95 百分位抗削顶。
    """
    return float(np.percentile(detrended, 95) - np.percentile(detrended, 5))


def _parabolic_refine(magnitude: np.ndarray, k: int) -> float:
    """Sub-bin peak refinement; returns fractional bin index near ``k``.

    ZH: 抛物线亚 bin 峰值细化, 提升揉弦速率估计精度(确定性)。
    """
    if k <= 0 or k >= magnitude.size - 1:
        return float(k)
    a, b, c = float(magnitude[k - 1]), float(magnitude[k]), float(magnitude[k + 1])
    denom = a - 2.0 * b + c
    if abs(denom) < 1e-12:
        return float(k)
    delta = 0.5 * (a - c) / denom
    return float(k) + float(np.clip(delta, -0.5, 0.5))


@dataclass(frozen=True)
class _VibratoVerdict:
    detected: bool
    rate_hz: float | None
    extent_cents: float | None
    dominance: float


def _detect_vibrato(times: np.ndarray, cents: np.ndarray) -> _VibratoVerdict:
    """Periodic-modulation test on the detrended steady cents (rFFT, Hann).

    EN: Requires the peak of the 4-9 Hz band to dominate the band spectrum and
        the robust extent to exceed 15 cents. Uniform ``dt`` is assumed (frame
        hop of a pitch tracker); strongly non-uniform grids degrade the rate
        estimate (documented limitation, not silently corrected here).
    ZH: 要求 4-9Hz 带内主峰占带内谱主导且鲁棒幅度超阈值。假定帧间距近似均匀
        (音高跟踪器的 hop); 强非均匀网格会降低速率估计精度(如实披露的限制,
        不在此隐式重采样)。
    """
    no = _VibratoVerdict(False, None, None, 0.0)
    n = cents.size
    if n < VIBRATO_MIN_STEADY_FRAMES:
        return no
    duration = float(times[-1] - times[0])
    if duration < VIBRATO_MIN_STEADY_SEC:
        return no
    dt = duration / (n - 1)
    if dt <= 0.0:
        return no

    detrended = _linear_detrend(cents)
    extent = _robust_extent(detrended)

    windowed = detrended * np.hanning(n)
    magnitude = np.abs(np.fft.rfft(windowed))
    freqs = np.fft.rfftfreq(n, d=dt)
    band = (freqs >= VIBRATO_RATE_MIN_HZ) & (freqs <= VIBRATO_RATE_MAX_HZ)
    if not np.any(band):
        return no
    band_total = float(np.sum(magnitude[band]))
    if band_total <= 1e-12:
        return no
    band_bins = np.nonzero(band)[0]
    k_rel = int(np.argmax(magnitude[band]))
    k = int(band_bins[k_rel])
    k_fine = _parabolic_refine(magnitude, k)
    rate_hz = k_fine * (1.0 / (n * dt))
    dominance = float(magnitude[k]) / band_total

    detected = extent > VIBRATO_MIN_EXTENT_CENTS and dominance >= VIBRATO_MIN_DOMINANCE
    if detected:
        return _VibratoVerdict(True, float(rate_hz), extent, dominance)
    return _VibratoVerdict(False, None, None, dominance)


@dataclass(frozen=True)
class _GlideVerdict:
    detected: bool
    direction: str | None
    net_cents: float | None


def _detect_glide(cents_onset: np.ndarray) -> _GlideVerdict:
    """Continuous one-way onset motion with |net| > 80 cents → glide.

    EN: "Continuous one-way" is operationalized as: net change over the onset
        window exceeds the gate, and movement in the opposite direction stays
        within GLIDE_MAX_COUNTER_FRACTION of |net| (tracker jitter tolerance).
    ZH: "连续单向"的操作化定义: 起音窗净变化超过门限, 且与净方向相反的位移
        不超过 |net| 的 10%(容忍跟踪抖动)。
    """
    no = _GlideVerdict(False, None, None)
    n = cents_onset.size
    if n < GLIDE_MIN_FRAMES:
        return no
    net = float(cents_onset[-1] - cents_onset[0])
    if abs(net) <= GLIDE_MIN_NET_CENTS:
        return no
    diffs = np.diff(cents_onset)
    counter = float(np.sum(diffs[diffs > 0])) if net < 0 else float(-np.sum(diffs[diffs < 0]))
    if abs(counter) > GLIDE_MAX_COUNTER_FRACTION * abs(net):
        return no
    return _GlideVerdict(True, "up" if net > 0 else "down", net)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def analyze_note_pitch_series(
    f0_hz,
    times,
    ref_hz: float,
) -> dict:
    """Analyze one note's F0 series: center, RMS, vibrato, glide.

    EN: Deterministic pure function. ``f0_hz``/``times`` are equal-length 1-D
        series (Hz / seconds, times strictly increasing); ``ref_hz`` is the
        target frequency (e.g. 261.63 for C4). Returns a JSON-ready dict (see
        :class:`NotePitchAnalysis`); raises ``ValueError`` on invalid input.
    ZH: 确定性纯函数。``f0_hz``/``times`` 为等长一维序列(Hz / 秒, times 严格
        递增); ``ref_hz`` 为目标频率(如 C4 = 261.63)。返回可直接 JSON 序列化
        的 dict(字段见 :class:`NotePitchAnalysis`); 非法输入抛 ``ValueError``。
    """
    f0, ts = _validate_inputs(f0_hz, times, ref_hz)

    cents = 1200.0 * np.log2(f0 / float(ref_hz))
    t0, t_end = float(ts[0]), float(ts[-1])
    onset_mask = ts < t0 + ONSET_TRIM_SEC
    steady_mask = (ts >= t0 + ONSET_TRIM_SEC) & (ts <= t_end - RELEASE_TRIM_SEC)

    notes: list[str] = []
    steady_cents = cents[steady_mask]
    if steady_cents.size == 0:
        notes.append("no_steady_frames")
        center_c = None
        center_hz = None
        rms = None
        rms_center = None
        steady_start = None
        steady_end = None
    else:
        center_c = float(np.median(steady_cents))
        center_hz = float(ref_hz) * 2.0 ** (center_c / 1200.0)
        rms = float(np.sqrt(np.mean(steady_cents**2)))
        rms_center = float(np.sqrt(np.mean((steady_cents - center_c) ** 2)))
        steady_start = float(ts[steady_mask][0])
        steady_end = float(ts[steady_mask][-1])

    vib = _detect_vibrato(ts[steady_mask], steady_cents) if steady_cents.size else _VibratoVerdict(False, None, None, 0.0)
    glide = _detect_glide(cents[onset_mask]) if np.any(onset_mask) else _GlideVerdict(False, None, None)
    if not glide.detected and np.count_nonzero(onset_mask) < GLIDE_MIN_FRAMES:
        notes.append("onset_too_short_for_glide")

    analysis = NotePitchAnalysis(
        engine=ENGINE_ID,
        n_frames=int(f0.size),
        n_steady_frames=int(steady_cents.size),
        steady_start_sec=steady_start,
        steady_end_sec=steady_end,
        cents_series=tuple(float(c) for c in cents),
        steady_cents=tuple(float(c) for c in steady_cents),
        pitch_center_cents=center_c,
        pitch_center_hz=center_hz,
        cents_rms=rms,
        cents_rms_about_center=rms_center,
        vibrato_detected=vib.detected,
        vibrato_rate_hz=vib.rate_hz,
        vibrato_extent_cents=vib.extent_cents,
        vibrato_peak_dominance=vib.dominance,
        glide_detected=glide.detected,
        glide_direction=glide.direction,
        glide_net_cents=glide.net_cents,
        notes=tuple(notes),
    )
    return analysis.to_dict()
