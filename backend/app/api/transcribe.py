"""Transcription endpoints (P1-A): audio upload → persistent queue → CPU worker.

链路: POST /transcribe(multipart) → 存音频 → 队列 → Basic Pitch Worker(常驻,
模型复用)→ MIDI + MusicIR 落盘 → GET /transcription/{id} 查询 → /midi 下载。
无 Worker 在跑时任务安全排队(诚实提示), 绝不伪造转录结果。
"""
from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from ..database.job_queue import get_job_queue
from ..services import storage

router = APIRouter(tags=["transcription"])

_ALLOWED_EXTS = {"wav", "flac", "ogg"}
_BASIC_PITCH_MODEL = "basic-pitch icassp_2022 (onnx)"


@router.post("/transcribe")
def transcribe(
    file: UploadFile = File(...),
    instrument: str = Form(default="auto"),
) -> dict:
    """上传音频入队转录。返回 job_id 与诚实的 worker 状态提示。"""
    ext = (file.filename or "").rsplit(".", 1)[-1].lower() or "wav"
    if ext not in _ALLOWED_EXTS:
        raise HTTPException(
            status_code=415,
            detail=f"extension .{ext} not allowed; allowed: {sorted(_ALLOWED_EXTS)}",
        )
    data = file.file.read()
    if not data:
        raise HTTPException(status_code=422, detail="empty upload")

    saved = storage.save_upload(data, ext)  # 音频原件保留(复现/重跑)
    queue = get_job_queue()
    try:
        job = queue.enqueue(
            "transcription",
            {
                "audio_path": str(saved),
                "instrument": instrument,
                "engine": "basic_pitch",
                "model": _BASIC_PITCH_MODEL,
            },
        )
    except ValueError as exc:  # 幂等冲突 → 409
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    return {
        "job_id": job.id,
        "status": job.status,
        "engine": "basic_pitch",
        "model": _BASIC_PITCH_MODEL,
        "honest_notice": (
            "Queued for the Basic Pitch CPU worker; poll GET /transcription/{job_id}."
        ),
    }


def _load_job_or_404(job_id: str) -> dict:
    queue = get_job_queue()
    job = queue.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"job '{job_id}' not found")
    return job.to_dict()


@router.get("/transcription/{job_id}")
def transcription_result(job_id: str) -> dict:
    """任务状态; 成功时附带 notes 概览与 MusicIR JSON 内容。"""
    body = _load_job_or_404(job_id)
    if body.get("status") == "succeeded":
        result = body.get("result") or {}
        doc_path = Path(str(result.get("musicir_path", "")))
        if doc_path.is_file():
            result["musicir"] = json.loads(doc_path.read_text(encoding="utf-8"))
        body["result"] = result
    return {"job": body}


@router.get("/transcription/{job_id}/midi")
def transcription_midi(job_id: str) -> FileResponse:
    """下载转录产出的 MIDI(仅 succeeded 且文件在盘时)。"""
    body = _load_job_or_404(job_id)
    if body.get("status") != "succeeded":
        raise HTTPException(
            status_code=409,
            detail=f"job status is '{body.get('status')}'; MIDI available only when succeeded",
        )
    midi_path = Path(str((body.get("result") or {}).get("midi_path", "")))
    if not midi_path.is_file():
        raise HTTPException(status_code=410, detail="midi artifact missing on disk")
    return FileResponse(
        midi_path, media_type="audio/midi", filename=f"{job_id}.mid"
    )
