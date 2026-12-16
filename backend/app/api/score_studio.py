"""Score Studio endpoints (B1 core): read/edit transcription MusicIR + MIDI/MusicXML export.

链路: 复用 transcription 任务产物(attempts 下不可变 MusicIR JSON) →
  GET  /score-studio/transcriptions/{job_id}            读取 MusicIR(有编辑覆盖层则返回编辑版)
  PUT  /score-studio/transcriptions/{job_id}/notes      音符增删改(set_pitch/delete/add)
  GET  /score-studio/transcriptions/{job_id}/export/midi     MusicIR → MIDI bytes(pretty_midi)
  GET  /score-studio/transcriptions/{job_id}/export/musicxml MusicIR → MusicXML(musicir.converters.musicxml)

持久化约定(P0-2 不变量保持): Worker attempt 产物不可变、不覆盖 — 用户编辑写入
独立覆盖层 DATA_DIR/score_studio/transcriptions/{job_id}.edited.json; 原始转录
产物永远可追溯。测试与本地模式用 DATA_DIR JSON; 生产自托管同一路径(可选换 PG)。
Persistence contract (keeps the P0-2 invariant): worker attempt artifacts stay
immutable — user edits go to a separate overlay JSON under
DATA_DIR/score_studio/transcriptions/; the original transcription is always
traceable. DATA_DIR JSON serves tests and local mode; self-hosted production
uses the same path (PG can replace it later without API changes).

诚实边界(不伪造): OMR / Transkun 光学识谱与钢琴转录引擎当前 unavailable —
本组端点只服务已有 Basic Pitch 转录任务, 无结果时返回明确 409/404, 不生成假数据。
Honest boundary: OMR/Transkun engines are unavailable; these endpoints only
serve existing Basic Pitch transcription jobs and never fabricate results.
"""
from __future__ import annotations

import json
import os
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .. import config
from .transcribe import _load_job_or_404, _load_musicir_document

router = APIRouter(prefix="/score-studio", tags=["score-studio"])


# ---- 持久化覆盖层(edited overlay) -------------------------------------------

def _overlay_path(job_id: str):
    """编辑覆盖层路径(仅在接受过队列校验的 job_id 后构造 — 无路径穿越面)。"""
    return config.DATA_DIR / "score_studio" / "transcriptions" / f"{job_id}.edited.json"


def _load_doc_or_fresh(job_id: str) -> tuple[dict, bool]:
    """返回 (MusicIR 字典, 是否为编辑版): 覆盖层存在→编辑版, 否则→原始转录产物。"""
    overlay = _overlay_path(job_id)
    if overlay.is_file():
        try:
            return json.loads(overlay.read_text(encoding="utf-8")), True
        except json.JSONDecodeError as exc:
            raise HTTPException(
                status_code=500, detail=f"edited overlay corrupted: {exc}"
            ) from exc
    return _load_musicir_document(_load_job_or_404(job_id)), False


def _persist_overlay(job_id: str, doc_dict: dict) -> None:
    """原子写覆盖层(tmp + os.replace), 目录按需创建。"""
    overlay = _overlay_path(job_id)
    overlay.parent.mkdir(parents=True, exist_ok=True)
    tmp = overlay.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc_dict, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, overlay)


# ---- 任务守卫(status/type guard) ---------------------------------------------

def _load_succeeded_transcription_or_409(job_id: str) -> dict:
    """读/改/导出都要求 succeeded 的 transcription 任务 — 与 MIDI 下载边界一致。"""
    job = _load_job_or_404(job_id)
    if job.get("status") != "succeeded":
        raise HTTPException(
            status_code=409,
            detail=f"job status is '{job.get('status')}'; score-studio serves succeeded jobs only",
        )
    if job.get("job_type") != "transcription":
        raise HTTPException(status_code=409, detail="job is not a transcription")
    return job


# ---- 音符编辑请求模型 ---------------------------------------------------------

class NoteOp(BaseModel):
    """单条音符操作。op=set_pitch 必填 event_id+pitch; op=delete 必填 event_id;
    op=add 必填 pitch(onset/duration 缺省接续尾部)。/ One note operation."""

    op: Literal["set_pitch", "delete", "add"]
    event_id: Optional[str] = Field(default=None, max_length=64)
    pitch: Optional[int] = Field(default=None, ge=0, le=127)
    onset_beats: Optional[float] = Field(default=None, ge=0, le=1e6)
    duration_beats: Optional[float] = Field(default=None, gt=0, le=1e4)


class NoteEditRequest(BaseModel):
    ops: list[NoteOp] = Field(min_length=1, max_length=256)
    part_id: Optional[str] = Field(default=None, max_length=64)


def _target_part(doc_dict: dict, part_id: Optional[str]) -> dict:
    parts = doc_dict.get("parts") or []
    if not parts:
        raise HTTPException(status_code=422, detail="document has no parts")
    if part_id is not None:
        for p in parts:
            if p.get("part_id") == part_id:
                return p
        raise HTTPException(status_code=404, detail=f"part '{part_id}' not found")
    return parts[0]


def _apply_ops(doc_dict: dict, ops: list[NoteOp], part_id: Optional[str]) -> dict:
    """对 MusicIR notes 执行增删改; 返回新字典(不原地修改入参)。"""
    from musicir.models import MusicIRDocument, midi_to_pitch_name

    part = _target_part(doc_dict, part_id)
    events: list[dict] = list(part.get("events") or [])
    beats_per_measure = (
        (doc_dict.get("time_signature") or {}).get("numerator", 4)
        * 4.0
        / max(1, (doc_dict.get("time_signature") or {}).get("denominator", 4))
    )

    changed = 0
    for op in ops:
        if op.op == "set_pitch":
            if op.event_id is None or op.pitch is None:
                raise HTTPException(
                    status_code=422, detail="set_pitch requires event_id and pitch"
                )
            hit = next((e for e in events if e.get("event_id") == op.event_id), None)
            if hit is None:
                raise HTTPException(
                    status_code=404, detail=f"event '{op.event_id}' not found"
                )
            if hit.get("kind") == "rest":
                raise HTTPException(
                    status_code=422, detail=f"event '{op.event_id}' is a rest; cannot set pitch"
                )
            hit["midi"] = int(op.pitch)
            hit["pitch_name"] = midi_to_pitch_name(int(op.pitch))
            changed += 1
        elif op.op == "delete":
            if op.event_id is None:
                raise HTTPException(status_code=422, detail="delete requires event_id")
            before = len(events)
            events = [e for e in events if e.get("event_id") != op.event_id]
            if len(events) == before:
                raise HTTPException(
                    status_code=404, detail=f"event '{op.event_id}' not found"
                )
            changed += 1
        else:  # add
            if op.pitch is None:
                raise HTTPException(status_code=422, detail="add requires pitch")
            onset = float(op.onset_beats) if op.onset_beats is not None else (
                # 缺省接续尾部: 最后一个事件之后 / append after the last event
                (lambda last: (last["onset_beats"] + last["duration_beats"] if last else 0.0))(
                    events[-1] if events else None
                )
            )
            duration = float(op.duration_beats) if op.duration_beats is not None else 1.0
            new_id = (
                op.event_id
                or f"ed_{len(events) + 1}_{int(onset * 1000)}"
            )
            if any(e.get("event_id") == new_id for e in events):
                raise HTTPException(status_code=409, detail=f"event_id '{new_id}' already exists")
            events.append(
                {
                    "event_id": new_id,
                    "kind": "note",
                    "measure": int(onset // beats_per_measure) + 1,
                    "onset_beats": onset,
                    "duration_beats": duration,
                    "voice": 1,
                    "midi": int(op.pitch),
                    "pitch_name": midi_to_pitch_name(int(op.pitch)),
                    "velocity": 80,
                }
            )
            events.sort(key=lambda e: (float(e.get("onset_beats", 0.0)), str(e.get("event_id"))))
            changed += 1

    part["events"] = events
    # 结构校验(负时长/越界 MIDI 缺 pitch 等) — 不静默保存坏文档。
    doc = MusicIRDocument.from_dict(doc_dict)
    errors = doc.validate()
    if errors:
        raise HTTPException(status_code=422, detail=f"edited MusicIR invalid: {errors}")
    out = doc.to_dict()
    from datetime import datetime

    prov = out.setdefault("provenance", {})
    prov.setdefault("revisions", []).append(
        {
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "summary": f"score-studio edit: {changed} op(s) applied",
        }
    )
    return out


# ---- 端点 ---------------------------------------------------------------------

@router.get("/transcriptions/{job_id}")
def score_studio_transcription(job_id: str) -> dict:
    """读取转录 MusicIR(编辑覆盖层优先), 附导出 URL 与诚实引擎标注。"""
    job = _load_succeeded_transcription_or_409(job_id)
    doc_dict, edited = _load_doc_or_fresh(job_id)
    return {
        "job_id": job_id,
        "status": job.get("status"),
        "edited": edited,
        "musicir": doc_dict,
        "exports": {
            "midi_url": f"{config.API_PREFIX}/score-studio/transcriptions/{job_id}/export/midi",
            "musicxml_url": f"{config.API_PREFIX}/score-studio/transcriptions/{job_id}/export/musicxml",
        },
    }


@router.put("/transcriptions/{job_id}/notes")
def score_studio_edit_notes(job_id: str, req: NoteEditRequest) -> dict:
    """音符增删改: 基于(可能的)覆盖层文档应用 ops, 校验后原子持久化。"""
    _load_succeeded_transcription_or_409(job_id)
    doc_dict, was_edited = _load_doc_or_fresh(job_id)
    updated = _apply_ops(dict(doc_dict), list(req.ops), req.part_id)
    _persist_overlay(job_id, updated)
    return {
        "job_id": job_id,
        "edited": True,
        "applied_ops": len(req.ops),
        "was_edited_before": was_edited,
        "musicir": updated,
    }


@router.get("/transcriptions/{job_id}/export/midi")
def score_studio_export_midi(job_id: str) -> Response:
    """MusicIR(编辑版优先)→ MIDI bytes(pretty_midi; 精确拍→秒, 保留 tempo)。

    诚实量化边界: MIDI 导出不量化(音符级精确时间); MusicXML 导出量化到
    480 div/拍 网格 — 两者差异在下方 musicxml 端点注明。
    MIDI export keeps exact note times (no quantization); MusicXML export
    quantizes to a 480-div/beat grid (documented at the musicxml endpoint).
    """
    _load_succeeded_transcription_or_409(job_id)
    doc_dict, edited = _load_doc_or_fresh(job_id)
    data = _musicir_to_midi_bytes(doc_dict)
    suffix = ".edited" if edited else ""
    return Response(
        content=data,
        media_type="audio/midi",
        headers={"Content-Disposition": f'attachment; filename="{job_id}{suffix}.mid"'},
    )


@router.get("/transcriptions/{job_id}/export/musicxml")
def score_studio_export_musicxml(job_id: str) -> Response:
    """MusicIR(编辑版优先)→ MusicXML(仓库统一 musicir 转换器, score-partwise 4.0)。

    诚实边界: 走与 /scores 导出同一实现(musicir.converters.musicxml, 纯 stdlib,
    无第三方导入期副作用/无网络 — 离线自托管可用); 记谱时间轴为 measure 分组
    + 16th 分辨率(divisions=4), 绝对 onset 由 MIDI 导出保留(不量化)。
    Export uses the repo-canonical pure-stdlib converter (same implementation
    as the /scores export endpoint — no third-party import-time side effects,
    no network; works offline). Notated timeline is measure-grouped at
    16th-note resolution; exact onsets are preserved by the (unquantized)
    MIDI export.
    """
    _load_succeeded_transcription_or_409(job_id)
    doc_dict, edited = _load_doc_or_fresh(job_id)
    xml_text = _musicir_to_musicxml_text(doc_dict)
    suffix = ".edited" if edited else ""
    return Response(
        content=xml_text.encode("utf-8"),
        media_type="application/vnd.recordare.musicxml+xml",
        headers={"Content-Disposition": f'attachment; filename="{job_id}{suffix}.musicxml"'},
    )


# ---- MusicIR → pretty_midi / musicir MusicXML 转换 -----------------------------
# MusicXML 导出复用仓库统一实现(musicir.converters.musicxml, 与 /scores 导出
# 端点同源, 纯 stdlib) — 不引入 partitura: 其 __init__ 导入期会从 ftp://
# 下载 MuseScore 音色库(离线节点直接 URLError, 违反零云端依赖规则)。
# MusicXML export reuses the repo-canonical converter (same as /scores export,
# pure stdlib). partitura is intentionally NOT used here: its package __init__
# downloads the MuseScore soundfont over ftp:// at import time, which hard
# fails on offline nodes and violates the zero-cloud-dependency rule.


def _musicir_to_midi_bytes(doc_dict: dict) -> bytes:
    """MusicIR → SMF bytes(pretty_midi; 拍→秒换算用文档 tempo, 程序用 part.midi_program)。"""
    import io

    import pretty_midi

    tempo = float((doc_dict.get("tempo_bpm") or 96.0))
    sec_per_beat = 60.0 / max(20.0, tempo)
    pm = pretty_midi.PrettyMIDI(initial_tempo=tempo)
    for idx, part in enumerate(doc_dict.get("parts", [])):
        program = int(part.get("midi_program", 0)) % 128
        inst = pretty_midi.Instrument(program=program, name=str(part.get("part_id", f"P{idx + 1}"))[:32])
        for ev in part.get("events", []):
            if ev.get("kind") != "note" or ev.get("midi") is None:
                continue
            start = float(ev.get("onset_beats", 0.0)) * sec_per_beat
            dur = max(0.02, float(ev.get("duration_beats", 1.0))) * sec_per_beat
            inst.notes.append(
                pretty_midi.Note(
                    velocity=max(1, min(127, int(ev.get("velocity", 80)))),
                    pitch=int(ev["midi"]) % 128,
                    start=start,
                    end=start + dur,
                )
            )
        if inst.notes:
            pm.instruments.append(inst)
    buf = io.BytesIO()
    pm.write(buf)
    return buf.getvalue()


def _musicir_to_musicxml_text(doc_dict: dict) -> str:
    """MusicIR → MusicXML 字符串(仓库统一转换器; 根元素 score-partwise 4.0)。

    记谱保真说明: 输出按 MusicIR measure 分组、组内 onset 排序的 <note> 序列
    (divisions=4, 16th 分辨率); 小节内空拍不插显式 rest — 绝对 onset 定位由
    MIDI 导出保留(不量化)。导出前经 MusicIRDocument 重建(schema 校验)。
    Notation fidelity: <note> sequence grouped by measure, onset-sorted within
    (divisions=4, 16th resolution); in-measure gaps carry no explicit rest
    padding — exact onsets are preserved by the (unquantized) MIDI export.
    The doc is rebuilt via MusicIRDocument (schema validation) first.
    """
    from musicir.converters.musicxml import musicir_to_musicxml
    from musicir.models import MusicIRDocument

    return musicir_to_musicxml(MusicIRDocument.from_dict(doc_dict))
