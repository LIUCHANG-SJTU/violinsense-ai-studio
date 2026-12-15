"""转谱 API 契约测试(P1-2): 幂等、409、公开视图、MIDI 下载加固。

使用 InMemory 队列 + TestClient(不需要 PG/Worker):
  - 同键同音频(内容寻址同名) → 同一 job_id
  - 同键不同音频内容 → 409
  - 响应为公开白名单视图: 无 lease_token / 绝对路径 / payload
  - MIDI 下载: job_type 校验 + 受控目录校验
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from backend.app import config  # noqa: E402

from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture()
def client(monkeypatch, tmp_path):
    # 隔离: config 数据目录重绑至 tmp_path — 端点校验(config.DATA_DIR)与
    # 测试产物同源, 不触正式数据。Isolation: rebind config dirs to tmp_path.
    from backend.app import config

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "AUDIO_DIR", tmp_path / "audio")
    monkeypatch.setattr(config, "ANALYSES_DIR", tmp_path / "analyses")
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



# ---- P1-2: MIDI 下载加固(状态/类型/受控目录/相似前缀/符号链接逃逸/410) ----

def _succeeded_tx_job(client, tmp_path, midi_bytes=b"MThd\x00", midi_sub="attempts",
                      extra_dir="", symlink_target=None):
    """直接向内存队列注入一个 succeeded 转录任务, 产物路径可控。

    产物文件构造在 config.DATA_DIR 受控目录内(与端点校验同源),
    tmp_path 参数保留仅为签名兼容。
    Artifacts are built under the REAL config.DATA_DIR so the endpoint's
    controlled-directory check is exercised against production semantics.
    """
    from backend.app.database import job_queue
    from backend.app import config

    attempts = (config.DATA_DIR / "midi" / "attempts").resolve()
    target_dir = attempts
    if extra_dir:
        target_dir = attempts / extra_dir
    target_dir.mkdir(parents=True, exist_ok=True)
    f = target_dir / "out.mid"
    f.write_bytes(midi_bytes)
    if symlink_target is not None:
        link = target_dir / "escape.mid"
        os.symlink(symlink_target, link)
        f = link
    job = job_queue._GLOBAL_MEMORY_QUEUE.enqueue(
        "transcription", {"audio_sha256": "x" * 64})
    rec = job_queue._GLOBAL_MEMORY_QUEUE.get(job.id)
    rec.status = "succeeded"
    rec.result = {"midi_path": str(f), "n_notes": 3}
    job_queue._GLOBAL_MEMORY_QUEUE._jobs[job.id] = rec
    return job.id


def test_midi_download_requires_succeeded(client):
    job = client.post("/api/v1/transcribe",
                      files={"file": ("a.wav", _wav_bytes(440.0), "audio/wav")},
                      data={"instrument": "piano", "idempotency_key": "dl-1"})
    jid = job.json()["job_id"]
    r = client.get(f"/api/v1/transcription/{jid}/midi")
    assert r.status_code == 409  # queued 不可下载


def test_midi_download_wrong_job_type_rejected(client, tmp_path):
    jid = _succeeded_tx_job(client, tmp_path, midi_sub="wrongtype")
    # 手工改 job_type 为 generation → 拒绝
    from backend.app.database import job_queue
    rec = job_queue._GLOBAL_MEMORY_QUEUE.get(jid)
    rec.job_type = "generation"
    r = client.get(f"/api/v1/transcription/{jid}/midi")
    assert r.status_code == 409


def test_midi_download_outside_controlled_rejected(client, tmp_path):
    from backend.app import config
    outside = config.DATA_DIR / "outside.mid"
    outside.write_bytes(b"MThd\x00")
    jid = _succeeded_tx_job(client, tmp_path)
    from backend.app.database import job_queue
    rec = job_queue._GLOBAL_MEMORY_QUEUE.get(jid)
    rec.result = {"midi_path": str(outside)}
    r = client.get(f"/api/v1/transcription/{jid}/midi")
    assert r.status_code == 403


def test_midi_download_similar_prefix_dir_rejected(client, tmp_path):
    """midi_other(相似前缀兄弟目录)内的文件必须被拒 — startswith 陷阱回归。"""
    from backend.app import config
    sibling = config.DATA_DIR / "midi_other" / "attempts"
    sibling.mkdir(parents=True, exist_ok=True)
    f = sibling / "out.mid"
    f.write_bytes(b"MThd\x00")
    jid = _succeeded_tx_job(client, tmp_path)
    from backend.app.database import job_queue
    rec = job_queue._GLOBAL_MEMORY_QUEUE.get(jid)
    rec.result = {"midi_path": str(f)}
    r = client.get(f"/api/v1/transcription/{jid}/midi")
    assert r.status_code == 403


def test_midi_download_symlink_escape_rejected(client, tmp_path):
    """attempts 内符号链接指向外部目标 → resolve() 边界必须拒绝。"""
    outside = tmp_path / "escaped.mid"
    outside.write_bytes(b"MThd\x00")
    jid = _succeeded_tx_job(client, tmp_path)
    from backend.app.database import job_queue
    from backend.app import config
    rec = job_queue._GLOBAL_MEMORY_QUEUE.get(jid)
    rec.result = {"midi_path": str(outside)}
    link_root = config.DATA_DIR / "midi" / "attempts" / "linkdir"
    link_root.mkdir(parents=True, exist_ok=True)
    link = link_root / "escape.mid"
    if link.is_symlink() or link.exists():
        link.unlink()  # 上轮残留链接清理(测试幂等)
    os.symlink(outside, link)
    rec.result = {"midi_path": str(link)}
    r = client.get(f"/api/v1/transcription/{jid}/midi")
    assert r.status_code == 403


def test_midi_download_missing_file_410(client, tmp_path):
    jid = _succeeded_tx_job(client, tmp_path)
    from backend.app.database import job_queue
    rec = job_queue._GLOBAL_MEMORY_QUEUE.get(jid)
    rec.result = {"midi_path": str(config.DATA_DIR / "midi" / "attempts" / "gone.mid")}
    r = client.get(f"/api/v1/transcription/{jid}/midi")
    assert r.status_code == 410
