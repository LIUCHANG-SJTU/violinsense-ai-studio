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


_MAGIC = (  # 真实格式嗅探(前 12 字节) — 不信任客户端扩展名
    (b"RIFF", "wav"),   # WAV/RIFF(第 8-11 字节为 WAVE, 宽松匹配 RIFF 头即可)
    (b"fLaC", "flac"),
    (b"OggS", "ogg"),
)


@router.post("/transcribe")
def transcribe(
    file: UploadFile = File(...),
    instrument: str = Form(default="auto"),
    idempotency_key: str | None = Form(default=None, max_length=128),
) -> dict:
    """上传音频入队转录。返回 job_id 与诚实的 worker 状态提示。

    加固(评审 §三.4): 大小上限(读 MAX+1 即断流, 防内存放大)、魔数嗅探、
    幂等键透传到持久化队列(同键同 payload 返回既有任务)。
    Hardened: size cap enforced while streaming (read MAX+1 then abort),
    magic-byte sniffing, idempotency key passed through to the queue.
    """
    ext = (file.filename or "").rsplit(".", 1)[-1].lower() or "wav"
    if ext not in _ALLOWED_EXTS:
        raise HTTPException(
            status_code=415,
            detail=f"extension .{ext} not allowed; allowed: {sorted(_ALLOWED_EXTS)}",
        )
    from .. import config

    max_bytes = config.MAX_UPLOAD_BYTES
    data = file.file.read(max_bytes + 1)
    if len(data) == 0:
        raise HTTPException(status_code=422, detail="empty upload")
    if len(data) > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"upload larger than {max_bytes // (1024 * 1024)} MB",
        )
    if not any(data.startswith(m) for m, _e in _MAGIC):
        raise HTTPException(
            status_code=415,
            detail="file content does not look like WAV/FLAC/OGG (magic-byte check)",
        )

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
            idempotency_key=idempotency_key,
        )
    except ValueError as exc:  # 同键不同 payload → 409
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
    """下载转录产出的 MIDI(仅 succeeded)。优先 canonical 路径, 回退 attempt 路径。"""
    body = _load_job_or_404(job_id)
    if body.get("status") != "succeeded":
        raise HTTPException(
            status_code=409,
            detail=f"job status is '{body.get('status')}'; MIDI available only when succeeded",
        )
    result = body.get("result") or {}
    # canonical 是赢家晋升的稳定副本; attempt 路径是不可变的原始产物(接管场景下
    # canonical 可能属于另一 attempt, 以 DB 里登记的路径为准)
    # Prefer the winner-promoted canonical copy; fall back to the DB-registered
    # attempt-scoped artifact (immutable even under worker takeover).
    candidates = [
        Path(str(result.get("canonical_midi_path", "") or "")),
        Path(str(result.get("midi_path", "") or "")),
    ]
    for p in candidates:
        if p.name and p.is_file():
            return FileResponse(p, media_type="audio/midi", filename=f"{job_id}.mid")
    raise HTTPException(status_code=410, detail="midi artifact missing on disk")
