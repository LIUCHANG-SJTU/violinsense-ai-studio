"""VS-Expression: score-conditioned, uncertainty-aware expressive pitch analysis (V1.0 R5).

EN: Original research module (Agent S, VS-Expression). Reuses the accepted
    capabilities of ``engines/expression/pitch_center.py`` (deterministic
    detrend / robust extent / parabolic refinement / vibrato & glide gates)
    and the pure-numpy YIN of ``engines/acoustic/pitch.py`` (via import, both
    modules are NOT modified). This module adds, per note:

    1. Data-driven note-internal phase segmentation
       (attack → transition → steady → release) from the energy envelope +
       pitch-track stability, deterministic.
    2. Joint decomposition of the steady cents series.
    3. Asymmetric vibrato support (per-cycle up/down slopes; no pure-sine
       assumption for the time curve).
    4. Robustness: low SNR, additive noise, octave ambiguity (harmonic
       support check over candidate set), declared uncertainty per output.
    5. Optional MusicIR score conditioning (expected MIDI pitch) used as a
       prior to tighten the pitch center and disambiguate octaves
       (conditioned vs unconditional modes are reported separately).
    6. Uncertainty: WLS covariance for pitch center & vibrato parameters;
       95% CI; empirical coverage is checked in the benchmark (calibration
       is empirical, not theoretical).
    7. Dual mode: causal realtime (streaming, past-frames-only) vs offline
       (whole-note window). The accuracy gap between modes is measured in
       the benchmark and reported honestly, never hidden.

Math model (steady segment, cents domain c(t) = 1200 * log2(f0(t)/ref_hz)):
    c(t) = C + A * sin(2*pi*f_v*t + phi) + g(t) + eps(t)
    C      pitch center (cents),
    A      vibrato amplitude (cents); extent := p95-p5 of detrended cents,
    f_v    vibrato rate in [4, 9] Hz (rFFT band peak, parabolic refine),
    g(t)   portamento ramp (attack/transition only; one-way, |net| > 80 c),
    eps(t) residual noise, heteroscedastic; frame weights
           w_i = periodicity_i^2 * snr_factor_i (both in (0, 1]).
    Estimation:
      - linear detrend -> Hann rFFT -> band peak (sub-bin) -> rate f_v;
      - WLS fit X = [1, cos(2*pi*f_v*t), sin(2*pi*f_v*t)] with weights w_i;
        covariance = sigma_hat^2 * (X' W X)^-1, sigma_hat^2 = SSR/(n-3);
        pitch_center_std = sqrt(cov[0,0]); CI95 = C +/- 1.96 * std;
      - residual_noise_cents = std of (c - X beta_hat);
      - asymmetry: per vibrato cycle (adjacent extrema of the detrended,
        lightly smoothed series): up_slope / down_slope in cents/s;
        asymmetry_index = 2*(s_up - s_down) / (s_up + s_down), 0 = symmetric.
    Octave guard: the YIN lag choice is kept unless the odd multiples of
    f0/2 (f0/2, 3*f0/2, 5*f0/2 — bins that are NOT harmonics of f0) carry
    independent spectral evidence > OCTAVE_ODD_EVIDENCE_MIN of the frame
    peak, in which case the track is demoted one octave (a naive
    mean-over-harmonics score cannot discriminate a pure tone from its
    window leakage — this guard is the fix for that failure mode). No
    octave-up promotion: missing fundamentals keep their periodicity pitch.
    Score conditioning (expected_midi): equal-tempered prior f_et; a
    candidate is PRIOR-VALID if |1200*log2(f/f_et)| <= PRIOR_WINDOW_CENTS;
    octave choice restricted to prior-valid candidates (falling back to the
    harmonic-support winner with an explicit warning), and only frames whose
    cents lie inside the prior window enter the WLS (prior-gated refit).

Honest boundaries (诚实边界 — read before trusting any number):
  - Synthetic controlled signals with exact ground truth are the FIRST layer
    of evidence; the real MTG Vibrato Dataset (Zenodo 1016050, AGPL-v3) is
    used for vibrato detection/parameter cross-checks only (no per-note
    segmentation ground truth exists). Both layers are labelled as such.
  - CI95 assumes approximate normality and independent residuals; coverage
    is validated EMPIRICALLY on the synthetic grid (see benchmark), never
    claimed theoretically.
  - ``confidence`` is a heuristic exposure (periodicity x SNR factor), not a
    calibrated probability; the calibration claim covers the CI only.
  - Realtime mode uses a CAUSAL energy reference (running peak / absolute
    gate), which differs from the offline global-median gate; the resulting
    accuracy gap is measured and reported, not normalized away.
  - Non-uniform frame grids degrade the rate estimate (same documented
    limitation as pitch_center.py); no silent resampling.
  - Deterministic: no RNG, no I/O, no global state. Same input -> same dict.

ZH: VS-Expression 原创研究模块(Agent S)。复用 pitch_center.py 的已验收能力
    (确定性去趋势/鲁棒幅度/抛物线细化/揉弦与滑音门限)与 acoustic/pitch.py 的
    纯 numpy YIN(均经 import 复用, 不修改原模块)。新增: 音符内四阶段自动
    分割(能量包络+音高稳定性)、稳态段联合分解、非对称揉弦(逐周期上行/下行
    斜率, 不做纯正弦假设)、八度守卫(奇次倍频独立能量证据判别)、可选乐谱条件(MIDI 先验
    收紧音准中心+八度消歧)、WLS 协方差不确定性(std/95%CI)、实时因果与离线
    精细双模式(精度差异如实测量报告)。数学模型与诚实边界见上方英文说明;
    全模块无随机源、无 I/O, 同输入必得同输出。
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass

import numpy as np

# Reuse of accepted capabilities (import-only, no modification of sources).
# 复用已验收能力(import 方式, 不改动被复用模块的任何行为)。
from engines.acoustic.pitch import _cmnd_curve, _parabolic_shift
from engines.expression.pitch_center import (
    GLIDE_MAX_COUNTER_FRACTION,
    GLIDE_MIN_FRAMES,
    GLIDE_MIN_NET_CENTS,
    VIBRATO_MIN_DOMINANCE,
    VIBRATO_MIN_EXTENT_CENTS,
    VIBRATO_MIN_STEADY_FRAMES,
    VIBRATO_MIN_STEADY_SEC,
    VIBRATO_RATE_MAX_HZ,
    VIBRATO_RATE_MIN_HZ,
    _linear_detrend,
    _parabolic_refine,
    _plain,
    _robust_extent,
)

ENGINE_ID = "expression.vs_expression.v1"

# --- Framing defaults (chosen from sr at call time) -------------------------
FRAME_TARGET_SEC = 0.023   # ~23-32 ms window; enough periods for >= 80 Hz,
                           # small enough to track 4-9 Hz vibrato without
                           # excessive extent smearing (64 ms was tested and
                           # smeared ±40c @ 6 Hz by ~37%)
HOP_TARGET_SEC = 0.005     # 5 ms hop, typical pitch-tracker grid

# --- Segmentation gates (data-driven, deterministic) ------------------------
ACTIVE_RELATIVE_DB = 42.0     # active = within 42 dB of the run's peak level
ATTACH_ENERGY_MARGIN_DB = 12.0  # attack done when energy within 12 dB of median
PITCH_STABLE_CENTS = 40.0     # |Δcents| per frame below this = pitch stable
STABLE_RUN_FRAMES = 3         # stability must hold this many consecutive frames
RELEASE_ENERGY_MARGIN_DB = 14.0
MIN_NOTE_FRAMES = 6           # discard sub-30 ms "notes" (noise blips)
MIN_GAP_FRAMES = 2            # unvoiced gap >= 2 frames splits notes
MIN_STEADY_FRAMES = 4

# --- Octave / harmonic support ----------------------------------------------
OCTAVE_HARMONICS = 5          # h = 1..5 for support score
OCTAVE_ODD_EVIDENCE_MIN = 0.25  # odd-bin evidence (of peak) to demote one octave
VIOLIN_FMIN_HZ = 80.0         # wide support floor (G3 subharmonic checks)
VIOLIN_FMAX_HZ = 2200.0
GLIDE_SMOOTH_SEC = 0.18       # portamento smoothing ≈ one vibrato period
OCTAVE_OUTLIER_CENTS = 700.0  # frame >700c off note median = octave artifact

# --- Score conditioning prior -----------------------------------------------
PRIOR_WINDOW_CENTS = 100.0    # prior-valid = within ±100 cents of expected

# --- Uncertainty / realtime -------------------------------------------------
Z95 = 1.959963984540054       # two-sided 95% normal quantile
CONF_SNR_SCALE_DB = 30.0      # confidence SNR saturation point
REALTIME_ABS_GATE_DBFS = -60.0
REALTIME_PEAK_MARGIN_DB = 42.0


VALID_MODES = ("offline", "realtime")


# ---------------------------------------------------------------------------
# Input validation (trust boundary)
# 信任边界输入校验
# ---------------------------------------------------------------------------

def _validate_audio(audio, sample_rate) -> np.ndarray:
    """Validate mono waveform + sample rate; return float64 1-D array.

    ZH: 校验单声道波形与采样率, 返回 float64 一维数组(非法输入抛 ValueError)。
    """
    x = np.asarray(audio, dtype=np.float64)
    if x.ndim != 1:
        raise ValueError(f"audio: expected 1-D mono waveform, got shape {x.shape}")
    if x.size == 0:
        raise ValueError("audio: must be non-empty")
    if not np.all(np.isfinite(x)):
        raise ValueError("audio: all samples must be finite (no NaN/Inf)")
    if isinstance(sample_rate, bool) or not isinstance(sample_rate, (int, np.integer)):
        raise ValueError("sample_rate: must be an integer (Hz)")
    if sample_rate <= 0:
        raise ValueError("sample_rate: must be > 0 Hz")
    return x


def _validate_ref(ref_hz) -> float:
    if not isinstance(ref_hz, (int, float, np.floating, np.integer)) or isinstance(ref_hz, bool):
        raise ValueError("ref_hz: must be a number")
    ref = float(ref_hz)
    if not math.isfinite(ref) or ref <= 0.0:
        raise ValueError("ref_hz: must be finite and > 0 Hz")
    return ref


# ---------------------------------------------------------------------------
# Framing + per-frame features (deterministic pure numpy)
# 分帧与逐帧特征(确定性纯 numpy)
# ---------------------------------------------------------------------------

def _frame_params(sample_rate: int, frame_length=None, hop_length=None):
    """Resolve frame/hop sizes from sr (deterministic; power-of-two window).

    ZH: 由采样率确定窗长(2 的幂)与跳距; 显式传入值则优先。
    """
    if frame_length is None:
        target = max(64, int(round(sample_rate * FRAME_TARGET_SEC)))
        frame_length = 1 << int(math.ceil(math.log2(target)))
    else:
        frame_length = int(frame_length)
        if frame_length < 16:
            raise ValueError("frame_length: must be >= 16 samples")
    if hop_length is None:
        hop_length = max(1, int(round(sample_rate * HOP_TARGET_SEC)))
    else:
        hop_length = int(hop_length)
        if hop_length < 1:
            raise ValueError("hop_length: must be >= 1 sample")
    return frame_length, hop_length


def harmonic_support(magnitude: np.ndarray, freqs: np.ndarray, f_cand: float,
                     n_harmonics: int = OCTAVE_HARMONICS) -> float:
    """Harmonic support score S(f) in [0, 1] for one octave candidate.

    EN: S(f) = mean over h=1..H of max|X| in a +/-1-bin window at h*f,
        normalized by the frame spectral max. A pure tone at f scores ~1 at
        h=1 only; a missing fundamental still scores via its harmonics, while
        an octave-halved candidate loses the odd multiples and drops.
    ZH: 候选频率的谐波支持度: h=1..H 各在 h*f 处 ±1 bin 取局部最大幅度, 除以
        帧谱最大值后取均值。缺基音的信号靠泛音得分, 而错误降八度候选因奇次
        倍频缺失而得分下降 — 这是八度消歧的确定性依据。
    """
    peak = float(np.max(magnitude))
    if peak <= 0.0 or f_cand <= 0.0:
        return 0.0
    total = 0.0
    n_bins = magnitude.size
    df = float(freqs[1] - freqs[0]) if freqs.size > 1 else 1.0
    for h in range(1, n_harmonics + 1):
        k = int(round(h * f_cand / df))
        if k < 0 or k >= n_bins:
            continue
        lo = max(0, k - 1)
        hi = min(n_bins, k + 2)
        total += float(np.max(magnitude[lo:hi]))
    return total / (n_harmonics * peak)


def _octave_pick(magnitude: np.ndarray, freqs: np.ndarray, est: float) -> float:
    """Deterministic octave-down guard: demote to est/2 ONLY on odd evidence.

    EN: A true pitch one octave below ``est`` shows INDEPENDENT energy at the
        odd multiples of est/2 (est/2, 3*est/2, 5*est/2) — bins that are NOT
        harmonics of est. For a pure est-tone those bins hold only window
        leakage (~3% of peak), so mean(odd)/peak stays far below the gate and
        the YIN choice is kept (conservative; fixes the pure-tone flip that a
        naive mean-over-harmonics score could not discriminate). No octave-UP
        promotion: a missing fundamental keeps its periodicity pitch by
        convention (YIN lag already encodes it).
    ZH: 确定性降八度守卫: 仅当 est/2 的奇次倍频(est/2, 3est/2, 5est/2 — 这些
        不是 est 的谐波)存在独立能量证据时才降八度。纯 est 音在这些 bin 只有
        窗泄漏(约峰值的 3%), 远低于门限 → 保持 YIN 选择(保守; 修复朴素谐波
        均值分数无法区分纯音八度翻转的缺陷)。不做升八度提选: 缺基音按惯例
        保留周期性音高(YIN lag 已编码)。
    """
    peak = float(np.max(magnitude))
    if peak <= 0.0:
        return est
    df = float(freqs[1] - freqs[0]) if freqs.size > 1 else 1.0
    n_bins = magnitude.size

    def _binmag(f_c: float) -> float:
        k = int(round(f_c / df))
        if k < 1 or k >= n_bins:
            return 0.0
        lo = max(0, k - 1)
        return float(np.max(magnitude[lo:k + 2]))

    odd_lo = (_binmag(est / 2.0) + _binmag(1.5 * est) + _binmag(2.5 * est)) / (3.0 * peak)
    if odd_lo > OCTAVE_ODD_EVIDENCE_MIN and VIOLIN_FMIN_HZ <= est / 2.0 <= VIOLIN_FMAX_HZ:
        return est / 2.0
    return est


def _frame_features(x: np.ndarray, sample_rate: int, frame_length: int,
                    hop_length: int, ref_hz_hint: float,
                    octave_vote: bool = True) -> dict:
    """Per-frame features: rms_db, f0 (octave-disambiguated), periodicity,
    support scores. Deterministic; one rFFT + one cmnd per frame.

    EN: Octave guard per frame: the YIN choice is kept unless odd-bin evidence
        (see :func:`_octave_pick`) demands a one-octave demotion; support
        scores are recorded for the conditioning audit trail.
    ZH: 逐帧特征: rms_db、八度守卫后的 f0、周期性、谐波支持度。每帧一次 rFFT +
        一次 cmnd。八度处理: 默认保持 YIN 选择, 仅当奇次 bin 证据(见
        :func:`_octave_pick`)要求时降一个八度; 支持度分数留作条件模式审计。
    """
    pad = frame_length // 2
    padded = np.concatenate((np.zeros(pad), x, np.zeros(pad)))
    n_frames = 1 + (padded.size - frame_length) // hop_length
    tau_min = max(2, int(sample_rate / VIOLIN_FMAX_HZ))
    tau_max = min(frame_length // 2 - 1, int(sample_rate / VIOLIN_FMIN_HZ))

    rms = np.zeros(n_frames)
    f0_raw = np.full(n_frames, np.nan)
    f0 = np.full(n_frames, np.nan)
    periodicity = np.zeros(n_frames)
    sup = np.full((n_frames, 3), 0.0)  # [f0, 2*f0, f0/2]

    win = np.hanning(frame_length)
    for i in range(n_frames):
        frame = padded[i * hop_length: i * hop_length + frame_length]
        if frame.size < frame_length:
            n_frames = i
            break
        rms[i] = float(np.sqrt(np.mean(frame * frame)))
        n_fft = 1 << int(np.ceil(math.log2(2 * frame_length)))
        spec = np.fft.rfft(frame * win, n_fft)
        mag = np.abs(spec)
        freqs = np.fft.rfftfreq(n_fft, d=1.0 / sample_rate)
        cmnd, tau = _cmnd_curve(frame, threshold=0.1)
        if not (tau_min <= tau <= tau_max):
            continue
        tau_f = tau + _parabolic_shift(cmnd, tau)
        est = sample_rate / tau_f
        # FFT 峰值细化(R5 主代理, 探针 51479325 实证): YIN 抛物线细化在纯音
        # 上系统性偏高 +6~11c(YIN-vs-FFT 帧级中位差 +7.89c), CI 覆盖率因此
        # 0/24。Hann 窗 log-幅度抛物线峰值插值是标准低偏细化; 与 YIN 一致
        # (±50c 内)才采信, 不一致(八度跳/噪声)保持 YIN 值。
        # FFT peak refinement (R5 main agent, probe 51479325): YIN's parabolic
        # tau refinement reads systematically HIGH on pure tones (+6-11c;
        # median YIN-vs-FFT frame bias +7.89c), which collapsed CI coverage
        # to 0/24. Quadratic peak interpolation on the Hann-windowed
        # log-magnitude spectrum is the standard low-bias refinement;
        # accepted only when it agrees with YIN (±50c), else keep YIN.
        band = (freqs >= est * 0.94) & (freqs <= est * 1.06)
        if np.any(band):
            b_lo, b_hi = np.nonzero(band)[0][0], np.nonzero(band)[0][-1]
            k = b_lo + int(np.argmax(mag[b_lo:b_hi + 1]))
            if 0 < k < mag.size - 1:
                la, lb, lc = (math.log(mag[k - 1] + 1e-12),
                              math.log(mag[k] + 1e-12),
                              math.log(mag[k + 1] + 1e-12))
                denom = la - 2.0 * lb + lc
                if denom < -1e-9:
                    delta = 0.5 * (la - lc) / denom
                    f_fft = (k + max(-0.5, min(0.5, delta))) * sample_rate / n_fft
                    if abs(1200.0 * math.log2(f_fft / est)) <= 50.0:
                        est = f_fft
        f0_raw[i] = est
        periodicity[i] = min(1.0, max(0.0, 1.0 - cmnd[tau]))

        # Octave guard: keep YIN's choice unless odd-bin evidence demands a
        # one-octave demotion (see _octave_pick; vote off = ablation hook).
        # 八度守卫: 除非奇次 bin 证据要求降八度, 否则保持 YIN 选择
        # (见 _octave_pick; octave_vote=False 为消融开关)。
        sup[i, 0] = harmonic_support(mag, freqs, est)
        sup[i, 1] = harmonic_support(mag, freqs, est * 2.0)
        sup[i, 2] = harmonic_support(mag, freqs, est / 2.0)
        chosen = est
        if octave_vote:
            chosen = _octave_pick(mag, freqs, est)
        f0[i] = chosen

    rms_pos = rms[rms > 0]
    rms_ref = float(np.median(rms_pos)) if rms_pos.size else 1.0
    floor_db = 20.0 * math.log10(0.05 * rms_ref + 1e-12)
    rms_db = 20.0 * np.log10(np.maximum(rms, 1e-12))
    voiced = (rms_db > floor_db) & (periodicity > 0.6) & ~np.isnan(f0)
    times = np.arange(n_frames) * hop_length / sample_rate
    return {
        "times": times,
        "rms_db": rms_db[: n_frames],
        "f0_raw": f0_raw[: n_frames],
        "f0": np.where(voiced, f0, np.nan)[: n_frames],
        "periodicity": periodicity[: n_frames],
        "voiced": voiced[: n_frames],
        "support": sup[: n_frames],
        "ref_hz_hint": ref_hz_hint,
    }


# ---------------------------------------------------------------------------
# Note segmentation (offline, data-driven & deterministic)
# 音符分割(离线, 数据驱动且确定性)
# ---------------------------------------------------------------------------

def _note_runs(times: np.ndarray, f0: np.ndarray, rms_db: np.ndarray) -> list[tuple[int, int]]:
    """Split the frame series into note runs (voiced + active, gap-gated).

    EN: A frame is ACTIVE if its level is within ACTIVE_RELATIVE_DB of the
        global 95th-percentile level. Consecutive voiced+active frames form a
        run; gaps of >= MIN_GAP_FRAMES split runs; runs shorter than
        MIN_NOTE_FRAMES are discarded. Deterministic.
    ZH: 帧级音符切分: 电平距全局 95 分位电平 42dB 内视为有效; 连续有效帧为一段
        run, >=2 帧间隙切分, 过短 run(<6 帧)丢弃。全确定性。
    """
    active_pool = rms_db[rms_db > -120.0]
    if active_pool.size == 0:
        return []
    peak_db = float(np.percentile(active_pool, 95))
    active = rms_db > peak_db - ACTIVE_RELATIVE_DB
    ok = ~np.isnan(f0) & active
    runs: list[tuple[int, int]] = []
    i = 0
    n = ok.size
    while i < n:
        if ok[i]:
            j = i + 1
            gap = 0
            while j < n:
                if ok[j]:
                    gap = 0
                    j += 1
                elif gap + 1 < MIN_GAP_FRAMES:
                    gap += 1
                    j += 1
                else:
                    break
            end = j - gap
            if end - i >= MIN_NOTE_FRAMES:
                runs.append((i, end))
            i = j
        else:
            i += 1
    return runs


@dataclass(frozen=True)
class NotePhases:
    """Frame-index phase boundaries of one note (half-open [start, end)).

    ZH: 单音的四阶段帧索引边界(半开区间), times 可直接换算为秒。
    """

    start: int
    attack_end: int      # attack = [start, attack_end)
    transition_end: int  # transition = [attack_end, transition_end)
    release_start: int   # steady = [transition_end, release_start)
    end: int             # release = [release_start, end)


def _segment_phases(times: np.ndarray, f0: np.ndarray, rms_db: np.ndarray,
                    start: int, end: int) -> NotePhases:
    """Assign attack / transition / steady / release inside one note run.

    EN: attack ends when the smoothed level first comes within
        ATTACH_ENERGY_MARGIN_DB of the run's median level; transition ends
        after PITCH_STABLE_CENTS/frame stability holds for STABLE_RUN_FRAMES
        consecutive frames; release starts at the last frame (scanning from
        the end) still within RELEASE_ENERGY_MARGIN_DB of the median level.
        Every gate is local to the run → deterministic.
    ZH: attack 止于平滑电平首次进入 run 中位电平 12dB 内; transition 止于
        逐帧音高变化 <40 音分连续保持 3 帧; release 始于(自尾部向前扫)仍处
        中位电平 14dB 内的最后一帧。所有门限均取自该 run 内部 → 确定性。
    """
    seg_db = rms_db[start:end]
    med_db = float(np.median(seg_db))
    k = 3
    kernel = np.ones(min(k, seg_db.size)) / min(k, seg_db.size)
    smooth = np.convolve(seg_db, kernel, mode="same")

    # Attack: first frame close to the median level.
    # 起音: 平滑电平首次接近中位电平的帧。
    attack_end = 0
    for i in range(seg_db.size):
        if smooth[i] >= med_db - ATTACH_ENERGY_MARGIN_DB:
            attack_end = i
            break

    # Transition: wait for sustained pitch stability.
    # 过渡: 等待持续的音高稳定段。
    cents = np.full(seg_db.size, np.nan)
    idx = np.nonzero(~np.isnan(f0[start:end]))[0]
    ref = float(np.nanmedian(f0[start:end])) if idx.size else 1.0
    # 修正(R5 主代理, 真实数据 51480080 实证): 右侧必须按 idx 索引 — 旧版
    # 用整段 f0[start:end] 赋给 cents[idx], 跨度内有 NaN 帧(真实录音常态;
    # 合成夹具 100% 有声故从未触发)时形状不匹配崩溃。
    # Fix (R5 main agent, real-data job 51480080): the RHS must be indexed
    # by idx too — assigning the whole span's f0 to cents[idx] crashes on
    # any span containing NaN frames (normal for real recordings; the
    # 100%-voiced synthetic fixtures never hit it).
    cents[idx] = 1200.0 * np.log2(
        np.nan_to_num(f0[start:end][idx], nan=1.0) / max(ref, 1e-9))
    transition_end = attack_end
    stable = 0
    for i in range(attack_end, seg_db.size):
        if i > attack_end and idx.size and not math.isnan(cents[i]) and not math.isnan(cents[i - 1]):
            if abs(cents[i] - cents[i - 1]) < PITCH_STABLE_CENTS:
                stable += 1
            else:
                stable = 0
        if stable >= STABLE_RUN_FRAMES:
            transition_end = i - STABLE_RUN_FRAMES + 1
            break

    # Release: last frame near the median level, scanning from the end.
    # 收音: 自尾部向前扫描最后一个仍接近中位电平的帧。
    release_start = seg_db.size
    for i in range(seg_db.size - 1, -1, -1):
        if smooth[i] >= med_db - RELEASE_ENERGY_MARGIN_DB:
            release_start = i + 1
            break
    release_start = max(release_start, transition_end + 1)
    transition_end = min(transition_end, max(attack_end, release_start - 1))
    # 修正(R5 主代理, 探针 51478592 实证): attack/transition/release 是
    # run 内相对索引, 必须加 start 回绝对坐标系 — 旧版混用两个坐标系,
    # 第二个音符的稳态切片落在第一个音符的帧上(双音用例两音符输出
    # 逐字节相同 = 实锤)。实时路径(_finalize_current)本来就是绝对索引,
    # 此修使其两路径一致。
    # Fix (R5 main agent, probe 51478592): attack/transition/release are
    # run-relative and must be offset by start — the old code mixed the two
    # coordinate systems so note 2's steady slice landed on note 1's frames
    # (two notes produced byte-identical results). The realtime path already
    # used absolute indices; this makes both paths consistent.
    return NotePhases(start, start + attack_end, start + transition_end,
                      start + release_start, end)


# ---------------------------------------------------------------------------
# Asymmetric vibrato: per-cycle decomposition
# 非对称揉弦: 逐周期分解
# ---------------------------------------------------------------------------

def _find_extrema(y: np.ndarray, min_sep: int) -> list[int]:
    """Local-extremum indices (max/min alternating), enforcing min separation.

    EN: Light moving-average smoothing (window 3) then strict local extremum
        detection with alternating sign; consecutive extrema closer than
        ``min_sep`` frames are merged (the larger |value| wins).
    ZH: 先做窗长 3 的滑动平均, 再做严格局部极值检测(极大/极小交替); 间距小于
        min_sep 的相邻极值合并(保留绝对值更大者)。确定性。
    """
    if y.size < 3:
        return []
    kernel = np.ones(3) / 3.0
    s = np.convolve(y, kernel, mode="same")
    ext: list[int] = []
    for i in range(1, s.size - 1):
        if (s[i] >= s[i - 1] and s[i] > s[i + 1]) or (s[i] <= s[i - 1] and s[i] < s[i + 1]):
            if not (s[i - 1] == s[i] == s[i + 1]):
                ext.append(i)
    merged: list[int] = []
    for i in ext:
        if merged and i - merged[-1] < min_sep:
            if abs(s[i]) > abs(s[merged[-1]]):
                merged[-1] = i
        else:
            merged.append(i)
    return merged


@dataclass(frozen=True)
class VibratoCurve:
    """Per-cycle vibrato parameters (asymmetric support, no pure-sine assumption).

    ZH: 逐周期揉弦参数表(支持非对称波形, 不做纯正弦假设)。
    """

    times: tuple[float, ...]
    rate_hz: tuple[float, ...]
    extent_cents: tuple[float, ...]
    up_slope_cps: tuple[float, ...]     # cents per second, rising half-cycle
    down_slope_cps: tuple[float, ...]   # cents per second, falling half-cycle
    asymmetry_index: float | None

    def to_dict(self) -> dict:
        return {
            "times": [_plain(v) for v in self.times],
            "rate_hz": [_plain(v) for v in self.rate_hz],
            "extent_cents": [_plain(v) for v in self.extent_cents],
            "up_slope_cents_per_sec": [_plain(v) for v in self.up_slope_cps],
            "down_slope_cents_per_sec": [_plain(v) for v in self.down_slope_cps],
            "asymmetry_index": _plain(self.asymmetry_index),
        }


def _vibrato_time_curve(times: np.ndarray, detrended: np.ndarray,
                        rate_hz: float) -> VibratoCurve:
    """Estimate per-cycle rate / extent / up-down slopes of the vibrato.

    EN: Extrema of the smoothed detrended cents split the series into cycles;
        each adjacent extremum pair yields a half-cycle slope (cents/s), each
        full cycle (extremum i -> i+2) a rate 1/(t_{i+2}-t_i) and an extent
        (p95-p5 inside the cycle window). ``asymmetry_index`` compares mean
        up vs mean down slope across cycles: 0 = symmetric (pure-sine-like).
    ZH: 平滑去趋势序列的极值点切分周期; 相邻极值对给出半周期斜率(音分/秒),
        相隔两个极值给全周期速率 1/(t_{i+2}-t_i) 与幅度(周期窗内 p95-p5)。
        asymmetry_index 比较全周期平均上行/下行斜率: 0 = 对称(类纯正弦)。
    """
    empty = VibratoCurve((), (), (), (), (), None)
    if rate_hz <= 0 or times.size < 4:
        return empty
    min_sep = max(2, int(round(1.0 / (2.0 * VIBRATO_RATE_MAX_HZ) / float(np.median(np.diff(times))))))
    ext = _find_extrema(detrended, min_sep)
    if len(ext) < 3:
        return empty
    t_rates: list[float] = []
    t_ext: list[float] = []
    t_up: list[float] = []
    t_dn: list[float] = []
    t_mid: list[float] = []
    for i in range(len(ext) - 2):
        i0, i1, i2 = ext[i], ext[i + 1], ext[i + 2]
        dur = float(times[i2] - times[i0])
        if dur <= 0:
            continue
        t_rates.append(1.0 / dur)
        w = slice(i0, i2 + 1)
        t_ext.append(float(np.percentile(detrended[w], 95) - np.percentile(detrended[w], 5)))
        s01 = ((detrended[i1] - detrended[i0]) / float(times[i1] - times[i0])
               if times[i1] > times[i0] else 0.0)
        s12 = ((detrended[i2] - detrended[i1]) / float(times[i2] - times[i1])
               if times[i2] > times[i1] else 0.0)
        # 修正(R5 主代理, 探针 51479138 实证): 极值序列的起点相位因音符而异
        # (首个极值可能是峰也可能是谷) — 旧版按位置定 up/down(i0→i1 恒标
        # "上行")并把两段都取 abs, 结果两桶各装一半混合斜率, 非对称信息被
        # 抹平(mean_up 844 ≈ mean_dn 842, 真值 2.33×)。改为按斜率符号归类。
        # Fix (R5 main agent, probe 51479138): the starting phase of the
        # alternating extremum sequence varies per note (the first extremum
        # may be a peak OR a trough); classifying by position and taking
        # abs() mixed both slopes into each bucket. Classify by SIGN instead.
        if s01 >= 0.0:
            t_up.append(s01)
            t_dn.append(abs(s12))
        else:
            t_dn.append(abs(s01))
            t_up.append(s12)
        t_mid.append(float(times[i1]))
    if not t_rates:
        return empty
    mean_up = float(np.mean(t_up))
    mean_dn = float(np.mean(t_dn))
    denom = mean_up + mean_dn
    asym = (2.0 * (mean_up - mean_dn) / denom) if denom > 1e-9 else None
    return VibratoCurve(tuple(t_mid), tuple(t_rates), tuple(t_ext),
                        tuple(t_up), tuple(t_dn), asym)


# ---------------------------------------------------------------------------
# Joint decomposition + uncertainty (WLS)
# 联合分解与不确定性(加权最小二乘)
# ---------------------------------------------------------------------------

def _wls_cents_model(times: np.ndarray, cents: np.ndarray, rate_hz: float,
                     weights: np.ndarray) -> dict:
    """Weighted LS fit c(t) = C + A cos + B sin; returns params + covariance.

    EN: Design matrix [1, cos(2*pi*f_v*t), sin(2*pi*f_v*t)]; beta_hat solves
        (X'WX) beta = X'Wc; covariance = sigma_hat^2 (X'WX)^-1 with
        sigma_hat^2 = SSR_w / (n - 3). Falls back to the pseudo-inverse with
        a warning if singular (degenerate time grid). Deterministic.
    ZH: 加权最小二乘拟合 c(t) = C + A cos + B sin; 协方差 = σ̂²(X'WX)^{-1},
        σ̂² = 加权残差平方和/(n-3); 矩阵奇异时退回伪逆并给出警告(时间网格退化)。
        确定性。
    """
    warnings: list[str] = []
    n = cents.size
    tw = times - float(np.mean(times))
    omega = 2.0 * math.pi * rate_hz
    X = np.column_stack([np.ones(n), np.cos(omega * tw), np.sin(omega * tw)])
    W = np.maximum(weights, 1e-9)
    XTWX = X.T @ (X * W[:, None])
    XTWc = X.T @ (W * cents)
    try:
        beta = np.linalg.solve(XTWX, XTWc)
        cov = np.linalg.inv(XTWX)
        solved = True
    except np.linalg.LinAlgError:
        beta = np.linalg.pinv(XTWX) @ XTWc
        cov = np.linalg.pinv(XTWX)
        solved = False
        warnings.append("wls_singular_pinv_fallback")
    resid = cents - X @ beta
    dof = max(1, n - 3)
    ssr = float(np.sum(W * resid * resid) / float(np.sum(W)))
    sigma2 = ssr * (n / dof)
    center_std = float(math.sqrt(max(cov[0, 0] * sigma2, 0.0)))
    noise_std = float(np.std(resid))
    return {
        "center": float(beta[0]),
        "resid_std": noise_std,
        "center_std": center_std,
        "beta": beta,
        "solved": solved,
        "warnings": warnings,
    }


def _frame_snr_factor(times: np.ndarray, rms_db: np.ndarray, steady_idx: np.ndarray) -> np.ndarray:
    """Deterministic per-frame SNR factor in (0, 1] from local level headroom.

    EN: factor_i = clip((rms_db_i - noise_floor_db) / CONF_SNR_SCALE_DB, 0, 1)
        with noise_floor_db = global 5th percentile of voiced-frame levels.
        Frames near the noise floor get ~0 weight (weak-signal robustness).
    ZH: 由局部电平余量确定 (0,1] 的 SNR 因子: 噪声底取有声帧电平的 5 分位;
        接近噪声底的帧权重趋 0(弱信号鲁棒性)。确定性。
    """
    levels = rms_db[steady_idx]
    # 修正(R5 主代理, 探针 51479251 实证): 噪声底改为绝对 dBFS 地板。
    # 旧版取稳态帧自身 5 分位; 第一次修复改全帧 5 分位 — 但纯音符夹具
    # (无静音)上仍退化为音符自身电平 → 余量≈0 → conf 0.0009 且强弱反向
    # (强音 0.0009 < 弱音 0.0087)。相对地板在"clip 即音符"时原理性失效,
    # 改用模块既有绝对门 REALTIME_ABS_GATE_DBFS(-60 dBFS)作地板,
    # 离线/实时语义一致; 弱音(低电平)自然获得低权重。
    # Fix (R5 main agent, probe 51479251): use an ABSOLUTE dBFS floor.
    # Relative floors (steady-frames p5, then all-frames p5) both collapse
    # to the note's own level on note-only clips, giving headroom ≈ 0 and
    # inverted confidence. Reuse the module's existing absolute gate
    # REALTIME_ABS_GATE_DBFS (-60 dBFS) so offline and realtime agree.
    floor_db = REALTIME_ABS_GATE_DBFS
    return np.clip((rms_db[steady_idx] - floor_db) / CONF_SNR_SCALE_DB, 0.0, 1.0)


@dataclass(frozen=True)
class NoteResult:
    """One note's joint decomposition result (frozen; ``to_dict`` is the wire
    contract asserted by tests and consumed by the benchmark).

    ZH: 单音联合分解结果(冻结数据类; to_dict 为线格式, 由测试与基准共同断言)。
    """

    engine: str
    mode: str
    conditioning: str
    ref_hz: float
    note_id: int
    t_start: float
    t_end: float
    n_frames: int
    segments: dict
    pitch_center_cents: float | None
    pitch_center_hz: float | None
    pitch_center_std_cents: float | None
    pitch_center_ci95: tuple[float, float] | None
    confidence: float | None
    vibrato_detected: bool
    vibrato_rate_hz: float | None
    vibrato_rate_std_hz: float | None
    vibrato_extent_cents: float | None
    vibrato_extent_std_cents: float | None
    vibrato_time_curve: VibratoCurve | None
    portamento_events: tuple[dict, ...]
    residual_noise_cents: float | None
    octave_check: dict
    notes: tuple[str, ...]

    def to_dict(self) -> dict:
        """JSON-ready dict (exact contract; see backend/tests/test_vs_expression.py).

        ZH: 可 JSON 序列化 dict(契约由测试断言, 与基准脚本共用)。
        """
        ci = None
        if self.pitch_center_ci95 is not None:
            ci = [_plain(self.pitch_center_ci95[0]), _plain(self.pitch_center_ci95[1])]
        return {
            "engine": self.engine,
            "mode": self.mode,
            "conditioning": self.conditioning,
            "ref_hz": _plain(self.ref_hz),
            "note_id": int(self.note_id),
            "t_start": _plain(self.t_start),
            "t_end": _plain(self.t_end),
            "n_frames": int(self.n_frames),
            "segments": {k: (_plain(v[0]) if v else None, _plain(v[1]) if v else None)
                         for k, v in self.segments.items()},
            "pitch_center_cents": _plain(self.pitch_center_cents),
            "pitch_center_hz": _plain(self.pitch_center_hz),
            "pitch_center_std_cents": _plain(self.pitch_center_std_cents),
            "pitch_center_ci95": ci,
            "confidence": _plain(self.confidence),
            "vibrato_detected": self.vibrato_detected,
            "vibrato_rate_hz": _plain(self.vibrato_rate_hz),
            "vibrato_rate_std_hz": _plain(self.vibrato_rate_std_hz),
            "vibrato_extent_cents": _plain(self.vibrato_extent_cents),
            "vibrato_extent_std_cents": _plain(self.vibrato_extent_std_cents),
            "vibrato_time_curve": self.vibrato_time_curve.to_dict() if self.vibrato_time_curve else None,
            "portamento_events": [dict(e) for e in self.portamento_events],
            "residual_noise_cents": _plain(self.residual_noise_cents),
            "octave_check": dict(self.octave_check),
            "notes": list(self.notes),
        }


def _detect_portamento(times: np.ndarray, cents: np.ndarray,
                       phases: NotePhases) -> tuple[dict, ...]:
    """Portamento events inside attack+transition (reuses pitch_center gates).

    EN: On the attack+transition window: one-way net motion whose |net| exceeds
        GLIDE_MIN_NET_CENTS with counter-motion within
        GLIDE_MAX_COUNTER_FRACTION of |net| → one event with direction/net/
        time span. Same gate constants as the accepted pitch_center engine.
    ZH: 在起音+过渡窗内: 净单向位移超 80 音分、反向位移不超过净位移 10%(复用
        pitch_center 已验收门限)→ 记一个滑音事件(方向/净移/时间跨度)。
    """
    a0 = phases.start
    # 修正(R5 主代理, 探针 51479251 实证): 搜索窗止于"平滑后真正稳定"的
    # 位置, 而非 transition_end — 160c/0.15s 斜坡 = 34c/帧 < 40c 稳定门,
    # transition_end 落在斜坡中段, 窗口只剩 3 帧 < GLIDE_MIN_FRAMES=4 →
    # 0 事件(该缺陷在初始 10 败中即存在)。斜坡需要窗口跨到斜坡真正结束。
    # Fix (R5 main agent, probe 51479251): the glide window must extend to
    # where the SMOOTHED pitch actually settles, not transition_end — a
    # 160c/0.15s ramp moves 34c/frame, just under the 40c stability gate,
    # so transition_end landed mid-ramp leaving a 3-frame window
    # (< GLIDE_MIN_FRAMES=4) and zero events (defect present in the
    # original 10 failures).
    cap = min(max(phases.release_start, phases.transition_end + 1), phases.end)
    window = cents[a0:cap]
    # 八度离群帧先置 NaN(同 decompose_note 的 700c 门)再插值 — 边缘
    # padding 以端点值填充, 单帧子谐波伪影会经 padding 放大污染 net
    # (探针 51480041: smooth[-1] 被拖到 -1060c, net 从 +137 变 -1052)。
    # Octave outliers -> NaN before interpolation (same 700c gate as
    # decompose_note) — the edge padding replicates the endpoint value,
    # so a single subharmonic artifact gets amplified into the net
    # (probe 51480041: smooth[-1] dragged to -1060c, net +137 → -1052).
    wmed = float(np.nanmedian(window))
    window = np.where(np.abs(window - wmed) > OCTAVE_OUTLIER_CENTS,
                      np.nan, window)
    valid_pos = np.nonzero(~np.isnan(window))[0]
    if valid_pos.size < GLIDE_MIN_FRAMES:
        return ()
    dt = float(np.median(np.diff(times[a0:cap]))) if cap - a0 > 1 else 0.032
    win = max(3, int(round(GLIDE_SMOOTH_SEC / max(dt, 1e-3))))
    if win % 2 == 0:
        win += 1
    interp = np.interp(np.arange(window.size), valid_pos, window[valid_pos])
    if win > 1:
        pad = win // 2
        padded = np.concatenate((np.full(pad, interp[0]), interp,
                                 np.full(pad, interp[-1])))
        strides = padded.strides[0]
        smooth = np.median(np.lib.stride_tricks.as_strided(
            padded, shape=(interp.size, win),
            strides=(strides, strides)), axis=1)
    else:
        smooth = interp
    # 修正(R5 主代理, 探针 51479338/51479394 实证): 净移 = 平滑轨首尾差
    # (整个音符窗), 事件结束点 = 首次越过 80% 净移处(运动完成点)。
    # 前一版仍用 settle 帧算 net — hop=5ms 时 160c/0.15s 斜坡仅 5.3c/帧,
    # < 6c settle 门 → 一开始就"稳定", net 只剩 16c → 0 事件。滑音的诚实
    # 定义 = 音符内净单向位移; 反门限(counter)负责剔除往复振动。
    # Fix (R5 main agent, probes 51479338/51479394): net = end-to-start
    # difference of the smoothed track over the WHOLE note window; event
    # end = first crossing of 80% of the net (motion-completion point).
    # The previous revision still computed net at the settle frame — at
    # 5ms hop a 160c/0.15s ramp moves 5.3c/frame, below the 6c settle
    # gate, so it "settled" immediately and net collapsed to 16c.
    if smooth.size < GLIDE_MIN_FRAMES:
        return ()
    net = float(smooth[-1] - smooth[0])
    if abs(net) <= GLIDE_MIN_NET_CENTS:
        return ()
    signed = smooth - smooth[0]
    cross_at = 0.8 * net if net > 0 else 0.8 * net   # 0.8*net keeps sign
    cross = (np.nonzero(signed >= cross_at)[0] if net > 0
             else np.nonzero(signed <= cross_at)[0])
    end_i = int(cross[0]) if cross.size else smooth.size - 1
    diffs = np.diff(smooth[: end_i + 1])
    if net < 0:
        counter = float(np.sum(diffs[diffs > 0]))
    else:
        counter = float(-np.sum(diffs[diffs < 0]))
    if abs(counter) > GLIDE_MAX_COUNTER_FRACTION * abs(net):
        return ()
    return ({
        "direction": "up" if net > 0 else "down",
        "net_cents": _plain(net),
        "start_sec": _plain(float(times[a0])),
        "end_sec": _plain(float(times[a0 + end_i])),
    },)


def decompose_note(times: np.ndarray, f0: np.ndarray, rms_db: np.ndarray,
                   periodicity: np.ndarray, phases: NotePhases,
                   ref_hz: float, mode: str = "offline",
                   conditioning: str = "unconditional",
                   expected_hz: float | None = None,
                   note_id: int = 0,
                   octave_support: np.ndarray | None = None,
                   f0_raw: np.ndarray | None = None,
                   frame_overlap: float = 1.0) -> NoteResult:
    """Joint decomposition of one segmented note (pure function).

    EN: See module docstring for the math model. ``expected_hz`` (score
        conditioning) triggers the prior-gated octave choice + WLS refit;
        ``conditioning`` must honestly report which path ran.
    ZH: 单音联合分解(纯函数); 数学模型见模块文档。``expected_hz``(乐谱条件)
        触发先验门控的八度选择与 WLS 重拟合; ``conditioning`` 如实报告实际
        走的路径。
    """
    notes: list[str] = []
    steady_a = min(phases.transition_end, phases.end)
    steady_b = max(phases.release_start, steady_a + 1)
    idx = np.arange(steady_a, steady_b)
    idx = idx[~np.isnan(f0[idx])]
    if idx.size == 0:
        idx = np.arange(phases.start, phases.end)
        idx = idx[~np.isnan(f0[idx])]
        notes.append("no_steady_frames_used_full_run")
    if idx.size == 0:
        return NoteResult(ENGINE_ID, mode, conditioning, ref_hz, note_id,
                          float(times[phases.start]), float(times[phases.end - 1]),
                          int(phases.end - phases.start),
                          {"attack": None, "transition": None, "steady": None, "release": None},
                          None, None, None, None, None, False, None, None, None, None,
                          None, (), None, {}, ("empty_note",))

    cents = 1200.0 * np.log2(f0[idx] / ref_hz)

    # 八度离群帧剔除(R5 主代理, 探针 51480041 实证): 衰减尾帧上 YIN 可能
    # 锁定子谐波(f0 241.5→119.25Hz = -1057c), 单帧污染整窗统计。距音符
    # 中位 >700c 的帧剔除并计数(合法滑音 ≤300c、揉弦 ≤100c, 八度=1200c,
    # 700c 干净分离)。
    # Octave-outlier frame rejection (R5 main agent, probe 51480041): on
    # decay tails YIN can lock to the subharmonic (241.5→119.25Hz = -1057c)
    # and one such frame poisons whole-window statistics. Drop frames >700c
    # from the note median and count them (legit glides ≤300c, vibrato
    # ≤100c, an octave is 1200c — 700c separates cleanly).
    med_cents = float(np.nanmedian(cents))
    far = np.abs(cents - med_cents) > OCTAVE_OUTLIER_CENTS
    if np.any(far):
        notes.append(f"dropped_{int(np.count_nonzero(far))}_octave_outlier_frames")
        idx = idx[~far]
        cents = cents[~far]

    # --- Score conditioning: prior-determined octave + gated frame set -----
    # 乐谱条件: 先验决定八度 + 先验门控帧集
    octave_check: dict = {}
    if conditioning == "score" and expected_hz is not None:
        if f0_raw is None:
            notes.append("score_conditioning_no_raw_track")
        else:
            med_i = int(idx[idx.size // 2])
            est = float(f0_raw[med_i]) if med_i < f0_raw.size else math.nan
            if math.isnan(est):
                notes.append("score_octave_unresolved")
            else:
                if octave_support is not None and med_i < octave_support.shape[0]:
                    octave_check["support_f0"] = _plain(float(octave_support[med_i, 0]))
                    octave_check["support_2f0"] = _plain(float(octave_support[med_i, 1]))
                    octave_check["support_half_f0"] = _plain(float(octave_support[med_i, 2]))
                err = 1200.0 * math.log2(est / expected_hz)
                octave_check["yin_hz"] = _plain(est)
                octave_check["yin_vs_expected_cents"] = _plain(err)
                chosen = est
                if abs(err) > PRIOR_WINDOW_CENTS:
                    # YIN octave is prior-invalid: take the prior-valid sibling.
                    # YIN 八度与先验冲突: 取同族八度中先验有效者。
                    for cand in (est * 2.0, est / 2.0):
                        if abs(1200.0 * math.log2(cand / expected_hz)) <= PRIOR_WINDOW_CENTS:
                            chosen = cand
                            notes.append("score_octave_corrected")
                            break
                    else:
                        notes.append("score_octave_unresolved")
                ratio = chosen / est
                if abs(ratio - 1.0) > 1e-9 and f0_raw.size == f0.size:
                    # Conditioning TRUSTS the score for the octave: rebuild the
                    # whole track from the raw YIN lag at the chosen octave.
                    # 条件模式在八度上信任乐谱: 由原始 YIN lag 按选定八度重建音高轨。
                    f0 = np.where(np.isnan(f0_raw), np.nan, f0_raw * ratio)
                    cents = 1200.0 * np.log2(f0[idx] / ref_hz)
                octave_check["chosen_hz"] = _plain(chosen)

    # --- Prior gating of the WLS frame set (conditioned mode only) ---------
    # 先验门控 WLS 帧集(仅条件模式)
    if conditioning == "score" and expected_hz is not None:
        expected_cents_ref = 1200.0 * math.log2(expected_hz / ref_hz)
        in_prior = np.abs(cents - expected_cents_ref) <= PRIOR_WINDOW_CENTS
        octave_check["n_frames_prior_gated"] = int(np.count_nonzero(in_prior))
        if not np.any(in_prior):
            notes.append("score_prior_window_empty")
        else:
            idx = idx[in_prior]
            cents = cents[in_prior]

    w_snr = _frame_snr_factor(times, rms_db, idx)
    w_per = np.clip(periodicity[idx], 0.0, 1.0) ** 2
    weights = w_snr * w_per

    # --- Portamento on attack+transition (reused gates) --------------------
    cents_full = 1200.0 * np.log2(np.where(np.isnan(f0), np.nan, f0) / ref_hz)
    port_events = _detect_portamento(times, cents_full, phases)

    # --- Vibrato detection + asymmetric curve (reused gates) ---------------
    steady_times = times[idx]
    duration = float(steady_times[-1] - steady_times[0]) if idx.size > 1 else 0.0
    vib_detected = False
    rate_hz = None
    extent = None
    rate_std = None
    extent_std = None
    curve: VibratoCurve | None = None
    fit: dict | None = None
    if (idx.size >= VIBRATO_MIN_STEADY_FRAMES and duration >= VIBRATO_MIN_STEADY_SEC):
        detrended = _linear_detrend(cents)
        n_pts = cents.size
        windowed = detrended * np.hanning(n_pts)
        magnitude = np.abs(np.fft.rfft(windowed))
        freqs = np.fft.rfftfreq(n_pts, d=duration / (n_pts - 1))
        band = (freqs >= VIBRATO_RATE_MIN_HZ) & (freqs <= VIBRATO_RATE_MAX_HZ)
        if np.any(band):
            band_total = float(np.sum(magnitude[band]))
            band_bins = np.nonzero(band)[0]
            k_rel = int(np.argmax(magnitude[band]))
            k = int(band_bins[k_rel])
            k_fine = _parabolic_refine(magnitude, k)
            dominance = float(magnitude[k]) / band_total
            extent = _robust_extent(detrended)
            vib_detected = extent > VIBRATO_MIN_EXTENT_CENTS and dominance >= VIBRATO_MIN_DOMINANCE
            if vib_detected and k_fine > 0:
                df = 1.0 / (n_pts * duration / (n_pts - 1))
                rate_hz = float(k_fine * df)
                curve = _vibrato_time_curve(steady_times, detrended, rate_hz)
                if curve.rate_hz:
                    # Cycle-level dispersion = honest parameter uncertainty.
                    # 逐周期速率/幅度的离散度 = 如实的参数不确定性。
                    rate_std = float(np.std(curve.rate_hz))
                    extent_std = float(np.std(curve.extent_cents))
                fit = _wls_cents_model(steady_times, cents, rate_hz, weights)
            elif vib_detected:
                fit = _wls_cents_model(steady_times, cents, rate_hz if rate_hz else 4.0, weights)
    else:
        notes.append("steady_window_too_short_for_vibrato")

    # --- Center + uncertainty: WLS (with vibrato term when detected) -------
    # 音准中心与不确定性: WLS(检出揉弦时含揉弦项)
    if fit is None:
        # No-vibrato path: weighted mean + delta-method std.
        # 无揉弦路径: 加权均值 + delta 法标准差。
        W = np.maximum(weights, 1e-9)
        center = float(np.sum(W * cents) / np.sum(W))
        resid = cents - center
        dof = max(1, idx.size - 1)
        var_mean = float(np.sum(W * resid * resid) / np.sum(W)) * (idx.size / dof) / float(np.sum(W))
        # 重叠校正(R5 主代理, 探针 51479722 实证): hop 5ms vs 窗 32ms → 帧
        # 重叠 6.4×, 残差强自相关, 独立假设的 sem 低估 ~√overlap 倍(std 0.08c
        # 而|误差|0.3c → CI 覆盖 11/24)。MA(m) 误差下 Var(mean) ≈ σ²/n ×
        # (窗/hop) → std 乘 √(窗/hop)。调用方传 frame_overlap = 窗/hop。
        # Overlap correction (R5 main agent, probe 51479722): hop 5ms vs
        # window 32ms gives 6.4× frame overlap; residuals are strongly
        # autocorrelated and the iid sem underestimates by ~√overlap
        # (std 0.08c vs actual errors 0.3c → CI coverage 11/24). For MA(m)
        # errors Var(mean) ≈ σ²/n × (window/hop), so std scales by
        # √(window/hop). Callers pass frame_overlap = window/hop.
        var_mean *= max(1.0, float(frame_overlap))
        center_std = float(math.sqrt(var_mean))
        residual_noise = float(np.std(resid))
        conf = float(np.clip(np.mean(weights), 0.0, 1.0))
    else:
        center = fit["center"]
        # 同一重叠校正应用于 WLS 协方差路径(见上方注释)。
        # Same overlap correction on the WLS covariance path (see above).
        center_std = fit["center_std"] * math.sqrt(max(1.0, float(frame_overlap)))
        residual_noise = fit["resid_std"]
        conf = float(np.clip(np.mean(weights), 0.0, 1.0))
        for wmsg in fit["warnings"]:
            notes.append(wmsg)

    center_hz = float(ref_hz) * 2.0 ** (center / 1200.0) if center is not None else None
    ci95 = (center - Z95 * center_std, center + Z95 * center_std)

    seg = {
        "attack": (float(times[phases.start]), float(times[phases.attack_end])),
        "transition": (float(times[phases.attack_end]), float(times[phases.transition_end])),
        "steady": (float(times[phases.transition_end]), float(times[max(phases.release_start - 1, phases.transition_end)])),
        "release": (float(times[min(phases.release_start, phases.end - 1)]), float(times[phases.end - 1])),
    }
    if octave_check:
        octave_check["chosen_hz"] = _plain(float(np.nanmedian(f0[idx]))) if np.any(~np.isnan(f0[idx])) else None

    return NoteResult(
        engine=ENGINE_ID, mode=mode, conditioning=conditioning, ref_hz=float(ref_hz),
        note_id=note_id, t_start=float(times[phases.start]), t_end=float(times[phases.end - 1]),
        n_frames=int(phases.end - phases.start), segments=seg,
        pitch_center_cents=float(center), pitch_center_hz=center_hz,
        pitch_center_std_cents=float(center_std), pitch_center_ci95=ci95,
        confidence=conf,
        vibrato_detected=bool(vib_detected), vibrato_rate_hz=rate_hz,
        vibrato_rate_std_hz=rate_std, vibrato_extent_cents=extent,
        vibrato_extent_std_cents=extent_std, vibrato_time_curve=curve,
        portamento_events=port_events, residual_noise_cents=residual_noise,
        octave_check=octave_check, notes=tuple(notes),
    )


# ---------------------------------------------------------------------------
# Public offline API
# 离线公共入口
# ---------------------------------------------------------------------------

def analyze_audio(audio, sample_rate: int, ref_hz: float,
                  expected_hz: float | None = None,
                  mode: str = "offline",
                  frame_length: int | None = None,
                  hop_length: int | None = None,
                  octave_disambiguation: bool = True) -> dict:
    """Full offline pipeline: audio → notes → per-note decomposition dicts.

    EN: Deterministic end-to-end analysis. ``expected_hz`` (score prior from
        MusicIR) switches conditioning to "score". Returns a JSON-ready dict;
        all per-note contracts are defined by :class:`NoteResult.to_dict`.
    ZH: 确定性端到端分析。``expected_hz``(MusicIR 乐谱先验)将 conditioning
        切换为 "score"。返回可直接 JSON 序列化的 dict; 单音契约见
        :class:`NoteResult.to_dict`。
    """
    x = _validate_audio(audio, sample_rate)
    ref = _validate_ref(ref_hz)
    if mode not in VALID_MODES:
        raise ValueError(f"mode: must be one of {VALID_MODES}")
    conditioning = "score" if expected_hz is not None else "unconditional"
    if expected_hz is not None:
        if not math.isfinite(float(expected_hz)) or float(expected_hz) <= 0:
            raise ValueError("expected_hz: must be finite and > 0 Hz")

    fl, hop = _frame_params(sample_rate, frame_length, hop_length)
    feats = _frame_features(x, sample_rate, fl, hop, ref,
                            octave_vote=octave_disambiguation)
    times, f0, rms_db, per = feats["times"], feats["f0"], feats["rms_db"], feats["periodicity"]
    if times.size == 0:
        return {"engine": ENGINE_ID, "mode": mode, "conditioning": conditioning,
                "sample_rate": int(sample_rate), "duration_sec": 0.0,
                "frame_count": 0, "notes": [], "timing": {}, "warnings": ["no_frames"]}

    out_notes: list[dict] = []
    for nid, (a, b) in enumerate(_note_runs(times, f0, rms_db)):
        phases = _segment_phases(times, f0, rms_db, a, b)
        res = decompose_note(times, f0, rms_db, per, phases, ref,
                             mode=mode, conditioning=conditioning,
                             expected_hz=expected_hz, note_id=nid,
                             octave_support=feats["support"], f0_raw=feats["f0_raw"],
                             frame_overlap=fl / hop)
        out_notes.append(res.to_dict())

    return {
        "engine": ENGINE_ID,
        "mode": mode,
        "conditioning": conditioning,
        "sample_rate": int(sample_rate),
        "duration_sec": _plain(float(x.size) / sample_rate),
        "frame_count": int(times.size),
        "notes": out_notes,
        "timing": {},
        "warnings": [],
    }


# ---------------------------------------------------------------------------
# Causal realtime tracker (past-frames-only; per-frame cost exposed)
# 实时因果跟踪器(只使用过去帧; 暴露逐帧计算成本)
# ---------------------------------------------------------------------------

class CausalExpressionTracker:
    """Streaming causal tracker: push audio blocks, finalize notes as they end.

    EN: CAUSALITY CONTRACT (asserted by tests): every decision about frame k
        uses only samples up to the end of frame k. In particular the energy
        reference is a running peak over PAST frames (never the offline global
        percentile), so this mode's gates differ from offline by design — the
        accuracy gap is measured in the benchmark and reported. Per-frame
        processing cost is measured with ``time.perf_counter`` and exposed via
        ``timing_ms_per_frame`` (median over processed frames).
    ZH: 流式因果跟踪器: push 音频块, 音符结束即定稿。因果性契约(由测试断言):
        对第 k 帧的一切决策只使用第 k 帧末尾之前的样本; 能量参考取"过去帧"
        的运行峰值(绝不用离线全局分位数), 因此本模式门限与离线设计性不同,
        精度差异由基准测量并如实报告。逐帧处理成本经 perf_counter 测量, 由
        ``timing_ms_per_frame`` 暴露(已处理帧的中位数)。
    """

    def __init__(self, ref_hz: float, sample_rate: int,
                 expected_hz: float | None = None,
                 frame_length: int | None = None,
                 hop_length: int | None = None):
        self.ref_hz = _validate_ref(ref_hz)
        self.sample_rate = int(sample_rate)
        self.conditioning = "score" if expected_hz is not None else "unconditional"
        self.expected_hz = float(expected_hz) if expected_hz is not None else None
        if self.expected_hz is not None and (not math.isfinite(self.expected_hz) or self.expected_hz <= 0):
            raise ValueError("expected_hz: must be finite and > 0 Hz")
        self.frame_length, self.hop_length = _frame_params(sample_rate, frame_length, hop_length)
        self._buf = np.zeros(0)
        self._buf_start = 0                 # absolute sample index of _buf[0]
        self._pos = 0                       # absolute frame counter
        self._next_frame_start = 0          # sample index of the next frame
        self._frame_times: list[float] = []
        self._frame_f0: list[float] = []
        self._frame_db: list[float] = []
        self._frame_per: list[float] = []
        self._note_start: int | None = None
        self._note_frames: list[int] = []
        self._run_peak_db = -300.0
        self._completed: list[dict] = []
        self._frame_costs_ms: list[float] = []
        self._warn: list[str] = []

    # -- internals ---------------------------------------------------------

    def _process_frame(self, frame: np.ndarray, t_sec: float) -> None:
        """One frame → causal features + state machine update.

        ZH: 单帧 → 因果特征提取 + 状态机更新(只用当前与过去帧)。
        """
        t0 = time.perf_counter()
        rms = float(np.sqrt(np.mean(frame * frame)))
        db = 20.0 * math.log10(max(rms, 1e-12))
        n_fft = 1 << int(np.ceil(math.log2(2 * self.frame_length)))
        win = np.hanning(self.frame_length)
        mag = np.abs(np.fft.rfft(frame * win, n_fft))
        freqs = np.fft.rfftfreq(n_fft, d=1.0 / self.sample_rate)
        cmnd, tau = _cmnd_curve(frame, threshold=0.1)
        tau_min = max(2, int(self.sample_rate / VIOLIN_FMAX_HZ))
        tau_max = min(self.frame_length // 2 - 1, int(self.sample_rate / VIOLIN_FMIN_HZ))
        f0_i = math.nan
        per_i = 0.0
        if tau_min <= tau <= tau_max:
            tau_f = tau + _parabolic_shift(cmnd, tau)
            est = self.sample_rate / tau_f
            # 与离线相同的 FFT 峰值细化(消 YIN 系统性 +6~11c 偏置, 见
            # _frame_features 内注释); 不一致(±50c 外)保持 YIN 值。
            # Same FFT peak refinement as offline (removes YIN's +6-11c
            # systematic bias; see _frame_features comment). Keep the YIN
            # value when the two disagree beyond ±50c.
            band = (freqs >= est * 0.94) & (freqs <= est * 1.06)
            if np.any(band):
                b_lo = int(np.nonzero(band)[0][0])
                b_hi = int(np.nonzero(band)[0][-1])
                k = b_lo + int(np.argmax(mag[b_lo:b_hi + 1]))
                if 0 < k < mag.size - 1:
                    la, lb, lc = (math.log(mag[k - 1] + 1e-12),
                                  math.log(mag[k] + 1e-12),
                                  math.log(mag[k + 1] + 1e-12))
                    denom = la - 2.0 * lb + lc
                    if denom < -1e-9:
                        delta = 0.5 * (la - lc) / denom
                        f_fft = (k + max(-0.5, min(0.5, delta))) * self.sample_rate / n_fft
                        if abs(1200.0 * math.log2(f_fft / est)) <= 50.0:
                            est = f_fft
            per_i = min(1.0, max(0.0, 1.0 - cmnd[tau]))
            # Same conservative octave guard as offline (_octave_pick), with
            # the causal run-peak energy gate below (see honest boundary).
            # 与离线相同的保守八度守卫(_octave_pick), 能量门用因果 run 峰值
            # (见诚实边界)。
            f0_i = _octave_pick(mag, freqs, est)

        # Causal energy gate: absolute floor OR within margin of past peak.
        # 因果能量门: 绝对底 OR 落在过去峰值余量内。
        self._run_peak_db = max(self._run_peak_db, db)
        gate_db = max(REALTIME_ABS_GATE_DBFS, self._run_peak_db - REALTIME_PEAK_MARGIN_DB)
        voiced = (not math.isnan(f0_i)) and per_i > 0.6 and db > gate_db
        # 因果八度延续守卫(R5 主代理, 探针 51480041 实证): 音符延续中一帧
        # 相对运行中位跳 >700c 且能量明显回落(衰减尾)→ 子谐波伪影, 视为
        # 无声并定稿音符。合法八度跳跃会开始新音符 — 此守卫只影响同一
        # 音符的延续判定。
        # Causal octave-continuation guard (R5 main agent, probe 51480041):
        # a continuation frame jumping >700c from the running median with
        # clearly falling energy (decay tail) is a subharmonic artifact —
        # treat as unvoiced and finalize. A legitimate octave leap starts a
        # new note; this guard only affects continuation of the same note.
        if voiced and self._note_start is not None and self._note_frames:
            f_med = float(np.median(np.asarray(self._frame_f0)[np.asarray(self._note_frames, dtype=int)]))
            if (abs(1200.0 * math.log2(f0_i / max(f_med, 1e-9))) > OCTAVE_OUTLIER_CENTS
                    and db < self._run_peak_db - 20.0):
                voiced = False

        if voiced:
            if self._note_start is None:
                self._note_start = self._pos
                self._note_frames = []
            self._frame_times.append(t_sec)
            self._frame_f0.append(f0_i)
            self._frame_db.append(db)
            self._frame_per.append(per_i)
            self._note_frames.append(len(self._frame_times) - 1)
        else:
            if self._note_start is not None:
                self._finalize_current()
        self._pos += 1
        self._frame_costs_ms.append((time.perf_counter() - t0) * 1000.0)

    def _finalize_current(self) -> None:
        """Finalize the open note from PAST frames only (causal by construction).

        ZH: 仅用过去帧定稿当前音符(构造上因果)。
        """
        if self._note_start is None:
            return
        f0_all = np.asarray(self._frame_f0)
        if len(self._note_frames) < MIN_NOTE_FRAMES:
            self._warn.append("note_discarded_too_short")
        else:
            idxs = np.asarray(self._note_frames)
            sub_times = np.asarray(self._frame_times)
            sub_f0 = np.asarray(self._frame_f0)
            sub_db = np.asarray(self._frame_db)
            sub_per = np.asarray(self._frame_per)
            # Causal phase split inside the stored (past-only) frames.
            # 在已存(仅过去)帧内做因果阶段切分。
            sub = sub_db[idxs]
            med_db = float(np.median(sub))
            attach = 0
            for i in range(sub.size):
                if sub[i] >= med_db - ATTACH_ENERGY_MARGIN_DB:
                    attach = i
                    break
            cents = 1200.0 * np.log2(sub_f0[idxs] / self.ref_hz)
            trans = attach
            stable = 0
            for i in range(attach, cents.size):
                if i > attach and abs(cents[i] - cents[i - 1]) < PITCH_STABLE_CENTS:
                    stable += 1
                else:
                    stable = 0
                if stable >= STABLE_RUN_FRAMES:
                    trans = i - STABLE_RUN_FRAMES + 1
                    break
            rel = cents.size
            for i in range(cents.size - 1, -1, -1):
                if sub[i] >= med_db - RELEASE_ENERGY_MARGIN_DB:
                    rel = i + 1
                    break
            rel = max(rel, trans + 1)
            trans = min(trans, max(attach, rel - 1))
            phases = NotePhases(idxs[0], idxs[0] + attach, idxs[0] + trans,
                                idxs[0] + rel, idxs[0] + cents.size)
            res = decompose_note(sub_times, sub_f0, sub_db, sub_per, phases,
                                 self.ref_hz, mode="realtime",
                                 conditioning=self.conditioning,
                                 expected_hz=self.expected_hz,
                                 note_id=len(self._completed),
                                 f0_raw=None, octave_support=None,
                                 frame_overlap=self.frame_length / self.hop_length)
            self._completed.append(res.to_dict())
        self._note_start = None
        self._note_frames = []
        self._run_peak_db = -300.0

    # -- public ------------------------------------------------------------

    def push(self, audio_block) -> list[dict]:
        """Feed a block of mono samples; return notes finalized by this block.

        ZH: 喂入一段单声道样本; 返回本块内定稿的音符(每次只读入到当前样本为
            止, 不回看未来)。
        """
        blk = np.asarray(audio_block, dtype=np.float64)
        if blk.ndim != 1 or not np.all(np.isfinite(blk)):
            raise ValueError("audio_block: must be finite 1-D samples")
        if self._buf.size:
            self._buf = np.concatenate((self._buf, blk))
        else:
            self._buf = blk.copy()
        out: list[dict] = []
        fl, hop = self.frame_length, self.hop_length
        while True:
            start = self._next_frame_start
            if start + fl > self._buf.size:
                break
            frame = self._buf[start:start + fl]
            # 修正(R5 主代理, 探针 51479801 实证): t_sec 必须用绝对样本位置 —
            # 旧版用缓冲区相对 start, 而每次 push 末尾 _buf 裁剪把绝对偏移
            # 丢掉 → 帧时间轴逐 push 重置(锯齿), duration 为负, 揉弦/滑音
            # 门全废(tracker 探针: times[293]==times[0]==0.016)。
            # Fix (R5 main agent, probe 51479801): t_sec must use the
            # ABSOLUTE sample position — the old code used the buffer-relative
            # start while each push's tail-trim discarded the absolute
            # offset, resetting the frame timeline every push (sawtooth
            # times: probe showed times[293]==times[0]==0.016, which made
            # the vibrato/glide gates see negative durations).
            t_sec = (self._buf_start + start + fl / 2.0) / self.sample_rate
            before = len(self._completed)
            self._process_frame(frame, t_sec)
            out.extend(self._completed[before:])
            self._next_frame_start += hop
        # Trim consumed samples, keeping the tail needed by the next frame.
        # 裁剪已消费样本, 保留下一帧所需的尾部。
        keep_from = max(0, self._next_frame_start)
        self._buf = self._buf[keep_from:]
        self._next_frame_start -= keep_from
        self._buf_start += keep_from
        return out

    def flush(self) -> list[dict]:
        """End of stream: finalize any open note (past frames only).

        ZH: 流结束: 定稿未关闭音符(仍只用过去帧)。
        """
        if self._note_start is not None:
            self._finalize_current()
        return self._completed

    @property
    def notes(self) -> list[dict]:
        return list(self._completed)

    @property
    def timing_ms_per_frame(self) -> float | None:
        """Median per-frame processing cost in ms (realtime budget evidence).

        ZH: 逐帧处理成本中位数(ms), 作为实时预算的证据指标。
        """
        if not self._frame_costs_ms:
            return None
        return float(np.median(np.asarray(self._frame_costs_ms)))

