"""Audio analysis toolkit (G1 / Instrument Doctor foundation).

纯 numpy + stdlib 实现: 无 librosa/scipy 依赖, 无文件 IO, 无全局状态;
所有返回值为 Python 原生类型(dict/float/None), 可直接 JSON 序列化。
Pure numpy + stdlib: no librosa/scipy, no file IO, no global state. All
returned values are native Python types (dict/float/None), JSON-safe.

能力 / Capabilities
-------------------
analyze_audio            一揽子信号统计: duration/rms/peak/噪声底(最安静
                         10% 窗)/SNR/过零率/谱质心
tuning_deviation_cents   FFT 自相关基频 → 相对 ref_hz 的音分偏差
decay_envelope           分窗 RMS 包络 → 指数衰减时间常数 tau 估计

标度约定 / Scaling conventions
------------------------------
- 浮点输入假定已归一化到 [-1, 1](soundfile float 读取即满足)。
  Float input is assumed normalized to [-1, 1] (soundfile float reads).
- 整数输入按有符号 PCM 满幅解释: |v| <= 32767 → /32768 (int16),
  <= 2147483647 → /2^31 (int32), 否则 /2^63。列表输入走同一逻辑。
  Integer input is interpreted as signed PCM full scale by magnitude.
- 多通道 (n, ch) 数组按通道均值折叠为单声道。
  Multi-channel (n, ch) arrays are folded to mono by channel mean.

诚实边界 / Honest limits
------------------------
- 噪声底为 0(如精确数字静音)时 SNR 不可测 → 返回 None, 不伪造 inf。
  Zero noise floor makes SNR unmeasurable → None is returned, not inf.
- 自相关法对近似纯音可靠; 谐音丰富/复调信号可能出八度错(基频=整数倍
  周期)。Parity: octave errors remain possible on polyphonic input.
- 声学提示 ≠ 实体乐器诊断(琴弦/琴码/音柱状态需实体检查)。
  Acoustic hints are NOT physical instrument diagnostics.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

# 分窗长度 50ms: 对 20Hz–10kHz 信号既能分辨包络又不至于窗数爆炸
# 50 ms windowing: resolves envelopes while keeping window counts bounded.
_WINDOW_SEC = 0.05
# 谱质心帧长: 4096 @44.1kHz ≈ 93ms, 频率分辨率 ~10.8Hz
# Spectral centroid frame: 4096 samples ≈ 93 ms at 44.1 kHz.
_CENTROID_FRAME = 4096
# 噪声底取最安静 10% 窗的能量均值 RMS(比单一分位数更稳)
# Noise floor = energy-mean RMS of the quietest 10% of windows.
_NOISE_FLOOR_QUANTILE = 0.10
# 自相关峰清晰度阈值: 低于 r0 的 30% 视为无周期性(unvoiced)
# Autocorrelation clarity threshold: peak below 30% of r0 → unvoiced.
_MIN_CLARITY = 0.30
# 调音估计的基频搜索范围与最大分析时长(控内存/防误峰)
# f0 search range and analysis cap for tuning estimation.
_FMIN_HZ = 50.0
_FMAX_HZ = 5000.0
_MAX_TUNING_SECONDS = 8.0
# 衰减拟合的动态范围下限: 低于峰值窗 40dB 的窗不参与回归(噪声主导)
# Decay fit ignores windows > 40 dB below the peak window (noise-dominated).
_DECAY_FLOOR_DB = -40.0


def _check_sr(sample_rate: Any) -> int:
    """校验采样率为正有限数。Validate sample rate is a positive finite number."""
    sr = float(sample_rate)
    if not math.isfinite(sr) or sr <= 0:
        raise ValueError(f"sample_rate must be a positive finite number, got {sample_rate!r}")
    return int(sr)


def _to_mono_f64(pcm: Any) -> np.ndarray:
    """统一输入为单声道 float64; 整数按 PCM 满幅归一。

    Normalize any accepted input to mono float64; integer inputs are scaled
    by signed-PCM full scale (see module docstring for the magnitude rule).
    """
    x = np.asarray(pcm)
    if x.ndim == 0 or x.size == 0:
        raise ValueError("pcm must be a non-empty 1-D signal or (n, ch) array")
    if x.ndim > 2:
        raise ValueError(f"pcm must be 1-D or 2-D, got ndim={x.ndim}")
    if np.issubdtype(x.dtype, np.integer):
        peak = int(np.max(np.abs(x.astype(np.int64))))
        if peak <= np.iinfo(np.int16).max:
            scale = 32768.0
        elif peak <= np.iinfo(np.int32).max:
            scale = 2147483648.0
        else:
            scale = float(2 ** 63)
        x = x.astype(np.float64) / scale
    else:
        x = x.astype(np.float64)
    if x.ndim == 2:
        x = x.mean(axis=1)
    return np.ascontiguousarray(x, dtype=np.float64)


def _window_rms(x: np.ndarray, sr: int) -> tuple[float, np.ndarray, np.ndarray]:
    """非重叠分窗 RMS(累计和实现, O(n))。

    Non-overlapping windowed RMS via cumulative sums, O(n). Returns
    (window_seconds, rms_per_window, window_center_times_seconds).
    短于单窗的信号折叠为单一覆盖全信号的窗。
    Signals shorter than one window collapse into a single full-signal window.
    """
    n = int(x.size)
    win = max(1, min(int(round(_WINDOW_SEC * sr)), n))
    n_win = max(1, n // win)
    if n_win * win < n:
        # 尾部不足整窗 → 并入最后窗(用累计和逐窗精确求和, 尾窗长度不同)
        # Partial tail → fold into the last window via explicit boundaries.
        bounds = [i * win for i in range(1, n_win)] + [n]
        starts = [0] + bounds[:-1]
        sq = np.concatenate(([0.0], np.cumsum(x * x)))
        sums = np.array([sq[b - 1] - sq[s] for s, b in zip(starts, bounds)], dtype=np.float64)
        counts = np.array([b - s for s, b in zip(starts, bounds)], dtype=np.float64)
        win_rms = np.sqrt(sums / counts)
        win_eff = win
    else:
        # sq[k] = Σ x[0..k]²; 首窗减数须为 0 — starts-1 会出现 -1 负索引
        # (numpy 回绕到末元素), 故首窗单独拼接 0 减数。
        # sq[k] = Σ x[0..k]²; the first window's subtrahend must be 0 —
        # starts-1 yields index -1 (numpy wraps to the last element), so
        # prepend an explicit 0 instead.
        sq = np.concatenate(([0.0], np.cumsum(x * x)))
        ends = np.arange(1, n_win + 1, dtype=np.int64) * win
        starts = ends - win
        sub = np.concatenate(([0.0], sq[starts[1:] - 1]))
        win_rms = np.sqrt((sq[ends - 1] - sub) / float(win))
        win_eff = win
    times = (np.arange(n_win, dtype=np.float64) + 0.5) * (win_eff / float(sr))
    return win_eff / float(sr), win_rms, times


def _spectral_centroid(x: np.ndarray, sr: int) -> float | None:
    """谱质心(Hann 加权帧幅度谱的平均质心, 跳过 DC)。

    Spectral centroid: Hann-windowed magnitude-spectrum centroid averaged
    over FULL frames only (DC bin excluded). 零填充的部分帧会在窗尾非零处
    截断, 谱被边缘不连续污染 → 质心系统性偏移(实测 440Hz 正弦 +28Hz),
    故只取完整帧; 信号短于单帧时退化为覆盖全信号的单帧(无补零)。
    A zero-padded partial frame truncates the Hann at a non-zero value and
    biases the centroid (measured +28 Hz on a 440 Hz sine), so partial
    frames are excluded; signals shorter than one frame use a single
    unpadded frame. Returns None for silent input.
    """
    n = int(x.size)
    frame = min(_CENTROID_FRAME, max(64, n))
    n_full = n // frame
    if n_full == 0:
        frames = x.reshape(1, n)
    else:
        frames = x[:n_full * frame].reshape(n_full, frame)
    win = np.hanning(frames.shape[1])
    spec = np.abs(np.fft.rfft(frames * win, axis=1))
    freqs = np.fft.rfftfreq(frames.shape[1], d=1.0 / sr)
    mag = spec[:, 1:]                      # DC 不参与质心 / exclude DC bin
    denom = mag.sum(axis=1)
    ok = denom > 0.0
    if not bool(np.any(ok)):
        return None
    num = (mag * freqs[1:]).sum(axis=1)
    return float(np.mean(num[ok] / denom[ok]))


def analyze_audio(pcm: Any, sample_rate: Any) -> dict:
    """一揽子音频信号统计(时域 + 频域)。

    Overall signal statistics. 返回字段 / Returns:
      sample_rate, n_samples, duration_sec,
      rms, peak,
      noise_floor_rms   — 最安静 10% 窗的能量均值 RMS(噪声底)
      snr_ratio, snr_db — rms/噪声底; 噪声底为 0 或全静音 → None
      zero_crossing_rate          — 每样本过零率(0..1)
      zero_crossings_per_sec      — 每秒过零次数
      spectral_centroid_hz        — 谱质心; 全静音 → None

    整数输入按 PCM 满幅解释(见模块 docstring); 样本数 < 1 抛 ValueError。
    Integer inputs are PCM-scaled (module docstring); empty input raises.
    """
    x = _to_mono_f64(pcm)
    sr = _check_sr(sample_rate)
    n = int(x.size)

    rms = float(math.sqrt(float(np.mean(x * x))))
    peak = float(np.max(np.abs(x)))

    win_sec, win_rms, _ = _window_rms(x, sr)
    n_win = int(win_rms.size)
    k = max(1, int(round(_NOISE_FLOOR_QUANTILE * n_win)))
    quietest = np.sort(win_rms)[:k]
    noise_floor = float(math.sqrt(float(np.mean(quietest ** 2))))

    snr_ratio: float | None = None
    snr_db: float | None = None
    if noise_floor > 0.0 and rms > 0.0:
        snr_ratio = rms / noise_floor
        snr_db = 20.0 * math.log10(snr_ratio)

    # 过零: signbit 翻转计数(等价于符号变化, 与 +0/-0 表示无关)
    # Zero crossings via signbit flips (robust to signed-zero representation).
    crossings = int(np.count_nonzero(np.diff(np.signbit(x))))
    denom = max(1, n - 1)
    zcr = crossings / denom
    zcr_per_sec = crossings * (sr / denom)

    centroid = _spectral_centroid(x, sr)

    return {
        "sample_rate": sr,
        "n_samples": n,
        "duration_sec": n / float(sr),
        "rms": rms,
        "peak": peak,
        "noise_floor_rms": noise_floor,
        "snr_ratio": snr_ratio,
        "snr_db": snr_db,
        "zero_crossing_rate": zcr,
        "zero_crossings_per_sec": zcr_per_sec,
        "spectral_centroid_hz": centroid,
    }


def tuning_deviation_cents(
    pcm: Any,
    sample_rate: Any,
    ref_hz: Any,
    *,
    fmin: float = _FMIN_HZ,
    fmax: float = _FMAX_HZ,
    min_clarity: float = _MIN_CLARITY,
) -> float:
    """自相关基频估计 → 相对 ref_hz 的音分偏差。

    Autocorrelation f0 estimate → cents deviation from ref_hz:
        cents = 1200 * log2(f0 / ref_hz)

    实现: FFT 全信号自相关(O(n log n), 输入截断到前 8 秒控内存) +
    抛物线插值细化滞后; 峰清晰度低于 min_clarity × r0 → nan(unvoiced)。
    FFT-based full-signal autocorrelation (input capped at 8 s) with
    parabolic lag refinement; clarity below min_clarity × r0 → nan.

    返回 float('nan') 表示无可测周期音高(静音/噪声/过短)。
    Returns nan when no periodic pitch is measurable (silence/noise/too short).
    ref_hz 必须为正; fmin 必须小于 fmax, 否则 ValueError。
    """
    ref = float(ref_hz)
    if not math.isfinite(ref) or ref <= 0:
        raise ValueError(f"ref_hz must be a positive finite number, got {ref_hz!r}")
    if not (0.0 < fmin < fmax):
        raise ValueError(f"need 0 < fmin < fmax, got fmin={fmin}, fmax={fmax}")
    x = _to_mono_f64(pcm)
    sr = _check_sr(sample_rate)
    x = x - float(np.mean(x))          # 去直流, 防零滞后旁瓣 / remove DC
    cap = max(32, int(_MAX_TUNING_SECONDS * sr))
    if x.size > cap:
        x = x[:cap]
    n = int(x.size)
    if n < 32:
        return float("nan")
    energy = float(np.dot(x, x))
    if energy <= 0.0:
        return float("nan")

    lag_min = max(2, int(math.floor(sr / fmax)))
    lag_max = min(n // 2, int(math.ceil(sr / fmin)))
    if lag_max <= lag_min + 1:
        return float("nan")            # 信号过短, 容不下 fmin 的两个周期

    size = 1
    while size < 2 * n:
        size <<= 1
    spec = np.fft.rfft(x, size)
    ac = np.fft.irfft(spec * np.conj(spec), size)[:n]
    r0 = float(ac[0])
    seg = ac[lag_min:lag_max + 1]
    j = int(np.argmax(seg))
    peak_val = float(seg[j])
    if peak_val < min_clarity * r0:
        return float("nan")            # 无显著周期性 / no significant periodicity

    # 抛物线插值细化峰位(亚样本滞后), 提升音分精度到远小于 1 cent
    # Parabolic interpolation refines the lag to sub-sample precision.
    delta = 0.0
    if 0 < j < seg.size - 1:
        y0, y1, y2 = float(seg[j - 1]), float(seg[j]), float(seg[j + 1])
        denom = y0 - 2.0 * y1 + y2
        if denom < 0.0:                # 只有凹峰才做抛物线顶点
            delta = 0.5 * (y0 - y2) / denom
            delta = max(-1.0, min(1.0, delta))
    lag = (lag_min + j) + delta
    f0 = sr / lag
    return 1200.0 * math.log2(f0 / ref)


def decay_envelope(
    pcm: Any,
    sample_rate: Any,
    *,
    max_points: int = 512,
    floor_db: float = _DECAY_FLOOR_DB,
) -> dict:
    """分窗 RMS 包络 + 指数衰减时间常数估计。

    Windowed RMS envelope + exponential decay time-constant estimate.
    假设包络 ∝ exp(-t/tau): 对峰值窗之后、高于峰值 floor_db 的窗做
    ln(RMS)~t 线性回归, slope s → tau = -1/s; 无下降趋势(s >= 0,
    如持续音)或可拟合窗不足 3 个 → tau_sec/envelope 斜率均为 None。

    Returns:
      window_sec, n_windows,
      times_sec[], rms[]      — 包络(按 max_points 抽样返回, 拟合用全量)
      tau_sec                 — 衰减时间常数; 无衰减趋势 → None
      envelope_slope_per_sec  — ln(RMS) 对时间的回归斜率(带符号)
      envelope_db_per_sec     — RMS(dB) 每秒变化(带符号: 负=衰减, 正=增长)
    """
    if max_points < 1:
        raise ValueError(f"max_points must be >= 1, got {max_points}")
    x = _to_mono_f64(pcm)
    sr = _check_sr(sample_rate)
    win_sec, win_rms, times = _window_rms(x, sr)
    n_win = int(win_rms.size)

    tau: float | None = None
    slope: float | None = None
    peak_val = float(win_rms.max())
    if peak_val > 0.0:
        peak_i = int(np.argmax(win_rms))
        idx = np.arange(peak_i, n_win)
        rms_sub = win_rms[idx]
        t_sub = times[idx]
        positive = rms_sub > 0.0
        rms_pos = rms_sub[positive]
        t_pos = t_sub[positive]
        if rms_pos.size >= 3:
            rel_db = 20.0 * np.log10(rms_pos / peak_val)
            keep = rel_db >= floor_db
            if int(np.count_nonzero(keep)) >= 3:
                t_fit = t_pos[keep]
                # 时间跨度必须 > 1 窗, 否则回归无意义(退化直线)
                if float(t_fit[-1] - t_fit[0]) > win_sec:
                    slope = float(np.polyfit(t_fit, np.log(rms_pos[keep]), 1)[0])
                    # 持续音斜率≈0 不得伪报 tau: 拟合段内须有 >= 3dB 实际回落
                    # A sustained tone (slope ~ 0) must not fake a tau: require
                    # >= 3 dB of real predicted drop across the fitted span.
                    span = float(t_fit[-1] - t_fit[0])
                    if slope < -1e-9 and -slope * span >= math.log(10.0 ** (3.0 / 20.0)):
                        tau = -1.0 / slope

    stride = max(1, int(math.ceil(n_win / float(max_points))))
    return {
        "window_sec": win_sec,
        "n_windows": n_win,
        "times_sec": [float(t) for t in times[::stride]],
        "rms": [float(v) for v in win_rms[::stride]],
        "tau_sec": tau,
        "envelope_slope_per_sec": slope,
        "envelope_db_per_sec": None if slope is None else slope * (20.0 / math.log(10.0)),
    }
