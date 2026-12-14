"""API contract tests: the response must satisfy web/src/data/types.ts."""
import io

import soundfile as sf


def test_health(client):
    res = client.get("/api/v1/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert "numpy_yin" in body["engines"]


def test_models_registry(client):
    res = client.get("/api/v1/models")
    assert res.status_code == 200
    engines = res.json()["engines"]
    assert any(e["name"] == "numpy_yin" and e["available"] for e in engines)


def test_analysis_end_to_end(client, sine_440_wav):
    res = client.post(
        "/api/v1/analysis",
        files={"file": ("a4.wav", sine_440_wav, "audio/wav")},
        data={"target_note": "A4", "recording_type": "single_note"},
    )
    assert res.status_code == 200
    a = res.json()["analysis"]
    # frontend contract fields all present
    for key in (
        "sample_id", "title", "engine", "recording_type", "target_note",
        "target_frequency_hz", "duration_sec", "summary", "pitch_curve",
        "feedback", "source",
    ):
        assert key in a, f"missing contract field {key}"
    assert a["target_note"] == "A4"
    assert a["target_frequency_hz"] == 440.0
    assert abs(a["summary"]["median_cents_error"]) <= 5.0
    assert a["summary"]["voiced_ratio"] > 0.9
    assert len(a["pitch_curve"]) > 100
    assert a["feedback"]["band"] == "excellent"
    assert a["source"]["can_show_publicly"] is False

    # retrievable afterwards (frontend can refetch like today's static JSONs)
    aid = res.json()["analysis_id"]
    got = client.get(f"/api/v1/analysis/{aid}")
    assert got.status_code == 200
    assert got.json()["summary"]["median_f0_hz"] == a["summary"]["median_f0_hz"]


def test_frequency_target_accepted(client, sine_440_wav):
    res = client.post(
        "/api/v1/analysis",
        files={"file": ("a4.wav", sine_440_wav, "audio/wav")},
        data={"target_frequency_hz": 443.0},
    )
    assert res.status_code == 200
    a = res.json()["analysis"]
    assert a["target_note"] == "A4"  # 443 Hz is only ~12 cents above A4
    assert a["summary"]["median_cents_error"] < -5.0  # recording reads flat vs 443


def test_invalid_note_rejected(client, sine_440_wav):
    res = client.post(
        "/api/v1/analysis",
        files={"file": ("a4.wav", sine_440_wav, "audio/wav")},
        data={"target_note": "banana"},
    )
    assert res.status_code == 422


def test_missing_target_rejected(client, sine_440_wav):
    res = client.post(
        "/api/v1/analysis",
        files={"file": ("a4.wav", sine_440_wav, "audio/wav")},
    )
    assert res.status_code == 422


def test_bad_extension_rejected(client):
    res = client.post(
        "/api/v1/analysis",
        files={"file": ("notes.txt", b"hello", "text/plain")},
        data={"target_note": "A4"},
    )
    assert res.status_code == 415


def test_analysis_404(client):
    assert client.get("/api/v1/analysis/deadbeef00").status_code == 404
    # path traversal attempts must not pass through
    assert client.get("/api/v1/analysis/..%2F..%2Fetc%2Fpasswd").status_code in (404, 422)
