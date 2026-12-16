"""Audio tools 测试(G1): 引擎数值正确性 + API 契约 + 安全边界。

引擎层: 440Hz 合成正弦 → 指标/F0 落在物理正确区间; 信号+低噪混合 →
SNR 合理; 指数衰减包络 → tau 恢复; 静音/整数输入边界。
API 层: /audiotools/analyze 与 /normalize 契约; 路径穿越 422; 超大文件
413; 非法扩展 415; 静音归一化 422。全部音频为测试内合成, 不落盘。
"""
from __future__ import annotations

import io
import math
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from backend.app import config  # noqa: E402

from engines.audiotools.analysis import (  # noqa: E402
    analyze_audio,
    decay_envelope,
    tuning_deviation_cents,
)
from fastapi.testclient import TestClient  # noqa: E402

SR = 22050
AMP = 0.2


# ---------------------------------------------------------------------------
# 合成助手 / synthetic helpers (全部内存生成, 不写盘 — 全程 io.BytesIO)
# ---------------------------------------------------------------------------

def _sine(freq: float = 440.0, dur: float = 1.0, amp: float = AMP,
          sr: int = SR, tau: float | None = None) -> np.ndarray:
    """纯正弦; 给定 tau 时叠加指数衰减(拨弦式包络)。"""
    t = np.linspace(0.0, dur, int(sr * dur), endpoint=False)
    x = amp * np.sin(2 * np.pi * freq * t)
    if tau is not None:
        x = x * np.exp(-t / tau)
    return x.astype(np.float64)


def _wav_bytes(y: np.ndarray, sr: int = SR) -> bytes:
    import soundfile as sf

    buf = io.BytesIO()
    sf.write(buf, np.asarray(y, dtype=np.float32), sr, format="WAV", subtype="FLOAT")
    return buf.getvalue()


def _post(client: TestClient, name: str, wav: bytes, **form: str):
    return client.post("/api/v1/audiotools/analyze",
                       files={"file": (name, wav, "audio/wav")}, data=form)


# ---------------------------------------------------------------------------
# 引擎层 / engine level
# ---------------------------------------------------------------------------

def test_analyze_sine_440_physical_ranges():
    """440Hz 正弦: RMS≈amp/√2, peak≈amp, 时长精确, 谱质心落在 430–450,
    过零率≈2f/sr, 稳态正弦无独立噪声底(SNR≈0dB)。"""
    x = _sine(440.0, dur=1.0)
    r = analyze_audio(x, SR)
    assert r["sample_rate"] == SR and r["n_samples"] == SR
    assert abs(r["duration_sec"] - 1.0) < 1e-9
    assert abs(r["rms"] - AMP / math.sqrt(2)) < 0.01 * AMP
    assert abs(r["peak"] - AMP) < 0.02 * AMP
    assert 430.0 <= r["spectral_centroid_hz"] <= 450.0
    expected_zcr = 2.0 * 440.0 / SR   # 每样本过零率 = 2f/sr
    assert abs(r["zero_crossing_rate"] - expected_zcr) < 0.1 * expected_zcr
    assert abs(r["zero_crossings_per_sec"] - 2.0 * 440.0) < 0.1 * 2.0 * 440.0
    assert r["snr_ratio"] is not None and 0.8 < r["snr_ratio"] < 1.25
    assert abs(r["snr_db"]) < 2.0
    assert r["noise_floor_rms"] > 0.0


def test_analyze_int16_list_input_scaling():
    """list[int] 按有符号 PCM 满幅解释: int16 满幅正弦 → 与 float 版同指标。"""
    x16 = [int(round(v * 32767.0)) for v in _sine(440.0, dur=0.5)]
    r = analyze_audio(x16, SR)
    assert abs(r["peak"] - AMP) < 0.02 * AMP
    assert abs(r["rms"] - AMP / math.sqrt(2)) < 0.02 * AMP
    # 噪声底=最安静 10% 窗的 RMS — 稳态正弦各窗等响, 量化噪声不制造安静窗,
    # 故 SNR≈0dB 是该指标的诚实预期(它度量时间维安静度, 非频谱噪声)。
    assert r["snr_db"] is not None and abs(r["snr_db"]) < 6.0


def test_snr_signal_plus_low_noise_mixture():
    """前半段 0.2 正弦 + 后半段 1e-3 高斯噪声 → SNR≈43dB(允许 30–60),
    噪声底 < rms(噪声底确实由安静段决定)。"""
    rng = np.random.default_rng(0)
    x = np.concatenate((_sine(440.0, dur=1.0),
                        (1e-3 * rng.standard_normal(SR)).astype(np.float64)))
    r = analyze_audio(x, SR)
    assert r["rms"] > 0.05
    assert r["noise_floor_rms"] < 0.5 * r["rms"]
    assert r["snr_db"] is not None and 30.0 < r["snr_db"] < 60.0
    assert abs(r["snr_ratio"] - 10.0 ** (r["snr_db"] / 20.0)) < 1e-6


def test_digital_silence_all_none():
    """精确数字静音: rms/peak=0, SNR 不可测 → None(不伪造 inf),
    谱质心 None, 调音 nan, 衰减 tau None。"""
    r = analyze_audio(np.zeros(SR, dtype=np.float64), SR)
    assert r["rms"] == 0.0 and r["peak"] == 0.0
    assert r["snr_ratio"] is None and r["snr_db"] is None
    assert r["spectral_centroid_hz"] is None
    assert r["zero_crossing_rate"] == 0.0
    assert math.isnan(tuning_deviation_cents(np.zeros(SR), SR, 440.0))
    d = decay_envelope(np.zeros(SR), SR)
    assert d["tau_sec"] is None and d["envelope_slope_per_sec"] is None
    assert d["envelope_db_per_sec"] is None


def test_tuning_deviation_cents_440_and_443():
    """440Hz 对 ref 440 → ±5 音分内(隐含 F0 在 430–450); 443Hz → +11.8
    音分左右; 音分→频率换算闭环一致。"""
    cents_440 = tuning_deviation_cents(_sine(440.0, dur=1.0), SR, 440.0)
    assert abs(cents_440) < 5.0
    f0_implied = 440.0 * 2.0 ** (cents_440 / 1200.0)
    assert 430.0 <= f0_implied <= 450.0
    cents_443 = tuning_deviation_cents(_sine(443.0, dur=1.0), SR, 440.0)
    expected = 1200.0 * math.log2(443.0 / 440.0)   # ≈ 11.77
    assert abs(cents_443 - expected) < 3.0


def test_tuning_rejects_bad_args_and_short_signal():
    """ref_hz<=0 / fmin>=fmax → ValueError; 过短信号(无完整周期)→ nan。"""
    with pytest.raises(ValueError):
        tuning_deviation_cents(_sine(), SR, 0.0)
    with pytest.raises(ValueError):
        tuning_deviation_cents(_sine(), SR, 440.0, fmin=5000.0, fmax=50.0)
    assert math.isnan(tuning_deviation_cents(_sine(440.0, dur=0.001), SR, 440.0))


def test_exact_division_windows_no_wrapped_first_window():
    """整除分支回归锁定: sr=44100 时 win=2205 恰好整除, 首窗减数若用
    starts-1 会出现 numpy 负索引回绕 → 首窗 RMS 变 NaN 并污染 JSON。
    此分支下包络不得含 NaN, 衰减 tau 仍可恢复。"""
    sr = 44100
    d = decay_envelope(_sine(440.0, dur=2.0, tau=0.3, sr=sr), sr)
    assert d["n_windows"] == 40          # 2s @2205 = 40 整窗
    assert not any(math.isnan(v) for v in d["rms"])
    assert d["tau_sec"] is not None and 0.2 < d["tau_sec"] < 0.45
    r = analyze_audio(_sine(440.0, dur=2.0, sr=sr), sr)
    assert r["snr_ratio"] is not None


def test_decay_envelope_exponential_tau_recovery():
    """tau=0.3s 指数衰减 → tau 恢复到 0.2–0.45; 包络单调下降;
    稳态持续音不得伪报 tau(斜率≈0 → None)。"""
    d = decay_envelope(_sine(440.0, dur=3.0, tau=0.3), SR)
    assert d["tau_sec"] is not None and 0.2 < d["tau_sec"] < 0.45
    assert d["envelope_slope_per_sec"] is not None and d["envelope_slope_per_sec"] < 0
    # envelope_db_per_sec 与 slope 同号(带符号 dB 变化率, 负=衰减)
    assert d["envelope_db_per_sec"] is not None and d["envelope_db_per_sec"] < 0
    assert abs(d["envelope_db_per_sec"]
               - d["envelope_slope_per_sec"] * (20.0 / math.log(10.0))) < 1e-9
    assert abs(d["tau_sec"] - 1.0 / (-d["envelope_slope_per_sec"])) < 1e-9
    assert abs(d["window_sec"] - 0.05) < 0.005
    rms = d["rms"]
    assert len(rms) >= 10 and all(rms[i + 1] <= rms[i] * 1.05 for i in range(len(rms) - 1))
    assert rms[-1] < 0.5 * rms[0]
    # 抽样上限生效: 包络点数 <= max_points
    d_cap = decay_envelope(_sine(440.0, dur=3.0, tau=0.3), SR, max_points=8)
    assert len(d_cap["rms"]) <= 8
    # 稳态持续音 → 无衰减趋势 → tau None(不伪造)
    d_sus = decay_envelope(_sine(440.0, dur=3.0), SR)
    assert d_sus["tau_sec"] is None


# ---------------------------------------------------------------------------
# API 层 / API contract
# ---------------------------------------------------------------------------

def test_analyze_endpoint_sine_contract(client: TestClient):
    """上传 440Hz WAV → 200 JSON: F0 430–450, 音分偏差小, 字段齐全,
    严格 JSON(无 NaN/Infinity 字面量), disclaimer 在场。"""
    r = _post(client, "sine440.wav", _wav_bytes(_sine(440.0, dur=1.0)))
    assert r.status_code == 200
    assert "NaN" not in r.text and "Infinity" not in r.text
    body = r.json()
    assert body["sample_rate"] == SR
    assert abs(body["duration_sec"] - 1.0) < 0.01
    assert 430.0 <= body["tuning"]["estimated_f0_hz"] <= 450.0
    assert abs(body["tuning"]["deviation_cents"]) < 5.0
    assert body["tuning"]["ref_hz"] == 440.0
    assert body["spectral_centroid_hz"] is not None
    assert "snr_db" in body and "noise_floor_rms" in body
    assert "tau_sec" in body["decay"]
    assert "not a physical instrument diagnosis" in body["disclaimer"]


def test_analyze_endpoint_ref_hz_handling(client: TestClient):
    """443Hz 文件按 ref_hz=440 → ≈+11.8 音分; ref_hz 越界 → 422。"""
    r = _post(client, "sine443.wav", _wav_bytes(_sine(443.0, dur=1.0)),
              ref_hz="440")
    assert r.status_code == 200
    expected = 1200.0 * math.log2(443.0 / 440.0)
    assert abs(r.json()["tuning"]["deviation_cents"] - expected) < 4.0
    r_bad = _post(client, "sine440.wav", _wav_bytes(_sine(440.0)), ref_hz="0")
    assert r_bad.status_code == 422
    r_bad2 = _post(client, "sine440.wav", _wav_bytes(_sine(440.0)), ref_hz="99999")
    assert r_bad2.status_code == 422


def test_analyze_endpoint_silence_json_null(client: TestClient):
    """静音上传 → 200, F0/音分/SNR/质心为 null(可空契约, 非报错)。"""
    r = _post(client, "silence.wav", _wav_bytes(np.zeros(SR, dtype=np.float32)))
    assert r.status_code == 200
    body = r.json()
    assert body["tuning"]["estimated_f0_hz"] is None
    assert body["tuning"]["deviation_cents"] is None
    assert body["snr_db"] is None
    assert body["spectral_centroid_hz"] is None


def test_normalize_endpoint_peak_target(client: TestClient):
    """0.2 幅度正弦 → 归一化后 peak≈0.9(PCM16 量化内), audio/wav 返回,
    增益头≈4.5; target_peak=0.5 → peak≈0.5。全程内存, 无落盘路径。"""
    r = client.post("/api/v1/audiotools/normalize",
                    files={"file": ("quiet.wav", _wav_bytes(_sine(dur=0.5)), "audio/wav")})
    assert r.status_code == 200
    assert r.headers["content-type"] == "audio/wav"
    assert r.content[:4] == b"RIFF"
    import soundfile as sf

    y_out, sr_out = sf.read(io.BytesIO(r.content), dtype="float32")
    assert sr_out == SR
    peak = float(np.max(np.abs(y_out)))
    assert abs(peak - 0.9) < 0.02
    assert abs(float(r.headers["X-Violinsense-Gain"]) - 0.9 / AMP) < 0.05
    # 显式 target_peak=0.5
    r2 = client.post("/api/v1/audiotools/normalize",
                     files={"file": ("quiet.wav", _wav_bytes(_sine(dur=0.5)), "audio/wav")},
                     data={"target_peak": "0.5"})
    assert r2.status_code == 200
    y2, _ = sf.read(io.BytesIO(r2.content), dtype="float32")
    assert abs(float(np.max(np.abs(y2))) - 0.5) < 0.02
    # target_peak 越界 → 422
    r3 = client.post("/api/v1/audiotools/normalize",
                     files={"file": ("q.wav", _wav_bytes(_sine(dur=0.5)), "audio/wav")},
                     data={"target_peak": "1.5"})
    assert r3.status_code == 422


def test_normalize_preserves_channel_layout(client: TestClient):
    """双声道(0.1/0.4)归一化 → 仍是双声道, 全局峰值 0.9, 通道幅度比保留。"""
    x = np.stack([_sine(dur=0.5, amp=0.1), _sine(dur=0.5, amp=0.4)], axis=1)
    r = client.post("/api/v1/audiotools/normalize",
                    files={"file": ("st.wav", _wav_bytes(x), "audio/wav")})
    assert r.status_code == 200
    import soundfile as sf

    y_out, _ = sf.read(io.BytesIO(r.content), dtype="float32", always_2d=True)
    assert y_out.shape[1] == 2
    peaks = np.max(np.abs(y_out), axis=0)
    assert abs(float(peaks.max()) - 0.9) < 0.02
    assert abs(peaks[0] / peaks[1] - 0.1 / 0.4) < 0.05


def test_normalize_rejects_silence(client: TestClient):
    """静音不可归一化 → 422(诚实错误, 不返回空增益文件)。"""
    r = client.post("/api/v1/audiotools/normalize",
                    files={"file": ("silence.wav",
                                    _wav_bytes(np.zeros(SR, dtype=np.float32)),
                                    "audio/wav")})
    assert r.status_code == 422


def test_rejects_disallowed_extensions(client: TestClient):
    """白名单 wav/flac/mp3 之外 → 415; 无扩展名 → 415。"""
    for name in ("x.exe", "x.txt", "noext"):
        r = _post(client, name, _wav_bytes(_sine(dur=0.5)))
        assert r.status_code == 415, name
        r2 = client.post("/api/v1/audiotools/normalize",
                         files={"file": (name, _wav_bytes(_sine(dur=0.5)), "audio/wav")})
        assert r2.status_code == 415, name


def test_rejects_path_traversal_filenames(client: TestClient):
    """路径穿越文件名(正斜杠/反斜杠/..)→ 422, 且不泄漏任何文件内容。"""
    for name in ("../../etc/passwd.wav", "..\\..\\win\\secret.wav",
                 "a/../../b.wav", "..wav"):
        r = _post(client, name, _wav_bytes(_sine(dur=0.5)))
        assert r.status_code == 422, name
        assert b"root:" not in r.content


def test_rejects_empty_and_corrupt_uploads(client: TestClient):
    """空上传 → 422; 伪 WAV 字节(解码失败)→ 415。"""
    r_empty = _post(client, "a.wav", b"")
    assert r_empty.status_code == 422
    r_bad = _post(client, "a.wav", b"RIFF\x00\x00\x00\x00WAVEjunkjunkjunk")
    assert r_bad.status_code == 415


def test_rejects_too_short_audio(client: TestClient):
    """< _MIN_SAMPLES 样本(约 46ms)→ 422。"""
    r = _post(client, "tiny.wav", _wav_bytes(_sine(dur=0.004)))
    assert r.status_code == 422


def test_rejects_oversized_upload(client: TestClient, monkeypatch):
    """上限强制: 缩小 MAX_UPLOAD_BYTES 后超限 → 413(同一代码路径,
    避免为此用例重复传输 50MB 载荷 — 真实 50MB 用例单独覆盖)。"""
    monkeypatch.setattr(config, "MAX_UPLOAD_BYTES", 4096)
    r = _post(client, "big.wav", _wav_bytes(_sine(dur=1.0)))
    assert r.status_code == 413
    assert "MB" in r.json()["detail"]


def test_default_upload_cap_is_50mb():
    """生产契约: 未覆写时全局上限 = 50MB(VIOLINSENSE_MAX_UPLOAD_MB 缺省)。"""
    assert config.MAX_UPLOAD_BYTES == 50 * 1024 * 1024


def test_rejects_real_over_50mb_upload(client: TestClient):
    """真实 >50MB 载荷 → 413, detail 明示 50 MB(不依赖缩限替身)。"""
    payload = b"RIFF" + b"\x00" * (50 * 1024 * 1024)
    r = _post(client, "huge.wav", payload)
    assert r.status_code == 413
    assert "50 MB" in r.json()["detail"]
