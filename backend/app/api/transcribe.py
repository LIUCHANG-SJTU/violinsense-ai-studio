"""Transcription endpoints (P1-A): audio upload → persistent queue → CPU worker.

链路: POST /transcribe(multipart) → 存音频 → 队列 → Basic Pitch Worker(常驻,
模型复用)→ MIDI + MusicIR 落盘 → GET /transcription/{id} 查询 → /midi 下载。
无 Worker 在跑时任务安全排队(诚实提示), 绝不伪造转录结果。
"""
from __future__ import annotations

import json
from pathlib import Path

from typing import Literal

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from ..database.job_queue import get_job_queue
from ..services import storage
from .. import config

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
    instrument: Literal["auto", "violin", "piano", "guitar"] = Form(default="auto"),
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

    saved = storage.save_upload(data, ext)  # 内容寻址: 同音频→同路径(幂等稳定)
    audio_sha = storage.content_sha256(data)
    queue = get_job_queue()
    try:
        job = queue.enqueue(
            "transcription",
            {
                "audio_path": str(saved),
                "audio_sha256": audio_sha,   # 稳定内容标识 — payload 跨重试不变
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


_PUBLIC_JOB_FIELDS = (
    # 公开白名单(P0-§三 评审): lease_token / payload 内部路径 / worker 凭证
    # 与内部字段一律不对外暴露 — UI 只需要状态、结果概要与时间戳。
    # Public whitelist: internal fields (lease token, server paths, payload)
    # never leave the server.
    "id", "job_type", "status", "error_message", "created_at", "updated_at",
)


def _public_job_view(body: dict) -> dict:
    out = {k: body.get(k) for k in _PUBLIC_JOB_FIELDS}
    result = body.get("result") or {}
    safe_result = {
        "n_notes": result.get("n_notes"),
        "engine": result.get("engine"),
        "model": result.get("model"),
        "has_midi": bool(result.get("midi_path")),
        # 相对 URL — 绝对服务器路径不出网(下载走专用端点)
        "midi_url": f"/api/v1/transcription/{body.get('id')}/midi",
    }
    out["result"] = safe_result
    return out


def _load_musicir_document(job_body: dict) -> dict:
    """读取并经 MusicIRDocument 校验/规范化的转录文档(结构不匹配显式报错)。"""
    result = job_body.get("result") or {}
    controlled = (config.DATA_DIR / "midi" / "attempts").resolve()
    doc_path = Path(str(result.get("musicir_path", "")))
    try:
        doc_path.resolve().relative_to(controlled)
    except (ValueError, OSError):
        raise HTTPException(status_code=403, detail="artifact path outside controlled directory")
    if not doc_path.is_file():
        raise HTTPException(status_code=410, detail="musicir artifact missing on disk")
    from musicir.models import MusicIRDocument

    raw = json.loads(doc_path.read_text(encoding="utf-8"))
    try:
        doc = MusicIRDocument.from_dict(raw)
    except Exception as exc:  # 结构不匹配 → 明确报错, 不静默透传
        raise HTTPException(
            status_code=500, detail=f"stored MusicIR failed schema validation: {exc}"
        ) from exc
    return doc.to_dict()


@router.get("/transcription/{job_id}")
def transcription_result(job_id: str) -> dict:
    """任务状态(公开白名单视图); 成功时附带经校验的 MusicIR 文档。"""
    body = _load_job_or_404(job_id)
    public = _public_job_view(body)
    if body.get("status") == "succeeded":
        public["musicir"] = _load_musicir_document(body)
    return public


@router.get("/transcription/{job_id}/midi")
def transcription_midi(job_id: str) -> FileResponse:
    """下载转录产出的 MIDI(仅 succeeded)。

    P0-2 协议: 直接读取 DB 登记的获胜 attempt 不可变路径 — 不移动、不晋升、
    不存在跨库/文件系统一致性问题。
    P0-2 protocol: serve the DB-registered immutable winning attempt artifact
    directly — no moving, no promotion, no cross-store consistency issues.
    """
    body = _load_job_or_404(job_id)
    if body.get("status") != "succeeded":
        raise HTTPException(
            status_code=409,
            detail=f"job status is '{body.get('status')}'; MIDI available only when succeeded",
        )
    if body.get("job_type") != "transcription":
        raise HTTPException(status_code=409, detail="job is not a transcription")
    # 统一使用 config.DATA_DIR(不重复解析环境变量); resolve() + is_relative_to()
    # 严格边界 — 字符串 startswith 会放过 /data/midi_other 这类相似前缀。
    # Single config source: config.DATA_DIR; resolve() + is_relative_to() —
    # string startswith would wrongly accept sibling dirs like midi_other.
    controlled = (config.DATA_DIR / "midi" / "attempts").resolve()
    midi_path = Path(str((body.get("result") or {}).get("midi_path", "")))
    try:
        resolved = midi_path.resolve()
        resolved.relative_to(controlled)
    except (ValueError, OSError):
        raise HTTPException(status_code=403, detail="artifact path outside controlled directory")
    if not resolved.is_file():
        raise HTTPException(status_code=410, detail="midi artifact missing on disk")
    return FileResponse(resolved, media_type="audio/midi", filename=f"{job_id}.mid")
