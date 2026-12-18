"""Music Studio API/Worker 契约测试(V1.0 Workflow K)。

范围(P0-评审对齐):
  1. 契约校验: prompt 缺失/过短/纯空白、bpm/时长越界 → 422;
  2. 队列入队: job_type="musicgen", payload 落库, 幂等(同键同 payload 同任务,
     同键不同 payload 409);
  3. capability 结构: available/pending/unavailable 三态由环境与探测函数决定,
     结构字段齐全;
  4. Worker honest-fail: GPU 未就绪 → 状态 failed + "ACE-Step GPU 未就绪",
     无产物落盘; 推理接线点未接线时绝不伪造音频; 注入假推理后完整成功路径。

自验用独立 FastAPI app(只挂 musicgen 路由) — 不 import backend.app.main,
不触碰 main.py / App.tsx / 回归脚本。队列用 InMemoryJobQueue, 无需 PG/GPU。
"""
from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend.app.database import job_queue  # noqa: E402
from backend.app.services import ace_capability  # noqa: E402
from backend.app.services.ace_capability import AceCapability  # noqa: E402


def _make_app() -> FastAPI:
    """独立 FastAPI app: 仅挂 musicgen 路由(自验隔离, 不动 main.py)。"""
    from backend.app.api import musicgen

    app = FastAPI()
    app.include_router(musicgen.router, prefix="/api/v1")
    return app


@pytest.fixture()
def client(monkeypatch, tmp_path):
    """隔离: 数据目录重绑 tmp_path, 全新内存队列, 清空 ACE-Step 环境变量。"""
    from backend.app import config

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setenv("VIOLINSENSE_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("VIOLINSENSE_ACE_STEP_PATH", raising=False)
    monkeypatch.delenv("VIOLINSENSE_ACE_STEP_PYTHON", raising=False)
    monkeypatch.setattr(job_queue, "_GLOBAL_MEMORY_QUEUE", job_queue.InMemoryJobQueue())
    return TestClient(_make_app())


def _cap(capability: str, missing: list[str] | None = None) -> AceCapability:
    """构造确定性的能力报告(绕开真实 GPU/主机差异)。"""
    return AceCapability(
        capability=capability,
        configured=capability != "unavailable",
        weights_present=capability == "available",
        checkpoint_files=3 if capability == "available" else 0,
        gpu_ready=capability == "available",
        interpreter_ready=capability == "available",
        detail=f"unit-test capability={capability}",
        missing=missing or ([] if capability == "available" else ["cuda"]),
    )


# ---- 1. 契约校验(422) --------------------------------------------------------

def test_generate_422_missing_prompt(client):
    r = client.post("/api/v1/musicgen/generate", json={})
    assert r.status_code == 422


def test_generate_422_prompt_too_short(client):
    r = client.post("/api/v1/musicgen/generate", json={"prompt": "a"})
    assert r.status_code == 422


def test_generate_422_blank_prompt(client):
    r = client.post("/api/v1/musicgen/generate", json={"prompt": "   "})
    assert r.status_code == 422


def test_generate_422_bpm_out_of_range(client):
    r = client.post("/api/v1/musicgen/generate", json={"prompt": "warm strings", "bpm": 999})
    assert r.status_code == 422


def test_generate_422_duration_out_of_range(client):
    r = client.post(
        "/api/v1/musicgen/generate",
        json={"prompt": "warm strings", "duration_sec": 3},
    )
    assert r.status_code == 422


def test_generate_422_with_vocals_wrong_type(client):
    r = client.post(
        "/api/v1/musicgen/generate",
        json={"prompt": "warm strings", "with_vocals": "yes-please"},
    )
    assert r.status_code == 422


# ---- 2. 队列入队 --------------------------------------------------------------


def test_generate_enqueues_musicgen_job(client):
    body = client.post(
        "/api/v1/musicgen/generate",
        json={"prompt": "warm string quartet", "style": "cinematic",
              "bpm": 96, "duration_sec": 30, "with_vocals": False},
    )
    assert body.status_code == 200
    data = body.json()
    # 结果契约字段齐全
    for key in ("job_id", "status", "audio_url", "error", "honest_notice", "capability"):
        assert key in data
    assert data["status"] == "queued"
    # 绝不伪造音频: 未生成前 audio_url 必须为 None
    assert data["audio_url"] is None
    assert data["error"] is None
    assert data["capability"] in {"available", "pending", "unavailable"}

    job = job_queue._GLOBAL_MEMORY_QUEUE.get(data["job_id"])
    assert job is not None
    assert job.job_type == "musicgen"
    assert job.payload["prompt"] == "warm string quartet"
    assert job.payload["style"] == "cinematic"
    assert job.payload["bpm"] == 96
    assert job.payload["duration_sec"] == 30
    assert job.payload["with_vocals"] is False
    assert job.payload["engine"] == "ace-step-1.5"


def test_generate_idempotent_same_key_same_payload(client):
    payload = {"prompt": "calm piano", "idempotency_key": "mg-k1"}
    r1 = client.post("/api/v1/musicgen/generate", json=payload)
    r2 = client.post("/api/v1/musicgen/generate", json=payload)
    assert r1.status_code == 200 and r2.status_code == 200
    assert r1.json()["job_id"] == r2.json()["job_id"]


def test_generate_same_key_different_payload_409(client):
    client.post("/api/v1/musicgen/generate",
                json={"prompt": "calm piano", "bpm": 90, "idempotency_key": "mg-k2"})
    r = client.post("/api/v1/musicgen/generate",
                    json={"prompt": "calm piano", "bpm": 120, "idempotency_key": "mg-k2"})
    assert r.status_code == 409


# ---- 3. capability 结构与三态 -------------------------------------------------


def test_capability_structure_and_unavailable_without_env(client):
    body = client.get("/api/v1/musicgen/capability")
    assert body.status_code == 200
    data = body.json()
    for key in ("capability", "configured", "weights_present", "checkpoint_files",
                "gpu_ready", "interpreter_ready", "missing", "detail",
                "path_env", "interpreter_env", "checked_at"):
        assert key in data, f"capability missing key: {key}"
    assert data["capability"] in {"available", "pending", "unavailable"}
    # 未配置 VIOLINSENSE_ACE_STEP_PATH → unavailable(如实)
    assert data["capability"] == "unavailable"
    assert data["configured"] is False
    assert data["weights_present"] is False
    assert data["missing"] == ["configuration"]


def test_capability_pending_when_weights_staging_no_cuda(client, monkeypatch, tmp_path):
    """已配置但无 CUDA → pending(权重目录里放假 checkpoint 文件模拟已暂存)。"""
    weights = tmp_path / "ace-weights"
    weights.mkdir()
    (weights / "model.safetensors").write_bytes(b"stub")
    monkeypatch.setenv("VIOLINSENSE_ACE_STEP_PATH", str(weights))
    monkeypatch.setattr(ace_capability, "_cuda_available", lambda: False)
    monkeypatch.setattr(ace_capability, "_ace_interpreter_ready", lambda: True)

    data = client.get("/api/v1/musicgen/capability").json()
    assert data["capability"] == "pending"
    assert data["configured"] is True
    assert data["weights_present"] is True
    assert data["checkpoint_files"] >= 1
    assert data["gpu_ready"] is False
    assert "cuda" in data["missing"]


def test_capability_pending_when_interpreter_missing(client, monkeypatch, tmp_path):
    weights = tmp_path / "ace-weights"
    weights.mkdir()
    (weights / "m.pt").write_bytes(b"stub")
    monkeypatch.setenv("VIOLINSENSE_ACE_STEP_PATH", str(weights))
    monkeypatch.setenv("VIOLINSENSE_ACE_STEP_PYTHON", str(tmp_path / "no-such-python"))
    monkeypatch.setattr(ace_capability, "_cuda_available", lambda: True)

    data = client.get("/api/v1/musicgen/capability").json()
    assert data["capability"] == "pending"
    assert data["interpreter_ready"] is False
    assert "interpreter" in data["missing"]


def test_capability_available_with_all_prereqs(client, monkeypatch, tmp_path):
    weights = tmp_path / "ace-weights"
    weights.mkdir()
    (weights / "m.safetensors").write_bytes(b"stub")
    monkeypatch.setenv("VIOLINSENSE_ACE_STEP_PATH", str(weights))
    monkeypatch.setattr(ace_capability, "_cuda_available", lambda: True)
    monkeypatch.setattr(ace_capability, "_ace_interpreter_ready", lambda: True)

    data = client.get("/api/v1/musicgen/capability").json()
    assert data["capability"] == "available"
    assert data["missing"] == []


def test_generate_notice_is_capability_honest(client, monkeypatch):
    """pending 时入队响应必须如实说"未就绪/排队", 不许暗示马上出音频。"""
    monkeypatch.setattr(
        "backend.app.api.musicgen.detect_capability", lambda: _cap("pending")
    )
    data = client.post(
        "/api/v1/musicgen/generate", json={"prompt": "night jazz"}
    ).json()
    assert data["capability"] == "pending"
    notice = data["honest_notice"].lower()
    assert "not ready" in notice and "queued" in notice
    assert "no audio is fabricated" in notice


# ---- 4. Worker honest-fail / 接线点诚实性 / 成功路径 --------------------------

@pytest.fixture()
def worker_env(monkeypatch, tmp_path):
    """导入 worker 模块: 全新内存队列 + 重绑数据目录, 导入侧零副作用。"""
    import backend.workers.musicgen_worker as w

    fresh = job_queue.InMemoryJobQueue()
    monkeypatch.setattr(w, "queue", fresh)
    monkeypatch.setattr(w, "DATA_DIR", tmp_path)
    monkeypatch.setattr(w, "ATTEMPTS_DIR", tmp_path / "musicgen" / "attempts")
    monkeypatch.setenv("VIOLINSENSE_DATA_DIR", str(tmp_path))
    return w, fresh


_MG_PAYLOAD = {"prompt": "warm strings", "bpm": 96, "duration_sec": 10,
               "engine": "ace-step-1.5"}


def test_worker_honest_fail_when_gpu_not_ready(worker_env, monkeypatch):
    """GPU 未就绪 → failed + "ACE-Step GPU 未就绪", 零产物落盘。"""
    w, queue = worker_env
    monkeypatch.setattr(w, "detect_capability",
                        lambda device=None: _cap("pending", missing=["cuda", "weights"]))

    job = queue.enqueue("musicgen", dict(_MG_PAYLOAD))
    claimed = queue.claim_next("unit-worker", job_types=["musicgen"])
    assert claimed is not None and claimed.lease_token
    w.run_job(claimed, claimed.lease_token)

    final = queue.get(job.id)
    assert final is not None
    assert final.status == "failed", f"expected honest fail; got {final.status}"
    assert final.error_message is not None
    assert final.error_message.startswith("ACE-Step GPU 未就绪")
    assert "cuda" in final.error_message
    # 未就绪路径绝不写产物
    assert not (w.ATTEMPTS_DIR / job.id).exists()


def test_worker_unwired_inference_never_fabricates(worker_env, monkeypatch):
    """R6.4 更新(接线已落地 415ce40): 能力 available 但推理环境缺失
    (ACE 源码/权重目录不存在)→ RuntimeError(诚实), 不落任何音频。
    "不伪造音频"契约不变 — 判据仍是产物文件为零。"""
    w, queue = worker_env
    monkeypatch.setattr(w, "detect_capability", lambda device=None: _cap("available"))
    monkeypatch.setenv("VIOLINSENSE_ACE_REPO", "/nonexistent_ace_repo_r64")
    monkeypatch.setenv("ACE_STEP_MODEL_PATH", "/nonexistent_ace_weights_r64")

    job = queue.enqueue("musicgen", dict(_MG_PAYLOAD))
    claimed = queue.claim_next("unit-worker", job_types=["musicgen"])
    assert claimed is not None
    with pytest.raises(RuntimeError, match="missing"):
        w.run_job(claimed, claimed.lease_token)
    # attempt 目录允许存在(推理前创建供产物写入), 但绝不允许任何音频/元数据
    # 产物落盘 — "不伪造音频"的判据是产物文件, 不是目录。
    # The attempt dir may exist (created pre-inference as the write target), but
    # zero audio/metadata artifacts may land — honesty is judged on files.
    job_dir = w.ATTEMPTS_DIR / job.id
    artifacts = [p for p in job_dir.rglob("*") if p.is_file()] if job_dir.exists() else []
    assert artifacts == [], f"fabricated artifacts found: {artifacts}"


def _write_real_wav(path: Path, dur: float = 0.3) -> float:
    import soundfile as sf

    t = np.linspace(0, dur, int(22050 * dur), dtype=np.float32)
    sf.write(path, 0.2 * np.sin(2 * np.pi * 440.0 * t), 22050, format="WAV")
    return dur


def test_worker_completes_with_real_inference_stub(worker_env, monkeypatch):
    """接线后成功路径(注入真实 WAV 的替身推理): 产物隔离 + 恰好一次 complete。"""
    w, queue = worker_env
    monkeypatch.setattr(w, "detect_capability", lambda device=None: _cap("available"))

    def fake_inference(payload, attempt_dir: Path) -> Path:
        out = attempt_dir / "out.wav"
        _write_real_wav(out)
        return out

    monkeypatch.setattr(w, "_run_inference", fake_inference)

    job = queue.enqueue("musicgen", dict(_MG_PAYLOAD))
    claimed = queue.claim_next("unit-worker", job_types=["musicgen"])
    assert claimed is not None and claimed.lease_token
    token = claimed.lease_token
    w.run_job(claimed, token)

    final = queue.get(job.id)
    assert final is not None and final.status == "succeeded"
    audio_path = Path(final.result["audio_path"])
    assert audio_path.is_file()
    # 产物必须落在 attempt 隔离目录(attempts/{job_id}/{token}/)
    assert audio_path.parent == (w.ATTEMPTS_DIR / job.id / token)
    assert final.result["sha256_audio"]
    assert 0.25 < final.result["duration_sec"] < 0.35
    assert final.result["sample_rate"] == 22050
    meta = json.loads((w.ATTEMPTS_DIR / job.id / token / "metadata.json").read_text())
    assert meta["job_id"] == job.id
    assert meta["sha256_audio"] == final.result["sha256_audio"]


def test_worker_run_job_stops_heartbeat_on_exception(worker_env, monkeypatch):
    """推理抛错时心跳线程必须被 finally 停止(join 完成), 不残留自旋线程。"""
    w, queue = worker_env
    monkeypatch.setattr(w, "detect_capability", lambda device=None: _cap("available"))

    def boom(payload, attempt_dir: Path) -> Path:
        raise RuntimeError("inference exploded")

    monkeypatch.setattr(w, "_run_inference", boom)
    job = queue.enqueue("musicgen", dict(_MG_PAYLOAD))
    claimed = queue.claim_next("unit-worker", job_types=["musicgen"])
    assert claimed is not None
    with pytest.raises(RuntimeError, match="exploded"):
        w.run_job(claimed, claimed.lease_token)
    # finally 已 join 心跳线程 — 用 CPython 线程对象的 _target 名核对(仅测试用)
    leftovers = [t for t in threading.enumerate()
                 if getattr(t, "_target", None) is not None
                 and getattr(t._target, "__name__", "") == "heartbeat_loop"]
    assert not leftovers, "heartbeat thread leaked after exception path"


# ---- 5. 公开视图与音频下载加固 ------------------------------------------------


def test_musicgen_job_view_strips_internal_fields(client):
    submit = client.post("/api/v1/musicgen/generate", json={"prompt": "ambient pads"})
    jid = submit.json()["job_id"]
    r = client.get(f"/api/v1/musicgen/jobs/{jid}")
    assert r.status_code == 200
    blob = json.dumps(r.json())
    for forbidden in ("lease_token", "payload", "audio_path", "worker_id", "metadata_path"):
        assert forbidden not in blob, f"leaked: {forbidden}"
    body = r.json()
    assert body["job_type"] == "musicgen"
    assert body["status"] == "queued"
    assert body["result"]["has_audio"] is False
    assert body["result"]["audio_url"] is None


def test_musicgen_job_view_404(client):
    assert client.get("/api/v1/musicgen/jobs/no-such-job").status_code == 404


def test_audio_download_requires_succeeded(client):
    submit = client.post("/api/v1/musicgen/generate", json={"prompt": "lofi loop"})
    jid = submit.json()["job_id"]
    assert client.get(f"/api/v1/musicgen/audio/{jid}").status_code == 409


def _inject_succeeded_musicgen_job(audio_file: Path) -> str:
    job = job_queue._GLOBAL_MEMORY_QUEUE.enqueue("musicgen", dict(_MG_PAYLOAD))
    rec = job_queue._GLOBAL_MEMORY_QUEUE.get(job.id)
    assert rec is not None
    rec.status = "succeeded"
    rec.result = {
        "audio_path": str(audio_file),
        "sha256_audio": "a" * 64,
        "duration_sec": 0.3,
        "sample_rate": 22050,
        "engine": "ace-step-1.5",
        "model": "ace-step-1.5",
    }
    job_queue._GLOBAL_MEMORY_QUEUE._jobs[job.id] = rec
    return job.id


def test_audio_download_serves_real_file(client, tmp_path):
    from backend.app import config

    f = config.DATA_DIR / "musicgen" / "attempts" / "job-1" / "tok" / "out.wav"
    f.parent.mkdir(parents=True, exist_ok=True)
    _write_real_wav(f)
    jid = _inject_succeeded_musicgen_job(f)

    r = client.get(f"/api/v1/musicgen/audio/{jid}")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("audio/wav")
    # 视图此时给出 audio_url
    view = client.get(f"/api/v1/musicgen/jobs/{jid}").json()
    assert view["result"]["has_audio"] is True
    assert view["result"]["audio_url"] == f"/api/v1/musicgen/audio/{jid}"


def test_audio_download_wrong_job_type_rejected(client, tmp_path):
    from backend.app import config

    f = config.DATA_DIR / "musicgen" / "attempts" / "out.wav"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(b"RIFFxxxx")
    jid = _inject_succeeded_musicgen_job(f)
    rec = job_queue._GLOBAL_MEMORY_QUEUE.get(jid)
    assert rec is not None
    rec.job_type = "generation"  # 冒充成其他类型 → 必须拒绝
    r = client.get(f"/api/v1/musicgen/audio/{jid}")
    assert r.status_code == 409


def test_audio_download_outside_controlled_rejected(client, tmp_path):
    """受控目录(musicgen/attempts)之外的路径 → 403(resolve+relative_to 边界)。"""
    from backend.app import config

    outside = config.DATA_DIR / "escape.wav"
    outside.write_bytes(b"RIFFxxxx")
    jid = _inject_succeeded_musicgen_job(outside)
    assert client.get(f"/api/v1/musicgen/audio/{jid}").status_code == 403


def test_audio_download_similar_prefix_dir_rejected(client, tmp_path):
    """musicgen_other(相似前缀兄弟目录)内的文件必须被拒 — startswith 陷阱回归。"""
    from backend.app import config

    sibling = config.DATA_DIR / "musicgen_other" / "attempts"
    sibling.mkdir(parents=True, exist_ok=True)
    f = sibling / "out.wav"
    f.write_bytes(b"RIFFxxxx")
    jid = _inject_succeeded_musicgen_job(f)
    assert client.get(f"/api/v1/musicgen/audio/{jid}").status_code == 403


def test_audio_download_missing_file_410(client, tmp_path):
    from backend.app import config

    f = config.DATA_DIR / "musicgen" / "attempts" / "gone" / "out.wav"
    f.parent.mkdir(parents=True, exist_ok=True)  # 目录在, 文件不在 → 410
    jid = _inject_succeeded_musicgen_job(f)
    assert client.get(f"/api/v1/musicgen/audio/{jid}").status_code == 410
