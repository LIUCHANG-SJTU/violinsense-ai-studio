"""Maestro teaching-agent tests (V1.0 workflow L).

EN: End-to-end tests against the REAL app (main.py mounted, real endpoint
    functions exercised through the orchestrator):
      - tool orchestration calls the genuine expression/analyze and arrange
        code paths and evidence carries real measured numbers (25-cent note →
        ~25.0 in the message; 6 Hz vibrato → ~6.0 in the message);
      - whitelist rejection for unknown tools (422);
      - session lifecycle: create / feedback / turn cap 409 / unknown 404 /
        session cap 409 / close;
      - legacy chat contract (question + evidence → deterministic coach)
        preserved for the existing Maestro page;
      - reserved /chat answers 409 with a rules-engine fallback hint while the
        Qwen GPU is offline — no fabricated coaching text in either branch.
    All synthetic series sit well INSIDE/OUTSIDE engine gates (like
    test_expression.py) so borderline re-classification cannot pass by luck.

ZH: Maestro 教学智能体测试(V1.0 工作流 L)。对真实 app(main.py 挂载)端到端:
      - 编排真实调用 expression/analyze 与 arrange 代码路径, 证据携带真实测量
        数值(+25 音分音符 → 文案中出现 ~25.0; 6Hz 揉弦 → 文案中出现 ~6.0);
      - 白名单外工具 422 拒绝;
      - 会话生命周期: 创建/反馈/轮次上限 409/未知 404/会话上限 409/关闭;
      - 既有对话契约(question + evidence → 确定性教练)保持不变;
      - GPU 离线时 /chat 返回 409 + 规则式降级提示, 两个分支均不伪造文本。
    合成序列与引擎门限之间留有明显裕度(与 test_expression.py 同纪律)。
"""
from __future__ import annotations

import math
import re

import numpy as np
import pytest

from model_gateway.gateway import get_model_gateway

from backend.app.api import maestro as maestro_mod
from backend.app.api.maestro import (
    ALLOWED_TOOLS,
    MANAGER,
    MAX_SESSIONS,
    MAX_TURNS_PER_SESSION,
    MaestroSessionManager,
)

REF_HZ = 261.6      # 测试参考频率 = 合成频率(零偏) / test reference = synthesis freq
FRAME_HZ = 200.0    # 5ms 帧距, 典型音高跟踪帧率 / typical pitch-tracker frame hop


def _series(cents_at, duration=1.5, frame_hz=FRAME_HZ):
    """Synthesize (f0_hz, times) from a cents-envelope (pure ground truth).

    ZH: 由音分包络合成 f0 序列(纯真值, 无噪声), 与 test_expression.py 同法。
    """
    times = np.arange(0.0, duration, 1.0 / frame_hz)
    cents = np.asarray([cents_at(float(t)) for t in times])
    f0 = REF_HZ * 2.0 ** (cents / 1200.0)
    return f0.tolist(), times.tolist()


def _floats_in(text: str) -> list[float]:
    """Extract decimal numbers cited in a message (for real-value checks).

    ZH: 提取文案中引用的十进制数值(用于"真实数值非占位"断言)。
    """
    return [float(m) for m in re.findall(r"-?\d+\.\d+", text)]


# ---------------------------------------------------------------------------
# Tool orchestration — real expression/analyze call, real numbers in feedback
# 工具编排 — 真实调用 expression/analyze, 反馈含真实数值
# ---------------------------------------------------------------------------

def test_orchestration_expression_real_numbers(client):
    """+25-cent note and 6 Hz vibrato note → feedback cites measured values."""
    f0_flat, times_flat = _series(lambda t: 25.0)          # 常偏 +25 音分
    f0_vib, times_vib = _series(                           # ±18 音分 6Hz 揉弦
        lambda t: 18.0 * math.sin(2 * math.pi * 6.0 * t))
    res = client.post("/api/v1/maestro/feedback", json={
        "practice_data": {
            "pitch_series": [
                {"note_id": "flat_note", "ref_hz": REF_HZ,
                 "f0_hz": f0_flat, "times": times_flat},
                {"note_id": "vib_note", "ref_hz": REF_HZ,
                 "f0_hz": f0_vib, "times": times_vib},
            ],
        },
    })
    assert res.status_code == 200
    body = res.json()
    assert body["source"] == "rules_engine"

    # 证据树: 表达力工具真实结果(两个音符均分析成功)
    # Evidence tree: the expression tool ran for real (both notes analyzed).
    exp = body["evidence"]["tools"]["expression_analyze"]
    assert exp["status"] == "ok"
    assert exp["n_ok"] == 2
    flat = next(n for n in exp["notes"] if n["note_id"] == "flat_note")
    vib = next(n for n in exp["notes"] if n["note_id"] == "vib_note")
    assert abs(flat["pitch_center_cents"] - 25.0) < 1.0     # 真实测得的中心
    assert vib["vibrato_detected"] is True
    assert abs(vib["vibrato_rate_hz"] - 6.0) < 0.5
    assert 30.0 < vib["vibrato_extent_cents"] < 40.0

    # 反馈文案引用真实数值(非占位): 音准(最大偏差音符 ~25.0), 揉弦频率 ~6.0
    # Feedback cites REAL measured numbers (not placeholders).
    intonation = next(f for f in body["feedback"] if f["dimension"] == "intonation")
    assert any(abs(v - 25.0) < 2.0 for v in _floats_in(intonation["message_en"]))
    assert intonation["metrics"]["n_notes"] == 2
    # 两音均值(25 音分偏音 + 0 中心揉弦音)≈ 12.2 → 落在 good 档(≤15)
    # Mean across BOTH notes ≈ 12.2 → "good" band (<=15).
    assert intonation["metrics"]["mean_abs_center_cents"] == pytest.approx(12.3, abs=1.5)
    assert intonation["metrics"]["band"] == "good"
    vibrato = next(f for f in body["feedback"] if f["dimension"] == "vibrato")
    assert any(abs(v - 6.0) < 0.6 for v in _floats_in(vibrato["message_en"]))
    # 阈值表透明可审计 / threshold table is auditable
    assert body["evidence"]["thresholds"]["intonation_band_cents"] == [5.0, 15.0, 30.0]
    assert body["tools_called"][0]["tool"] == "expression_analyze"


def test_intonation_band_and_drill_mapping(client):
    """Single +25-cent note → developing band → sharp-side drone drill (60 BPM).

    ZH: 单音 +25 音分 → developing 档 → 偏高侧给空弦持续音校准(60 BPM,
        与 ModelGateway 既有处方一致); 单音 -25 音分 → 偏低侧给慢速音阶
        锁定(64 BPM)。
    """
    for cents, expected_drill, expected_bpm in (
        (25.0, "drone-intonation", 60),
        (-25.0, "slow-scale-lock", 64),
    ):
        f0, times = _series(lambda t: cents)
        res = client.post("/api/v1/maestro/feedback", json={
            "practice_data": {"pitch_series": [
                {"note_id": "n1", "ref_hz": REF_HZ, "f0_hz": f0, "times": times}]},
        })
        assert res.status_code == 200
        body = res.json()
        intonation = next(f for f in body["feedback"]
                          if f["dimension"] == "intonation")
        assert intonation["metrics"]["band"] == "developing"   # 15-30 档(真实阈值)
        assert intonation["severity"] == "info"
        assert any(abs(abs(v) - abs(cents)) < 2.0
                   for v in _floats_in(intonation["message_en"]))
        drill = next(p for p in body["plan"] if p["id"] == expected_drill)
        assert drill["tempo_bpm"] == expected_bpm


def test_orchestration_arrange_real_call(client):
    """score_notes → real arrange engine run; C-major scale is fully playable."""
    scale = [{"midi": 60 + i, "onset_beats": float(i), "dur_beats": 1.0}
             for i in range(8)]
    res = client.post("/api/v1/maestro/feedback", json={
        "instrument": "violin",
        "practice_data": {"score_notes": scale},
    })
    assert res.status_code == 200
    body = res.json()
    arr = body["evidence"]["tools"]["arrange"]
    assert arr["status"] == "ok"
    assert arr["target"] == "violin"
    assert arr["n_notes"] == 8
    assert arr["n_unplayable"] == 0
    assert arr["fidelity"]["pitch_ratio"] == 1.0
    assert arr["engine"] == "engines.arrange.arranger.v1"
    arrangement = next(f for f in body["feedback"]
                       if f["dimension"] == "arrangement")
    assert arrangement["metrics"]["n_unplayable"] == 0
    # 节奏维度来自真实起始点(8 个独立 onset, 全部对齐 0.25 拍网格)
    # Rhythm dimension from real onsets (8 unique, all on the 0.25-beat grid).
    rhythm = next(f for f in body["feedback"] if f["dimension"] == "rhythm")
    assert rhythm["metrics"]["n_onsets"] == 8
    assert rhythm["metrics"]["grid_aligned_ratio"] == 1.0
    assert rhythm["metrics"]["mean_ioi_beats"] == pytest.approx(1.0)


def test_acoustics_ingest_real_payload(client):
    """Client-supplied audiotools analyze result is validated and ingested."""
    res = client.post("/api/v1/maestro/feedback", json={
        "practice_data": {
            "acoustics": {
                "duration_sec": 2.0, "rms": 0.2, "peak": 0.9, "snr_db": 25.0,
                "spectral_centroid_hz": 2400.0,
                "tuning": {"ref_hz": 440.0, "estimated_f0_hz": 443.1,
                           "deviation_cents": 12.3, "method": "fft_autocorrelation"},
                "decay": {"tau_sec": 0.8, "envelope_db_per_sec": -10.9,
                          "times_sec": [0.1, 0.2], "rms": [0.2, 0.1]},
                "disclaimer": "acoustic hints; not a diagnosis",
            },
        },
    })
    assert res.status_code == 200
    body = res.json()
    aco = body["evidence"]["tools"]["acoustics_ingest"]
    assert aco["status"] == "ok"
    assert aco["source"] == "audiotools.analyze"
    assert aco["acoustics"]["tuning"]["deviation_cents"] == pytest.approx(12.3)
    assert aco["acoustics"]["snr_db"] == 25.0
    # 数组不回显 / arrays are never echoed back
    assert "times_sec" not in aco["acoustics"].get("decay", {})
    assert aco["disclaimer"] == "acoustic hints; not a diagnosis"
    msgs = " ".join(f["message_en"] for f in body["feedback"])
    assert any(abs(v - 12.3) < 0.3 for v in _floats_in(msgs))
    assert any(abs(v - 25.0) < 0.5 for v in _floats_in(msgs))


def test_acoustics_payload_without_known_fields_errors(client):
    """An unrecognizable acoustics payload records an honest error, not fake use."""
    res = client.post("/api/v1/maestro/feedback", json={
        "practice_data": {"acoustics": {"hello": "world"}},
    })
    assert res.status_code == 200
    aco = res.json()["evidence"]["tools"]["acoustics_ingest"]
    assert aco["status"] == "error"
    assert "recognized" in aco["reason"]
    dims = [f["dimension"] for f in res.json()["feedback"]]
    assert "input" in dims   # 无可测证据 → 诚实缺省项 / honest default item


# ---------------------------------------------------------------------------
# Whitelist enforcement
# 白名单强制
# ---------------------------------------------------------------------------

def test_whitelist_rejects_unknown_tool(client):
    res = client.post("/api/v1/maestro/feedback", json={
        "practice_data": {"tools": ["net_search"], "acoustics": {}},
    })
    assert res.status_code == 422
    for tool in sorted(ALLOWED_TOOLS):
        assert tool in res.json()["detail"]


def test_explicit_tool_skipped_when_input_missing(client):
    """Explicit whitelist subset with no matching input → skipped (not error)."""
    res = client.post("/api/v1/maestro/feedback", json={
        "practice_data": {"tools": ["arrange", "expression_analyze"],
                          "score_notes": [{"midi": 60, "onset_beats": 0.0,
                                           "dur_beats": 1.0}]},
    })
    assert res.status_code == 200
    body = res.json()
    statuses = {t["tool"]: t["status"] for t in body["tools_called"]}
    assert statuses == {"arrange": "ok", "expression_analyze": "skipped"}
    assert "no pitch_series provided" in \
        body["evidence"]["tools"]["expression_analyze"]["reason"]


def test_invalid_series_recorded_as_error_not_fabricated(client):
    """Non-increasing times → engine rejects → per-note error, no fake metrics."""
    f0, times = _series(lambda t: 0.0)
    bad_times = list(reversed(times))          # 严格递增被破坏 / breaks ordering
    res = client.post("/api/v1/maestro/feedback", json={
        "practice_data": {"pitch_series": [
            {"note_id": "bad", "ref_hz": REF_HZ, "f0_hz": f0, "times": bad_times}]},
    })
    assert res.status_code == 200
    exp = res.json()["evidence"]["tools"]["expression_analyze"]
    assert exp["notes"][0]["status"] == "error"
    assert exp["n_ok"] == 0
    dims = [f["dimension"] for f in res.json()["feedback"]]
    assert "intonation" not in dims   # 没有可分析音符 → 不产生编造的音准反馈


def test_empty_practice_data_honest_default(client):
    res = client.post("/api/v1/maestro/feedback", json={"practice_data": {}})
    assert res.status_code == 200
    body = res.json()
    assert body["source"] == "rules_engine"
    assert {t["status"] for t in body["tools_called"]} == {"skipped"}
    assert body["feedback"][0]["dimension"] == "input"


def test_feedback_request_requires_content(client):
    """Neither practice_data nor question → 422 (no silent empty answer)."""
    res = client.post("/api/v1/maestro/feedback", json={})
    assert res.status_code == 422


def test_feedback_deterministic(client):
    """Same practice_data → byte-identical feedback/plan/evidence (no RNG)."""
    f0, times = _series(lambda t: 12.0)
    payload = {"practice_data": {"pitch_series": [
        {"note_id": "n1", "ref_hz": REF_HZ, "f0_hz": f0, "times": times}]}}
    b1 = client.post("/api/v1/maestro/feedback", json=payload).json()
    b2 = client.post("/api/v1/maestro/feedback", json=payload).json()
    assert b1["feedback"] == b2["feedback"]
    assert b1["plan"] == b2["plan"]
    assert b1["evidence"] == b2["evidence"]
    assert b1["tools_called"] == b2["tools_called"]


# ---------------------------------------------------------------------------
# Session lifecycle
# 会话生命周期
# ---------------------------------------------------------------------------

def test_session_lifecycle(client):
    sid = client.post("/api/v1/maestro/session", json={"label": "t1"}).json()
    assert sid["mode"] == "rules_engine"
    assert sid["max_turns_per_session"] == MAX_TURNS_PER_SESSION
    session_id = sid["session_id"]
    try:
        # 未知会话 404 / unknown session 404
        res = client.post("/api/v1/maestro/feedback", json={
            "practice_data": {}, "session_id": "nonexistent00"})
        assert res.status_code == 404
        # 带会话反馈记录轮次 / feedback with session records a turn
        f0, times = _series(lambda t: 3.0)
        res = client.post("/api/v1/maestro/feedback", json={
            "practice_data": {"pitch_series": [
                {"note_id": "n", "ref_hz": REF_HZ, "f0_hz": f0, "times": times}]},
            "session_id": session_id,
        })
        assert res.status_code == 200
        body = res.json()
        assert body["session_id"] == session_id
        assert body["turn_index"] == 1
        # 关闭后再用 → 404; 重复关闭 → 404
        assert client.delete(f"/api/v1/maestro/session/{session_id}").json()["closed"]
        res = client.post("/api/v1/maestro/feedback", json={
            "practice_data": {}, "session_id": session_id})
        assert res.status_code == 404
        assert client.delete(
            f"/api/v1/maestro/session/{session_id}").status_code == 404
    finally:
        MANAGER.close_all()


def test_session_turn_cap(client):
    session_id = client.post("/api/v1/maestro/session", json={}).json()["session_id"]
    try:
        light = {"practice_data": {"acoustics": {"duration_sec": 1.0, "snr_db": 30.0}}}
        for i in range(MAX_TURNS_PER_SESSION):
            res = client.post("/api/v1/maestro/feedback",
                              json={**light, "session_id": session_id})
            assert res.status_code == 200
            assert res.json()["turn_index"] == i + 1
        res = client.post("/api/v1/maestro/feedback",
                          json={**light, "session_id": session_id})
        assert res.status_code == 409
        assert str(MAX_TURNS_PER_SESSION) in res.json()["detail"]
    finally:
        MANAGER.close_all()


def test_session_cap(client):
    ids = []
    try:
        for _ in range(MAX_SESSIONS):
            ids.append(client.post("/api/v1/maestro/session", json={}).json()["session_id"])
        res = client.post("/api/v1/maestro/session", json={})
        assert res.status_code == 409
        assert str(MAX_SESSIONS) in res.json()["detail"]
    finally:
        MANAGER.close_all()


def test_session_manager_unit_cap(monkeypatch):
    """Direct manager test with a small cap (no HTTP, no singleton pollution)."""
    monkeypatch.setattr(maestro_mod, "MAX_SESSIONS", 2)
    mgr = MaestroSessionManager()
    mgr.create()
    mgr.create()
    with pytest.raises(RuntimeError):
        mgr.create()
    mgr.close_all()


# ---------------------------------------------------------------------------
# Legacy chat contract (existing Maestro page must keep working unchanged)
# 既有对话契约(现有 Maestro 页必须保持不变)
# ---------------------------------------------------------------------------

def test_legacy_coach_contract_preserved(client):
    res = client.post("/api/v1/maestro/feedback", json={
        "question": "How is my intonation?",
        "instrument": "violin",
        "language": "en",
        "preferred_provider": "auto",
        "evidence": {"mean_cents_error": 18.0, "target_note": "A4",
                     "vibrato_rate_hz": 5.5, "vibrato_extent_cents": 40.0},
    })
    assert res.status_code == 200
    body = res.json()
    assert body["provider_used"] == "deterministic-maestro"
    assert body["reply"]["en"] and body["reply"]["zh"]
    assert body["citations"], "gateway must cite the attached real metrics"
    assert any(c["metric"] == "mean_cents_error" and c["value"] == 18.0
               for c in body["citations"])


# ---------------------------------------------------------------------------
# Reserved Qwen chat endpoint — 409 + rules fallback while GPU offline
# 预留 Qwen 对话端点 — GPU 离线时 409 + 规则式降级提示
# ---------------------------------------------------------------------------

def test_chat_409_with_rules_fallback_when_gpu_offline(client, monkeypatch):
    """No Qwen weights/GPU → 409; the hint must point at the rules engine."""
    gw = get_model_gateway()
    monkeypatch.delenv("VIOLINSENSE_QWEN_OMNI_PATH", raising=False)
    monkeypatch.setattr(gw.qwen, "model_path", None)   # 强制离线(与部署态一致)
    res = client.post("/api/v1/maestro/chat", json={"question": "teach me vibrato"})
    assert res.status_code == 409
    detail = res.json()["detail"]
    assert detail["error"] == "qwen_unavailable"
    assert detail["fallback_source"] == "rules_engine"
    assert "/api/v1/maestro/feedback" in detail["fallback_en"]
    assert "规则式" in detail["fallback_zh"]
    assert "reply" not in detail   # 绝不伪造模型文本 / never fabricate model text


def test_session_creation_reports_qwen_availability_honestly(client, monkeypatch):
    gw = get_model_gateway()
    monkeypatch.setattr(gw.qwen, "model_path", None)
    body = client.post("/api/v1/maestro/session", json={}).json()
    try:
        assert body["qwen_available"] is False   # 无 GPU → 如实 false
        assert body["mode"] == "rules_engine"
    finally:
        MANAGER.close_all()
