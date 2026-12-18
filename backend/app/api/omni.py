"""AI Maestro × Qwen2.5-Omni 音频理解端点(R6.6 P0 产品闭环)。

契约 / Contract:
  POST /api/v1/omni/analyze    → 上传音频 + 提问, 入队 job_type="omni"
  GET  /api/v1/omni/capability → 诚实两态就绪探测(权重磁盘事实)
  GET  /api/v1/omni/jobs/{id}  → omni 公开任务视图(succeeded 时附 answer_url)
  GET  /api/v1/omni/answer/{id} → 真实 Thinker 文本回答(succeeded only)

状态查询沿用现有 jobs API(GET /api/v1/jobs 等) — 本路由不另起生命周期,
与 musicgen 路由完全同构。

诚实规则(仓库规则: 禁伪造模型输出 / Honesty rules — no fabricated output):
  - 任务入队 job_type="omni", 由常驻 CPU worker 消费; 路由层绝不合成回答;
  - answer_url 仅在真实产物落盘后出现; capability 如实两态;
  - 权重不在位时路由直接 503, 不入队(任务永远无人消费不是诚实行为)。
  - Jobs enqueue with job_type="omni" for the resident CPU worker; the router
    never fabricates text. answer_url appears only after a real artifact lands
    on disk. With weights missing the router returns 503 instead of enqueuing
    a job no worker could honestly serve.
"""
from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse

from .. import config
from ..database.job_queue import get_job_queue
from ..services.omni_capability import detect_capability

router = APIRouter(tags=["omni"])

_ALLOWED_EXT = {".wav", ".mp3", ".flac", ".m4a", ".ogg", ".webm"}
_MAX_UPLOAD_BYTES = 100 * 1024 * 1024  # 100MB — CPU 推理音频不宜更长


def _uploads_root() -> Path:
    return (config.DATA_DIR / "omni" / "uploads").resolve()


def _attempts_root() -> Path:
    return (config.DATA_DIR / "omni" / "attempts").resolve()


def _load_omni_job_or_404(job_id: str) -> dict:
    """加载 omni 任务并校验 job_type(与 musicgen 同加固)。"""
    queue = get_job_queue()
    job = queue.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"job '{job_id}' not found")
    body = job.to_dict()
    if body.get("job_type") != "omni":
        raise HTTPException(status_code=409, detail="job is not an omni job")
    return body


@router.post("/omni/analyze")
async def analyze(
    audio: UploadFile = File(...),
    question: str = Form(""),
) -> dict[str, Any]:
    """上传一段演奏音频 + 提问 → 入队 Omni Thinker 音频理解任务。

    EN: store the uploaded audio in a controlled dir, enqueue job_type="omni"
    with {audio_path, question}. No inference happens here.
    """
    capability = detect_capability()
    if capability.capability != "available":
        raise HTTPException(
            status_code=503,
            detail={
                "error": "omni_unavailable",
                "detail": capability.detail,
                "fallback_source": "rules_engine",
            },
        )

    question = (question or "").strip()
    if not question:
        question = "请分析这段音频的音乐特征(音高、节奏、音色、演奏技法)。"

    suffix = Path(audio.filename or "").suffix.lower()
    if suffix not in _ALLOWED_EXT:
        raise HTTPException(
            status_code=422,
            detail=f"unsupported audio extension '{suffix}'; "
                   f"allowed: {sorted(_ALLOWED_EXT)}")

    upload_id = uuid.uuid4().hex
    dest = _uploads_root() / f"{upload_id}{suffix}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    size = 0
    with dest.open("wb") as fh:
        while chunk := await audio.read(1024 * 1024):
            size += len(chunk)
            if size > _MAX_UPLOAD_BYTES:
                fh.close()
                dest.unlink(missing_ok=True)
                raise HTTPException(status_code=413, detail="audio too large (max 100MB)")
            fh.write(chunk)
    if size == 0:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail="empty audio upload")

    queue = get_job_queue()
    job = queue.enqueue("omni", {
        "audio_path": str(dest),
        "question": question,
    })
    return {
        "job_id": job.id,
        "status": job.status,
        "question": question,
        "answer_url": None,  # 尚无真实产物 → 显式 None
        "capability": capability.capability,
    }


@router.get("/omni/capability")
def capability() -> dict[str, Any]:
    """如实探测 Omni 就绪状态(权重磁盘事实, 每次调用重算)。"""
    cap = detect_capability()
    return {"capability": cap.capability, "detail": cap.detail}


@router.get("/omni/jobs/{job_id}")
def omni_job_view(job_id: str) -> dict:
    """omni 任务公开视图: 状态 + succeeded 时的 answer_url。"""
    body = _load_omni_job_or_404(job_id)
    answer_url: Optional[str] = None
    answer_meta: Optional[dict] = None
    if body["status"] == "succeeded":
        result = body.get("result") or {}
        answer_url = f"/api/v1/omni/answer/{body['id']}"
        answer_meta = {
            "chars": result.get("answer_chars"),
            "device": result.get("device"),
            "model": result.get("model"),
        }
    return {
        "job_id": body["id"],
        "status": body["status"],
        "error": body.get("error_message"),
        "answer_url": answer_url,
        "answer_meta": answer_meta,
    }


@router.get("/omni/answer/{job_id}",
            response_class=PlainTextResponse)
def omni_answer(job_id: str) -> FileResponse:
    """下载真实 Thinker 文本回答(仅 succeeded; 加固同 musicgen 音频端点)。"""
    body = _load_omni_job_or_404(job_id)
    if body.get("status") != "succeeded":
        raise HTTPException(
            status_code=409,
            detail=f"job status is '{body.get('status')}'; "
                   "answer available only when succeeded")
    answer_path = Path(str((body.get("result") or {}).get("answer_path", "")))
    try:
        resolved = answer_path.resolve()
        resolved.relative_to(_attempts_root())
    except (ValueError, OSError):
        raise HTTPException(status_code=403, detail="artifact path outside controlled directory")
    if not resolved.is_file():
        raise HTTPException(status_code=410, detail="answer artifact missing on disk")
    return FileResponse(resolved, media_type="text/plain; charset=utf-8",
                        filename=f"{job_id}.txt")
