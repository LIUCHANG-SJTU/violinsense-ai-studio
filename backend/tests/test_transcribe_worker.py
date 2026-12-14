"""Worker 控制流单元测试(轻量, 无 GPU/无 Slurm): 先抓逻辑错误再上集群。

重点回归(V0.5 评审 §三.P0-1/2/3):
  1. 成功路径绝不误判失租 — 上一版的 finally:abort.set() 让正常完成也被放弃。
  2. 心跳被拒(失租)→ 不写产物、不提交。
  3. 产物落在 attempts/{job_id}/{token}/ 且 DB 引用该不可变路径(无移动)。
用真实 InMemoryJobQueue(语义与 PG 实现对齐) + stub basic_pitch 模型。
"""
from __future__ import annotations

import sys
import types
from pathlib import Path
from unittest import mock

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))


class _FakeMidiData:
    """最小可写 MIDI 替身: 用 pretty_midi 生成真实字节, 保证产物可回读解析。"""

    def write(self, path) -> None:
        import pretty_midi

        pm = pretty_midi.PrettyMIDI()
        inst = pretty_midi.Instrument(program=0)
        inst.notes.append(pretty_midi.Note(velocity=90, pitch=69, start=0.0, end=1.0))
        pm.instruments.append(inst)
        pm.write(str(path))


@pytest.fixture()
def worker_env(monkeypatch, tmp_path):
    """导入 worker 模块: stub basic_pitch, 真实 InMemory 队列, 隔离数据目录。"""
    # stub basic_pitch(.inference): Model/predict 控制在测试内
    bp = types.ModuleType("basic_pitch")
    bp.ICASSP_2022_MODEL_PATH = "stub.onnx"

    inference = types.ModuleType("basic_pitch.inference")

    class _Model:  # 唯一实例化标记
        loads = 0
        model_type = types.SimpleNamespace(name="ONNX")

        def __init__(self, _path):
            type(self).loads += 1

    def _predict(_path, model_or_model_path=None, **_kw):
        # 校验复用: 调用必须传入实例而非路径
        assert isinstance(model_or_model_path, _Model), "predict must reuse the Model instance"
        return None, _FakeMidiData(), []

    inference.Model = _Model
    inference.predict = _predict
    monkeypatch.setitem(sys.modules, "basic_pitch", bp)
    monkeypatch.setitem(sys.modules, "basic_pitch.inference", inference)

    monkeypatch.setenv("VIOLINSENSE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("VSAI_TX_HEARTBEAT_SEC", "1")   # 快心跳, 覆盖整个生命周期
    monkeypatch.setenv("VSAI_TX_LEASE_SEC", "300")
    monkeypatch.delenv("DATABASE_URL", raising=False)  # → 内存队列(不触 PG)

    import backend.workers.transcribe_worker as w

    yield w
    type(_Model).loads = 0


def _make_audio(tmp_path: Path) -> Path:
    import soundfile as sf

    t = np.linspace(0, 1.0, 22050, dtype=np.float32)
    p = tmp_path / "a4.wav"
    sf.write(p, 0.2 * np.sin(2 * np.pi * 440.0 * t), 22050)
    return p


def test_success_path_completes_with_immutable_artifacts(worker_env, tmp_path):
    """回归核心: 正常成功路径必须提交成功(上一版在此必然误判失租)。"""
    w = worker_env
    job = w.queue.enqueue("transcription", {"audio_path": str(_make_audio(tmp_path))})
    claimed = w.queue.claim_next("unit-worker", job_types=["transcription"],
                                 lease_seconds=300, )
    assert claimed is not None and claimed.lease_token

    w.run_job(claimed, claimed.lease_token)

    final = w.queue.get(job.id)
    assert final is not None and final.status == "succeeded", (
        f"success path must commit; got {final.status if final else 'missing'}"
    )
    # 不可变 attempt 产物在 DB 登记路径上真实存在且可解析
    from pathlib import Path as _P

    midi_path = _P(final.result["midi_path"])
    assert midi_path.is_file()
    import pretty_midi

    pm = pretty_midi.PrettyMIDI(str(midi_path))
    pitches = {n.pitch for inst in pm.instruments for n in inst.notes}
    assert 69 in pitches
    # attempts/{job_id}/{token}/ 结构 + metadata
    attempt_dir = tmp_path / "midi" / "attempts" / job.id / claimed.lease_token
    assert (attempt_dir / "out.mid").is_file()
    assert (attempt_dir / "metadata.json").is_file()
    assert final.result["sha256_midi"]


def test_heartbeat_rejection_abandons(worker_env, tmp_path):
    """心跳被拒(失租)→ 不写产物、不提交、状态保持 running(等待接管方)。"""
    w = worker_env
    job = w.queue.enqueue("transcription", {"audio_path": str(_make_audio(tmp_path))})
    claimed = w.queue.claim_next("unit-worker", job_types=["transcription"])

    # 包一层: heartbeat 恒 False(模拟被其他 Worker 接管)
    class TakenOver(w.queue.__class__):
        pass

    orig = w.queue.heartbeat
    w.queue.heartbeat = lambda *a, **k: False  # type: ignore[method-assign]
    try:
        w.run_job(claimed, claimed.lease_token)
    finally:
        w.queue.heartbeat = orig  # type: ignore[method-assign]

    final = w.queue.get(job.id)
    assert final is not None and final.status == "running"  # 未被过期 Worker 提交
    assert not (tmp_path / "midi" / "attempts" / job.id / claimed.lease_token).exists()


def test_model_loaded_exactly_once(worker_env, tmp_path):
    """同一进程内连续两个任务, Model 只实例化一次(评审 §三.1)。"""
    w = worker_env
    from basic_pitch.inference import Model

    before = Model.loads
    for _ in range(2):
        job = w.queue.enqueue("transcription", {"audio_path": str(_make_audio(tmp_path))})
        claimed = w.queue.claim_next("unit-worker", job_types=["transcription"])
        assert claimed is not None
        w.run_job(claimed, claimed.lease_token)
    assert Model.loads == before + 1  # 两个任务, 恰好一次模型实例化
