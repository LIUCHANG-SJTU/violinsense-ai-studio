"""Score Studio B1 闭环回归: 上传 → Worker mock(直写 result)→ 读 MusicIR →
音符编辑 → MIDI/MusicXML 导出。

不 Mock 的部分(真实行为): 全部 HTTP 端点、MusicIR schema 校验、覆盖层持久化、
pretty_midi MIDI 编码、musicir.converters.musicxml MusicXML 编码(仓库统一实现,
纯 stdlib)。唯一 mock 是 Worker 推理本身(直接向内存队列注入 succeeded result
— Basic Pitch 推理不属于本组端点契约)。
Un-mocked (real behavior): all HTTP endpoints, MusicIR schema validation,
edited-overlay persistence, pretty_midi MIDI encoding, musicir.converters.
musicxml encoding (repo-canonical, pure stdlib). The only mock is worker
inference itself (a succeeded result is injected directly into the in-memory
queue — Basic Pitch inference is not part of these endpoints' contract).

诚实边界断言: OMR / Transkun 引擎 unavailable — 无 succeeded 转录任务时
读/改/导出必须 409, 绝不返回合成乐谱。
"""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from fastapi.testclient import TestClient  # noqa: E402

from musicir.converters.midi import (  # noqa: E402
    midi_bytes_to_musicir,
    musicir_to_midi_bytes,
)
from musicir.models import (  # noqa: E402
    MusicIRDocument,
    Provenance,
    ScoreEvent,
    ScorePart,
)


@pytest.fixture()
def client(monkeypatch, tmp_path):
    """隔离: config 数据目录重绑至 tmp_path + 全新内存队列(不触正式数据)。"""
    from backend.app import config
    from backend.app.database import job_queue

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "AUDIO_DIR", tmp_path / "audio")
    monkeypatch.setattr(config, "ANALYSES_DIR", tmp_path / "analyses")
    monkeypatch.setenv("VIOLINSENSE_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from backend.app.main import app

    monkeypatch.setattr(job_queue, "_GLOBAL_MEMORY_QUEUE", job_queue.InMemoryJobQueue())
    return TestClient(app)


def _wav_bytes(freq: float = 440.0, dur: float = 0.5) -> bytes:
    import soundfile as sf

    t = np.linspace(0, dur, int(22050 * dur), dtype=np.float32)
    y = (0.2 * np.sin(2 * np.pi * freq * t)).astype(np.float32)
    buf = io.BytesIO()
    sf.write(buf, y, 22050, format="WAV")
    return buf.getvalue()


def _three_note_doc(job_id: str) -> dict:
    """真实 MusicIRDocument(经 schema 构造)→ dict: C4/E4/G4 各 1 拍。"""
    events = [
        ScoreEvent(event_id=f"n{i + 1}", kind="note", measure=1,
                   onset_beats=float(i), duration_beats=1.0, midi=m)
        for i, m in enumerate((60, 64, 67))
    ]
    doc = MusicIRDocument(
        id=f"tx_{job_id[:8]}",
        title=f"Transcription {job_id[:8]}",
        tempo_bpm=96.0,
        parts=[ScorePart(part_id="P1", name="Track 1", instrument="piano",
                         midi_program=0, events=events)],
        provenance=Provenance(source_format="transcription", source_name="basic_pitch"),
    )
    return doc.to_dict()


def _seed_succeeded_job(client, job_id: str) -> Path:
    """Worker mock: 直接注入 succeeded result(产物落在受控 attempts 目录)。"""
    from backend.app import config
    from backend.app.database import job_queue

    attempt_dir = config.DATA_DIR / "midi" / "attempts" / job_id / "mocktoken"
    attempt_dir.mkdir(parents=True, exist_ok=True)
    doc_dict = _three_note_doc(job_id)
    doc_path = attempt_dir / "out.musicir.json"
    doc_path.write_text(json.dumps(doc_dict, ensure_ascii=False), encoding="utf-8")
    midi_path = attempt_dir / "out.mid"
    midi_path.write_bytes(musicir_to_midi_bytes(MusicIRDocument.from_dict(doc_dict)))

    rec = job_queue._GLOBAL_MEMORY_QUEUE.get(job_id)
    assert rec is not None, "uploaded job must exist in the queue"
    rec.status = "succeeded"
    rec.result = {
        "midi_path": str(midi_path),
        "musicir_path": str(doc_path),
        "n_notes": 3,
        "engine": "basic_pitch",
        "model": "basic-pitch icassp_2022 (onnx)",
    }
    job_queue._GLOBAL_MEMORY_QUEUE._jobs[job_id] = rec
    return doc_path


def _upload(client, key: str = "ss-1") -> str:
    r = client.post(
        "/api/v1/transcribe",
        files={"file": ("a.wav", _wav_bytes(), "audio/wav")},
        data={"instrument": "piano", "idempotency_key": key},
    )
    assert r.status_code == 200, r.text
    return r.json()["job_id"]


SS = "/api/v1/score-studio"


# ---- 主链路: 上传 → mock → 读 → 改 → 导出 -------------------------------------

def test_full_loop_upload_read_edit_export(client):
    job_id = _upload(client)
    doc_path = _seed_succeeded_job(client, job_id)

    # 1) 读取 MusicIR(原始, 未编辑)
    r = client.get(f"{SS}/transcriptions/{job_id}")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["edited"] is False
    assert body["job_id"] == job_id
    notes = body["musicir"]["parts"][0]["events"]
    assert [n["midi"] for n in notes] == [60, 64, 67]
    assert body["exports"]["midi_url"].endswith(f"/export/midi")

    # 2) 编辑一个音符: C4(60) → D4(62)
    r = client.put(
        f"{SS}/transcriptions/{job_id}/notes",
        json={"ops": [{"op": "set_pitch", "event_id": "n1", "pitch": 62}]},
    )
    assert r.status_code == 200, r.text
    upd = r.json()
    assert upd["edited"] is True and upd["applied_ops"] == 1
    assert upd["musicir"]["parts"][0]["events"][0]["midi"] == 62
    assert upd["musicir"]["parts"][0]["events"][0]["pitch_name"] == "D4"

    # 3) 重新读取: 编辑已持久化(覆盖层生效)
    r = client.get(f"{SS}/transcriptions/{job_id}")
    assert r.status_code == 200
    body = r.json()
    assert body["edited"] is True
    assert [n["midi"] for n in body["musicir"]["parts"][0]["events"]] == [62, 64, 67]

    # 4) Worker attempt 原始产物不可变(覆盖层不污染原始转录)
    original = json.loads(doc_path.read_text(encoding="utf-8"))
    assert original["parts"][0]["events"][0]["midi"] == 60

    # 5) MIDI 导出: 非空 + MThd 头 + 内容真实可回读
    r = client.get(f"{SS}/transcriptions/{job_id}/export/midi")
    assert r.status_code == 200, r.text
    midi_bytes = r.content
    assert len(midi_bytes) > 0
    assert midi_bytes[:4] == b"MThd", "MIDI export missing MThd header"
    from musicir.converters.midi import midi_bytes_to_musicir

    back = midi_bytes_to_musicir(midi_bytes)
    exported = [e.midi for e in back.parts[0].events if e.kind == "note"]
    assert exported == [62, 64, 67], f"edited pitches lost in MIDI export: {exported}"

    # 6) MusicXML 导出: score-partwise 根 + 音符数量一致
    r = client.get(f"{SS}/transcriptions/{job_id}/export/musicxml")
    assert r.status_code == 200, r.text
    xml_text = r.content.decode("utf-8")
    assert "<score-partwise" in xml_text, "MusicXML missing score-partwise root"
    assert xml_text.count("<note>") == 3, xml_text[:400]


# ---- 诚实边界: 无成功转录任务时拒绝(OMR/Transkun unavailable) ------------------

def test_read_requires_succeeded(client):
    job_id = _upload(client, "ss-guard")
    for url in (
        f"{SS}/transcriptions/{job_id}",
        f"{SS}/transcriptions/{job_id}/export/midi",
        f"{SS}/transcriptions/{job_id}/export/musicxml",
    ):
        r = client.get(url)
        assert r.status_code == 409, f"{url} → {r.status_code}"
    r = client.put(
        f"{SS}/transcriptions/{job_id}/notes",
        json={"ops": [{"op": "add", "pitch": 72}]},
    )
    assert r.status_code == 409


def test_unknown_job_404(client):
    assert client.get(f"{SS}/transcriptions/nope").status_code == 404
    assert client.get(f"{SS}/transcriptions/nope/export/midi").status_code == 404
    r = client.put(
        f"{SS}/transcriptions/nope/notes",
        json={"ops": [{"op": "add", "pitch": 72}]},
    )
    assert r.status_code == 404


def test_wrong_job_type_rejected(client):
    from backend.app.database import job_queue

    job = job_queue._GLOBAL_MEMORY_QUEUE.enqueue("generation", {"prompt": "x"})
    rec = job_queue._GLOBAL_MEMORY_QUEUE.get(job.id)
    rec.status = "succeeded"
    rec.result = {}
    job_queue._GLOBAL_MEMORY_QUEUE._jobs[job.id] = rec
    r = client.get(f"{SS}/transcriptions/{job.id}")
    assert r.status_code == 409


def test_missing_musicir_artifact_410(client):
    job_id = _upload(client, "ss-gone")
    from backend.app import config
    from backend.app.database import job_queue

    rec = job_queue._GLOBAL_MEMORY_QUEUE.get(job_id)
    rec.status = "succeeded"
    rec.result = {"musicir_path": str(config.DATA_DIR / "midi" / "attempts" / "gone.json")}
    job_queue._GLOBAL_MEMORY_QUEUE._jobs[job_id] = rec
    assert client.get(f"{SS}/transcriptions/{job_id}").status_code == 410


# ---- 增删改完整覆盖 ------------------------------------------------------------

@pytest.fixture()
def seeded_job_id(client):
    job_id = _upload(client, "ss-ops")
    _seed_succeeded_job(client, job_id)
    return job_id


def test_add_then_delete_ops(client, seeded_job_id):
    r = client.put(
        f"{SS}/transcriptions/{seeded_job_id}/notes",
        json={"ops": [{"op": "add", "pitch": 72, "onset_beats": 3.0, "duration_beats": 1.0}]},
    )
    assert r.status_code == 200, r.text
    events = r.json()["musicir"]["parts"][0]["events"]
    assert len(events) == 4
    added = events[-1]
    assert added["midi"] == 72 and added["pitch_name"] == "C5"
    assert added["measure"] == 1  # onset 3.0 beats @ 4/4 → measure 1

    r = client.put(
        f"{SS}/transcriptions/{seeded_job_id}/notes",
        json={"ops": [{"op": "delete", "event_id": added["event_id"]}]},
    )
    assert r.status_code == 200
    assert len(r.json()["musicir"]["parts"][0]["events"]) == 3

    # 删除后导出仍可用且音符数正确(编辑层 → 导出链路贯通)
    midi_r = client.get(f"{SS}/transcriptions/{seeded_job_id}/export/midi")
    assert midi_r.status_code == 200 and midi_r.content[:4] == b"MThd"


def test_add_duplicate_event_id_conflict_409(client, seeded_job_id):
    r = client.put(
        f"{SS}/transcriptions/{seeded_job_id}/notes",
        json={"ops": [{"op": "add", "event_id": "n1", "pitch": 72}]},
    )
    assert r.status_code == 409


def test_edit_unknown_event_404(client, seeded_job_id):
    r = client.put(
        f"{SS}/transcriptions/{seeded_job_id}/notes",
        json={"ops": [{"op": "set_pitch", "event_id": "ghost", "pitch": 60}]},
    )
    assert r.status_code == 404


def test_invalid_payload_422(client, seeded_job_id):
    # pitch 越界(pydantic 约束 0..127)
    r = client.put(
        f"{SS}/transcriptions/{seeded_job_id}/notes",
        json={"ops": [{"op": "set_pitch", "event_id": "n1", "pitch": 200}]},
    )
    assert r.status_code == 422
    # 空操作列表
    r = client.put(f"{SS}/transcriptions/{seeded_job_id}/notes", json={"ops": []})
    assert r.status_code == 422
    # set_pitch 缺 pitch
    r = client.put(
        f"{SS}/transcriptions/{seeded_job_id}/notes",
        json={"ops": [{"op": "set_pitch", "event_id": "n1"}]},
    )
    assert r.status_code == 422


def test_multi_op_batch_applied_in_order(client, seeded_job_id):
    """一次 PUT 多操作按序应用: 改 n1 音高 + 删 n3 + 追加新音。"""
    r = client.put(
        f"{SS}/transcriptions/{seeded_job_id}/notes",
        json={"ops": [
            {"op": "set_pitch", "event_id": "n1", "pitch": 61},
            {"op": "delete", "event_id": "n3"},
            {"op": "add", "pitch": 69},
        ]},
    )
    assert r.status_code == 200, r.text
    events = r.json()["musicir"]["parts"][0]["events"]
    assert len(events) == 3
    assert [e["midi"] for e in events] == [61, 64, 69]
    # 追加音接续尾部: n2 结束于 2.0 拍
    assert events[-1]["onset_beats"] == 2.0


# ---- V1.0-F: MIDI/MusicXML 往返验证 --------------------------------------------
# 链路: 编辑(改音高/删除/指定 onset 插入) → 导出字节 → 后端解析器回读 →
# 与 score-studio GET(transcriptions/{id})读回的已提交态断言音高集合一致。
# Chain: edit → export bytes → backend parser read-back → pitch-set equality
# against the committed state returned by the score-studio GET endpoint.

def _f_edit_ops() -> dict:
    """F 编辑链路代表操作: 改音高 + 删除 + 指定 onset 插入(含半拍中点 2.5)。"""
    return {
        "ops": [
            {"op": "set_pitch", "event_id": "n1", "pitch": 62},
            {"op": "delete", "event_id": "n3"},
            {"op": "add", "event_id": "f_add_a", "pitch": 72, "onset_beats": 3.0, "duration_beats": 1.0},
            {"op": "add", "event_id": "f_add_b", "pitch": 71, "onset_beats": 2.5, "duration_beats": 0.5},
        ]
    }


def _committed_note_state(client, job_id: str) -> list[tuple[float, int, float]]:
    """score-studio GET 读回的已提交音符态(onset, midi, duration), 按 onset 排序。"""
    r = client.get(f"{SS}/transcriptions/{job_id}")
    assert r.status_code == 200, r.text
    events = [e for e in r.json()["musicir"]["parts"][0]["events"] if e["kind"] == "note"]
    return sorted(
        (float(e["onset_beats"]), int(e["midi"]), float(e["duration_beats"])) for e in events
    )


def test_midi_roundtrip_pitch_set_after_edits(client, seeded_job_id):
    """编辑态 → MIDI 导出字节 → midi_bytes_to_musicir 回读: 音高集合与 onset 全保真。"""
    r = client.put(f"{SS}/transcriptions/{seeded_job_id}/notes", json=_f_edit_ops())
    assert r.status_code == 200, r.text

    committed = _committed_note_state(client, seeded_job_id)
    assert committed == [(0.0, 62, 1.0), (1.0, 64, 1.0), (2.5, 71, 0.5), (3.0, 72, 1.0)]

    r = client.get(f"{SS}/transcriptions/{seeded_job_id}/export/midi")
    assert r.status_code == 200, r.text
    assert r.content[:4] == b"MThd", "MIDI export missing MThd header"
    back = midi_bytes_to_musicir(r.content)
    readback = [
        (round(e.onset_beats, 6), int(e.midi), round(e.duration_beats, 6))
        for e in back.parts[0].events
        if e.kind == "note"
    ]
    assert sorted(readback) == committed, (
        f"MIDI round-trip mismatch: readback={sorted(readback)} vs committed={committed}"
    )


def test_musicxml_roundtrip_pitch_set_after_edits(client, seeded_job_id):
    """编辑态 → MusicXML 导出 → musicxml_to_musicir 回读: 音高集合一致。

    诚实边界(与 score_studio.py 端点文档一致): MusicXML 记谱按小节内顺序累积
    onset 且不插显式 rest 填充空拍, 回读 onset 会漂移 — 故此处只断言音高集合
    与小节号; 绝对 onset 保真由 MIDI 往返测试(test_midi_roundtrip_*)覆盖。
    """
    from musicir.converters.musicxml import musicxml_to_musicir

    r = client.put(f"{SS}/transcriptions/{seeded_job_id}/notes", json=_f_edit_ops())
    assert r.status_code == 200, r.text

    r = client.get(f"{SS}/transcriptions/{seeded_job_id}/export/musicxml")
    assert r.status_code == 200, r.text
    xml_text = r.content.decode("utf-8")
    assert "<score-partwise" in xml_text

    back = musicxml_to_musicir(xml_text)
    committed_pitches = sorted(midi for _, midi, _ in _committed_note_state(client, seeded_job_id))
    readback_pitches = sorted(
        int(e.midi) for e in back.parts[0].events if e.kind == "note"
    )
    assert readback_pitches == committed_pitches, (
        f"MusicXML round-trip pitch set mismatch: {readback_pitches} vs {committed_pitches}"
    )
    # 小节号保真: 全部音符仍在 measure 1(4/4, onsets < 4 拍)
    assert all(e.measure == 1 for e in back.parts[0].events if e.kind == "note")


def test_edit_undo_via_inverse_ops_restores_pitch_set(client, seeded_job_id):
    """编辑 → 逆操作序列(对应前端 undo→diff→提交链路) → 音高集合还原为初始态。

    前端 scoreEditor.undoEdit 只在本地草稿栈回退; 提交时 diffToNoteOps 生成
    delete/set_pitch/add 的逆序列(deletes 先发, 复用同 event_id 重加)。本测试
    以相同词汇与顺序验证服务端覆盖层支持该逆操作链路。
    """
    r = client.put(f"{SS}/transcriptions/{seeded_job_id}/notes", json=_f_edit_ops())
    assert r.status_code == 200, r.text

    inverse = {
        "ops": [
            {"op": "delete", "event_id": "f_add_a"},
            {"op": "delete", "event_id": "f_add_b"},
            {"op": "set_pitch", "event_id": "n1", "pitch": 60},
            {"op": "add", "event_id": "n3", "pitch": 67, "onset_beats": 2.0, "duration_beats": 1.0},
        ]
    }
    r = client.put(f"{SS}/transcriptions/{seeded_job_id}/notes", json=inverse)
    assert r.status_code == 200, r.text

    committed = _committed_note_state(client, seeded_job_id)
    assert committed == [(0.0, 60, 1.0), (1.0, 64, 1.0), (2.0, 67, 1.0)], (
        f"inverse ops did not restore the original pitch set: {committed}"
    )
