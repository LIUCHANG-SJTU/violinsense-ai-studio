"""C1 expression engine tests: synthetic F0 series with known ground truth.

EN: Deterministic, audio-free tests for engines/expression/pitch_center.py:
      - constant 261.6 Hz tone      → no vibrato, no glide, center ≈ 0 cents;
      - 261.6 Hz ±18 cents @ 6 Hz   → vibrato detected, rate/extent near truth;
      - linear upward glide (−160 → 0 cents over 120 ms) → glide "up" detected,
        steady center lands on the post-glide plateau;
      - validation + determinism + the /api/v1/expression/analyze contract.
    Fixtures sit well INSIDE/OUTSIDE every gate (15 cents, 80 cents, 4-9 Hz)
    so borderline re-classification cannot pass by luck.
ZH: 合成 F0 序列真值测试(确定性, 不依赖音频 I/O): 纯音→零揉弦零滑音; ±18
    音分 6Hz 调制→揉弦检出; 上/下滑音(−160→0 音分/120ms)→方向正确的滑音检出;
    另覆盖输入校验、确定性与 /api/v1/expression/analyze 契约。所有样本与阈值
    之间都留有明显裕度, 不会因临界值翻越而侥幸通过。
"""
from __future__ import annotations

import numpy as np
import pytest

from engines.expression.pitch_center import (
    VIBRATO_RATE_MAX_HZ,
    VIBRATO_RATE_MIN_HZ,
    analyze_note_pitch_series,
)

REF_HZ = 261.6          # test reference = synthesis frequency (zero-offset)
FRAME_HZ = 200.0        # 5 ms frame hop, typical of pitch trackers
DURATION_SEC = 1.5


def _series(cents_at, duration=DURATION_SEC, frame_hz=FRAME_HZ):
    """Synthesize (f0_hz, times) lists from a cents-envelope callable.

    ZH: 由音分包络合成 f0 序列(纯真值, 无噪声)。
    """
    times = np.arange(0.0, duration, 1.0 / frame_hz)
    cents = np.asarray([cents_at(float(t)) for t in times])
    f0 = REF_HZ * 2.0 ** (cents / 1200.0)
    return f0.tolist(), times.tolist()


# ---------------------------------------------------------------------------
# Engine: pure tone → zero vibrato, zero glide
# ---------------------------------------------------------------------------

def test_pure_tone_no_vibrato_no_glide():
    f0, times = _series(lambda t: 0.0)
    r = analyze_note_pitch_series(f0, times, ref_hz=REF_HZ)

    assert r["engine"] == "expression.pitch_center.v1"
    assert r["n_frames"] == len(f0)
    # steady window drops 80 ms onset + 50 ms release → ~1.37 s of 200 Hz frames
    assert 265 <= r["n_steady_frames"] <= 280
    assert abs(r["pitch_center_cents"]) < 1.0
    assert abs(r["pitch_center_hz"] - REF_HZ) < 0.05
    assert r["cents_rms"] < 1.0
    assert r["cents_rms_about_center"] < 1.0
    assert r["vibrato_detected"] is False
    assert r["vibrato_rate_hz"] is None
    assert r["vibrato_extent_cents"] is None
    assert r["glide_detected"] is False
    # full-length cents series echoes the input frame count
    assert len(r["cents_series"]) == len(f0)


# ---------------------------------------------------------------------------
# Engine: ±18 cents 6 Hz modulation → vibrato detected
# ---------------------------------------------------------------------------

def test_vibrato_detected_at_6hz_18cents():
    amp_cents, rate_hz = 18.0, 6.0
    f0, times = _series(lambda t: amp_cents * np.sin(2.0 * np.pi * rate_hz * t))
    r = analyze_note_pitch_series(f0, times, ref_hz=REF_HZ)

    assert r["vibrato_detected"] is True
    assert r["vibrato_rate_hz"] is not None
    # rate well inside the 4-9 Hz gate and close to the 6 Hz ground truth
    assert VIBRATO_RATE_MIN_HZ < r["vibrato_rate_hz"] < VIBRATO_RATE_MAX_HZ
    assert abs(r["vibrato_rate_hz"] - rate_hz) < 0.8
    # ±18 cents sine → robust p95-p5 extent ≈ 2 * 18 * 0.98 ≈ 35 cents;
    # assert the >15-cent gate is cleared with margin (extent > 20)
    assert r["vibrato_extent_cents"] is not None
    assert 25.0 <= r["vibrato_extent_cents"] <= 45.0
    # vibrato is expressive motion, not intonation error: center ≈ 0
    assert abs(r["pitch_center_cents"]) < 3.0
    # a pure modulation must not be classified as a glide
    assert r["glide_detected"] is False


def test_vibrato_center_rms_about_center_small():
    """RMS about the center is the vibrato-robust intonation error."""
    f0, times = _series(lambda t: 18.0 * np.sin(2.0 * np.pi * 6.0 * t))
    r = analyze_note_pitch_series(f0, times, ref_hz=REF_HZ)
    # ≈ 18/√2 ≈ 12.7 cents: pure modulation, not inflated by a center offset
    assert r["cents_rms_about_center"] < 15.0
    assert r["cents_rms"] < 15.0


# ---------------------------------------------------------------------------
# Engine: glides
# ---------------------------------------------------------------------------

def _glide_cents(t, direction):
    """Linear glide -160 → 0 cents over 120 ms, then hold 0 (sign flips for down)."""
    frac = min(t / 0.12, 1.0)
    offset = -160.0 * (1.0 - frac)  # -160 at t=0 → 0 from t=0.12 s on
    return offset if direction == "up" else -offset


def test_upward_glide_detected():
    f0, times = _series(lambda t: _glide_cents(t, "up"), duration=1.0)
    r = analyze_note_pitch_series(f0, times, ref_hz=REF_HZ)

    assert r["glide_detected"] is True
    assert r["glide_direction"] == "up"
    # net change inside the first 80 ms onset window ≈ 100 cents (> 80 gate)
    assert r["glide_net_cents"] is not None
    assert 90.0 < r["glide_net_cents"] < 115.0
    # steady center sits on the post-glide plateau (0 cents), not on the glide
    assert abs(r["pitch_center_cents"]) < 2.0
    assert r["vibrato_detected"] is False


def test_downward_glide_detected():
    f0, times = _series(lambda t: _glide_cents(t, "down"), duration=1.0)
    r = analyze_note_pitch_series(f0, times, ref_hz=REF_HZ)

    assert r["glide_detected"] is True
    assert r["glide_direction"] == "down"
    assert r["glide_net_cents"] is not None
    assert -115.0 < r["glide_net_cents"] < -90.0


def test_small_wobble_is_not_glide():
    """±18-cent vibrato alone must not cross the 80-cent glide gate."""
    f0, times = _series(lambda t: 18.0 * np.sin(2.0 * np.pi * 6.0 * t))
    r = analyze_note_pitch_series(f0, times, ref_hz=REF_HZ)
    assert r["glide_detected"] is False
    assert r["glide_net_cents"] is None


# ---------------------------------------------------------------------------
# Validation & determinism
# ---------------------------------------------------------------------------

def test_validation_rejects_bad_inputs():
    good_f0, good_t = _series(lambda t: 0.0)

    with pytest.raises(ValueError, match="non-empty"):
        analyze_note_pitch_series([], [], ref_hz=REF_HZ)
    with pytest.raises(ValueError, match="equal length"):
        analyze_note_pitch_series(good_f0[:-1], good_t, ref_hz=REF_HZ)
    with pytest.raises(ValueError, match="> 0 Hz"):
        analyze_note_pitch_series([REF_HZ, 0.0, REF_HZ], good_t[:3], ref_hz=REF_HZ)
    with pytest.raises(ValueError, match="finite"):
        analyze_note_pitch_series([REF_HZ, float("nan")], [0.0, 0.1], ref_hz=REF_HZ)
    with pytest.raises(ValueError, match="finite"):
        analyze_note_pitch_series([REF_HZ, float("inf")], [0.0, 0.1], ref_hz=REF_HZ)
    with pytest.raises(ValueError, match="strictly increasing"):
        analyze_note_pitch_series(good_f0[:3], [0.1, 0.1, 0.2], ref_hz=REF_HZ)
    with pytest.raises(ValueError, match="ref_hz"):
        analyze_note_pitch_series(good_f0, good_t, ref_hz=0.0)
    with pytest.raises(ValueError, match="at least 2"):
        analyze_note_pitch_series([REF_HZ], [0.0], ref_hz=REF_HZ)


def test_determinism_same_input_same_output():
    f0, times = _series(lambda t: 18.0 * np.sin(2.0 * np.pi * 6.0 * t))
    a = analyze_note_pitch_series(f0, times, ref_hz=REF_HZ)
    b = analyze_note_pitch_series(f0, times, ref_hz=REF_HZ)
    assert a == b


def test_too_short_series_reports_no_steady():
    """A 100 ms note has no steady window after the 80+50 ms trim."""
    f0, times = _series(lambda t: 0.0, duration=0.1)
    r = analyze_note_pitch_series(f0, times, ref_hz=REF_HZ)
    assert r["n_steady_frames"] == 0
    assert r["pitch_center_cents"] is None
    assert r["vibrato_detected"] is False
    assert "no_steady_frames" in r["notes"]


# ---------------------------------------------------------------------------
# API: POST /api/v1/expression/analyze
# ---------------------------------------------------------------------------

def _vibrato_payload():
    f0, times = _series(lambda t: 18.0 * np.sin(2.0 * np.pi * 6.0 * t))
    return {"f0_hz": f0, "times": times, "ref_hz": REF_HZ}


def test_api_analyze_vibrato(client):
    res = client.post("/api/v1/expression/analyze", json=_vibrato_payload())
    assert res.status_code == 200
    body = res.json()
    assert body["engine"] == "expression.pitch_center.v1"
    assert body["vibrato_detected"] is True
    assert 5.2 < body["vibrato_rate_hz"] < 6.8
    assert body["glide_detected"] is False
    assert abs(body["pitch_center_cents"]) < 3.0
    assert len(body["cents_series"]) == body["n_frames"]


def test_api_analyze_default_ref_hz(client):
    """Omitted ref_hz defaults to C4 = 261.63."""
    payload = _vibrato_payload()
    payload.pop("ref_hz")
    res = client.post("/api/v1/expression/analyze", json=payload)
    assert res.status_code == 200
    # series synthesized against 261.6 → ~ -0.2 cent center vs the 261.63 default
    assert abs(res.json()["pitch_center_cents"]) < 3.0


def test_api_validation_422(client):
    base = _vibrato_payload()

    # empty series
    res = client.post(
        "/api/v1/expression/analyze", json={"f0_hz": [], "times": [], "ref_hz": REF_HZ}
    )
    assert res.status_code == 422

    # non-positive f0
    bad = {**base, "f0_hz": [REF_HZ, -1.0]}
    res = client.post("/api/v1/expression/analyze", json=bad)
    assert res.status_code == 422

    # NaN / Inf f0: httpx 的 json 编码拒绝非有限值(allow_nan=False), 故发送
    # 原始 JSON 令牌(NaN/Infinity — Python json.loads 接受)以验证服务端防线
    raw_body = (
        '{"f0_hz": [261.6, NaN], "times": [0.0, 0.1], "ref_hz": 261.6}'
    )
    res = client.post(
        "/api/v1/expression/analyze",
        content=raw_body,
        headers={"content-type": "application/json"},
    )
    assert res.status_code == 422
    raw_inf = (
        '{"f0_hz": [261.6, Infinity], "times": [0.0, 0.1], "ref_hz": 261.6}'
    )
    res = client.post(
        "/api/v1/expression/analyze",
        content=raw_inf,
        headers={"content-type": "application/json"},
    )
    assert res.status_code == 422

    # length mismatch
    res = client.post(
        "/api/v1/expression/analyze",
        json={**base, "times": base["times"][:-1]},
    )
    assert res.status_code == 422

    # non-increasing times
    res = client.post(
        "/api/v1/expression/analyze",
        json={**base, "times": [0.1, 0.1] + base["times"][2:]},
    )
    assert res.status_code == 422

    # non-positive ref_hz
    res = client.post("/api/v1/expression/analyze", json={**base, "ref_hz": 0.0})
    assert res.status_code == 422

    # non-numeric f0 (pydantic structural validation)
    res = client.post(
        "/api/v1/expression/analyze",
        json={**base, "f0_hz": ["not-a-number"] + base["f0_hz"][1:]},
    )
    assert res.status_code == 422


def test_api_series_too_long_413(client):
    n = 200_001
    payload = {"f0_hz": [261.6] * n, "times": [i * 0.005 for i in range(n)], "ref_hz": 261.6}
    res = client.post("/api/v1/expression/analyze", json=payload)
    assert res.status_code == 413
