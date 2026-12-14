"""Worker 控制流单元测试(轻量, 无 GPU/无 Slurm): 先抓逻辑错误再上集群。

回归范围(V0.5 评审 §三.P0-1/2/3):
  1. 成功路径绝不误判失租 — finally:abort.set() 版本让正常完成也被放弃。
  2. 心跳被拒(失租)→ 不写产物、不提交、状态保持 running。
  3. 产物落在 attempts/{job_id}/{token}/ 且 DB 引用该不可变路径(无移动)。
  4. 同进程多任务 Model 恰好实例化一次。

测试隔离(worker 模块在 import 时冻结的全局, 每测试重绑):
  DATA_DIR / MIDI_DIR / ATTEMPTS_DIR / queue(全新 InMemoryJobQueue)
拒绝路径确定性: predict 注入 0.2s 延迟 + HEARTBEAT_SEC=0(立即首跳),
  心跳必然先于提交 — 不靠竞态。
"""
from __future__ import annotations

import sys
import threading
import time
import types
from pathlib import Path
from unittest import mock

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))


class _FakeMidiData:
    """最小可写 MIDI 替身: pretty_midi 生成真实字节, 保证产物可回读解析。"""

    def write(self, path) -> None:
        import pretty_midi

        pm = pretty_midi.PrettyMIDI()
        inst = pretty_midi.Instrument(program=0)
        inst.notes.append(pretty_midi.Note(velocity=90, pitch=69, start=0.0, end=1.0))
        pm.instruments.append(inst)
        pm.write(str(path))


# 模块级 stub 类: worker 首次导入即绑定此定义, 计数器跨测试连续 —
# 每测试新建类会让断言读到另一个类的计数(上一版失败根因)。
class _StubModel:
    loads = 0
    model_type = types.SimpleNamespace(name="ONNX")

    def __init__(self, _path):
        type(self).loads += 1


@pytest.fixture()
def worker_env(monkeypatch, tmp_path):
    """导入 worker 模块: stub basic_pitch, 全新内存队列, 每测试重绑数据目录。"""
    bp = types.ModuleType("basic_pitch")
    bp.ICASSP_2022_MODEL_PATH = "stub.onnx"

    inference = types.ModuleType("basic_pitch.inference")
    inference.Model = _StubModel
    inference.predict = lambda _path, model_or_model_path=None, **_kw: (
        None, _FakeMidiData(), []
    )
    monkeypatch.setitem(sys.modules, "basic_pitch", bp)
    monkeypatch.setitem(sys.modules, "basic_pitch.inference", inference)

    monkeypatch.setenv("VIOLINSENSE_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("DATABASE_URL", raising=False)

    import backend.workers.transcribe_worker as w
    from backend.app.database.job_queue import InMemoryJobQueue

    fresh = InMemoryJobQueue()
    monkeypatch.setattr(w, "queue", fresh)
    monkeypatch.setattr(w, "DATA_DIR", tmp_path)
    monkeypatch.setattr(w, "MIDI_DIR", tmp_path / "midi")
    monkeypatch.setattr(w, "ATTEMPTS_DIR", tmp_path / "midi" / "attempts")

    yield w, fresh

    _StubModel.loads = 0  # teardown 复位(在类上, 不是元类上)


def _make_audio(tmp_path: Path) -> Path:
    import soundfile as sf

    t = np.linspace(0, 1.0, 22050, dtype=np.float32)
    p = tmp_path / "a4.wav"
    sf.write(p, 0.2 * np.sin(2 * np.pi * 440.0 * t), 22050)
    return p


def test_success_path_completes_with_immutable_artifacts(worker_env, tmp_path):
    """回归核心: 正常成功路径必须提交成功(上一版在此必然误判失租)。"""
    w, queue = worker_env
    job = queue.enqueue("transcription", {"audio_path": str(_make_audio(tmp_path))})
    claimed = queue.claim_next("unit-worker", job_types=["transcription"])
    assert claimed is not None and claimed.lease_token
    token = claimed.lease_token  # complete 会原地清空 token — 先快照

    w.run_job(claimed, token)

    final = queue.get(job.id)
    assert final is not None and final.status == "succeeded", (
        f"success path must commit; got {final.status if final else 'missing'}"
    )
    midi_path = Path(final.result["midi_path"])
    assert midi_path.is_file()
    import pretty_midi

    pm = pretty_midi.PrettyMIDI(str(midi_path))
    pitches = {n.pitch for inst in pm.instruments for n in inst.notes}
    assert 69 in pitches
    attempt_dir = tmp_path / "midi" / "attempts" / job.id / token
    assert (attempt_dir / "out.mid").is_file()
    assert (attempt_dir / "metadata.json").is_file()
    assert final.result["sha256_midi"]


def test_heartbeat_rejection_abandons(worker_env, tmp_path):
    """心跳被拒(失租)→ 不写产物、不提交、状态保持 running(等待接管方)。

    确定性: HEARTBEAT_SEC=0(立即首跳)+ predict 注入 0.2s 延迟, 三个 patch
    全程覆盖 run_job(作用域此前被截断, patch 在 run_job 前就回滚了 — 三轮
    失败的根因)。
    """
    w, queue = worker_env
    beats = {"n": 0}
    first_beat = threading.Event()  # 确定性同步: predict 等首次拒绝后再返回

    class RejectingQueue:
        """heartbeat 恒 False(模拟租约已被其他 Worker 接管), 其余透传。"""

        def __init__(self, inner):
            self.inner = inner

        def __getattr__(self, name):
            return getattr(self.inner, name)

        def heartbeat(self, *a, **k):
            beats["n"] += 1
            first_beat.set()
            return False

    def blocked_predict(_path, model_or_model_path=None, **_kw):
        # 等首次拒绝落地; 再留 200ms 落定间隔, 保证 heartbeat_loop 的
        # lease_lost.set() 已完成 — 事件同步 + 充分裕度, 不依赖调度竞态
        first_beat.wait(timeout=5)
        time.sleep(0.2)
        return None, _FakeMidiData(), []

    rejecting = RejectingQueue(queue)

    with pytest.MonkeyPatch.context() as m:
        # patch 必须覆盖 run_job 全程 — 作用域截断是此前三轮失败的根因
        m.setattr(w, "HEARTBEAT_SEC", 0)
        m.setattr(w, "queue", rejecting)
        m.setattr(w, "predict", blocked_predict)
        job = queue.enqueue("transcription", {"audio_path": str(_make_audio(tmp_path))})
        claimed = queue.claim_next("unit-worker", job_types=["transcription"])
        assert claimed is not None and claimed.lease_token
        token = claimed.lease_token
        w.run_job(claimed, token)

    final = queue.get(job.id)
    assert beats["n"] >= 1, "heartbeat must have run before commit attempt"
    assert final is not None and final.status == "running", (
        f"rejected-heartbeat job must stay running for takeover; got {final.status}"
    )
    assert not (tmp_path / "midi" / "attempts" / job.id / token).exists()


def test_model_loaded_exactly_once(worker_env, tmp_path):
    """同一进程内连续两个任务, Model 只实例化一次(评审 §三.1)。"""
    w, queue = worker_env
    before = type(w.model).loads  # worker 实际绑定的 stub 类
    for _ in range(2):
        queue.enqueue("transcription", {"audio_path": str(_make_audio(tmp_path))})
        claimed = queue.claim_next("unit-worker", job_types=["transcription"])
        assert claimed is not None
        w.run_job(claimed, claimed.lease_token)
    # 复用的正确断言: 两次任务期间零重新实例化(import 时那一次不算任务开销)
    assert type(w.model).loads == before, "predict must reuse the imported model; no re-load"
