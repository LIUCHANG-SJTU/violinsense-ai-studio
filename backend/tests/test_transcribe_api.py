"""转谱 API 契约测试(P1-2): 幂等、409、公开视图、MIDI 下载加固。

使用 InMemory 队列 + TestClient(不需要 PG/Worker):
  - 同键同音频(内容寻址同名) → 同一 job_id
  - 同键不同音频内容 → 409
  - 响应为公开白名单视图: 无 lease_token / 绝对路径 / payload
  - MIDI 下载: job_type 校验 + 受控目录校验
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture()
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("VIOLINSENSE_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from backend.app.main import app

    # 每测试全新内存队列(模块级单例换新)
    from backend.app.database import job_queue

    monkeypatch.setattr(job_queue, "_GLOBAL_MEMORY_QUEUE",
                        job_queue.InMemoryJobQueue())
    return TestClient(app)


def _wav_bytes(freq: float = 440.0, dur: float = 1.0) -> bytes:
    import io

    import soundfile as sf

    t = np.linspace(0, dur, int(22050 * dur), dtype=np.float32)
    y = (0.2 * np.sin(2 * np.pi * freq * t)).astype(np.float32)
    buf = io.BytesIO()
    sf.write(buf, y, 22050, format="WAV")
    return buf.getvalue()


def test_transcribe_idempotent_same_audio_same_key(client):
    wav = _wav_bytes(440.0)
    r1 = client.post("/api/v1/transcribe",
                     files={"file": ("a.wav", wav, "audio/wav")},
                     data={"instrument": "piano", "idempotency_key": "k1"})
    r2 = client.post("/api/v1/transcribe",
                     files={"file": ("a.wav", wav, "audio/wav")},
                     data={"instrument": "piano", "idempotency_key": "k1"})
    assert r1.status_code == 200 and r2.status_code == 200
    assert r1.json()["job_id"] == r2.json()["job_id"]


def test_transcribe_same_key_different_content_409(client):
    client.post("/api/v1/transcribe",
                files={"file": ("a.wav", _wav_bytes(440.0), "audio/wav")},
                data={"instrument": "piano", "idempotency_key": "k2"})
    r = client.post("/api/v1/transcribe",
                    files={"file": ("b.wav", _wav_bytes(523.25), "audio/wav")},
                    data={"instrument": "piano", "idempotency_key": "k2"})
    assert r.status_code == 409


def test_transcribe_rejects_bad_extension(client):
    r = client.post("/api/v1/transcribe",
                    files={"file": ("x.txt", b"1,2,3", "text/plain")},
                    data={"instrument": "piano"})
    assert r.status_code == 415


def test_public_view_strips_sensitive_fields(client):
    client.post("/api/v1/transcribe",
                files={"file": ("a.wav", _wav_bytes(440.0), "audio/wav")},
                data={"instrument": "piano", "idempotency_key": "k3"})
    jobs = client.get("/api/v1/jobs").json()["jobs"]
    assert len(jobs) >= 1
    blob = json.dumps(jobs)
    for forbidden in ("lease_token", "audio_path", "payload", "/dssg", "midi_path"):
        assert forbidden not in blob, f"leaked: {forbidden}"
    assert all(j["status"] == "queued" for j in jobs)

