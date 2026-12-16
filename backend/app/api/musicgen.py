"""AI Music Studio endpoints (V1.0 Workflow K): prompt → ACE-Step GPU queue.

契约 / Contract:
  POST /api/v1/musicgen/generate    → MusicGenerationAccepted(result + notice)
  GET  /api/v1/musicgen/capability  → honest three-state readiness probe
  GET  /api/v1/musicgen/jobs/{id}   → musicgen public job view (adds audio_url)
  GET  /api/v1/musicgen/audio/{id}  → serve the real generated WAV (succeeded only)

状态查询沿用现有 jobs API: GET /api/v1/jobs、GET /api/v1/jobs/{id}、
POST /api/v1/jobs/{id}/cancel 全部照旧可用 — 本路由不另起生命周期,
仅补充 musicgen 专属的公开视图(通用视图的 result 白名单是转录特化的,
拿不到 audio_url)与音频产物下载端点。
Status polling reuses the existing jobs API (GET /api/v1/jobs,
/api/v1/jobs/{job_id}, POST /api/v1/jobs/{job_id}/cancel). This router adds
only the musicgen-specific public view (the generic view's result whitelist is
transcription-specific and cannot carry audio_url) and the audio download.

诚实规则(仓库规则: 禁伪造 GPU 输出 / Honesty rules — no fabricated GPU output):
  - 任务入队 job_type="musicgen", 由 GPU Worker 消费; 路由层绝不合成音频;
  - audio_url 仅在真实产物落盘后出现; capability 如实三态(available /
    pending / unavailable), 由 backend/app/services/ace_capability.py 探测;
  - GPU 未就绪时 Worker 会把任务 honest fail("ACE-Step GPU 未就绪"),
    不会返回占位 WAV。
  - Jobs enqueue with job_type="musicgen" for the GPU worker; the router never
    synthesizes audio. audio_url appears only after a real artifact lands on
    disk. Capability is reported as probed. Before the GPU is ready the worker
    honest-fails jobs with "ACE-Step GPU 未就绪" — never a placeholder WAV.
"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .. import config
from ..database.job_queue import get_job_queue
from ..services.ace_capability import detect_capability
from pathlib import Path

router = APIRouter(tags=["musicgen"])

_ENGINE = "ace-step-1.5"
# payload 版本号: Worker 依据它识别契约; 跨重试不变(payload 幂等键的一部分)。
# Payload version so the worker can pin the contract; stable across retries
# (part of the idempotency payload identity).
_PAYLOAD_VERSION = 1

# 受控产物目录: Worker 只允许写这里, 下载端点只允许读这里。
# Controlled artifact dir: the worker writes attempts only here, and the
# download endpoint serves files only from here.
def _attempts_root() -> Path:
    return (config.DATA_DIR / "musicgen" / "attempts").resolve()


class MusicGenerationRequest(BaseModel):
    """生成请求契约 / Generation request contract.

    prompt 必填(2..2000); 其余可选 — 与 MusicGenerationRequest{prompt,
    lyrics?, style?, bpm?, duration_sec?, with_vocals?} 对齐。
    """

    prompt: str = Field(..., min_length=2, max_length=2000)
    lyrics: str = Field("", max_length=4000)
    style: str = Field("", max_length=120)
    bpm: int = Field(92, ge=40, le=220)
    duration_sec: int = Field(30, ge=5, le=240)
    with_vocals: bool = False
    idempotency_key: Optional[str] = Field(None, max_length=128)


class MusicGenerationResult(BaseModel):
    """MusicGenerationResult{job_id, status, audio_url?, error?} — 任务侧结果契约。"""

    job_id: str
    status: str
    audio_url: Optional[str] = None
    error: Optional[str] = None


class MusicGenerationAccepted(MusicGenerationResult):
    """入队响应: 结果 + 诚实提示 + 当时能力态(前端横幅用)。

    Accepted response: result + honest notice + the capability probed at
    submit time (drives the frontend banner).
    """

    honest_notice: str
    capability: str


def _honest_notice(capability: str, detail: str, job_id: str) -> str:
    """按能力态给出不夸大的提示 / Capability-honest enqueue notice."""
    if capability == "available":
        return (
            "Queued for the ACE-Step 1.5 GPU worker; poll GET /api/v1/jobs/"
            f"{job_id} or GET /api/v1/musicgen/jobs/{job_id}."
        )
    if capability == "pending":
        return (
            "Queued, but the ACE-Step GPU worker is not ready on this host "
            f"(capability=pending: {detail}) The job stays queued until the "
            "GPU worker runs; no audio is fabricated in the meantime."
        )
    return (
        "Queued, but ACE-Step is not configured on this host "
        "(capability=unavailable). The worker will honest-fail this job with "
        "'ACE-Step GPU 未就绪' unless ACE-Step gets configured first."
    )


@router.post("/musicgen/generate", response_model=MusicGenerationAccepted)
def generate(req: MusicGenerationRequest) -> MusicGenerationAccepted:
    """入队一次 ACE-Step 生成(复用持久化任务队列, job_type="musicgen")。

    Enqueue one ACE-Step generation via the persistent job queue. The response
    carries the queued status plus the capability probed right now — the
    router itself never runs inference and never fabricates audio.
    """
    # pydantic 的 min_length 在 strip 之前生效 — 纯空白 prompt 在此显式拒绝,
    # 避免把空白任务推进 GPU 队列白耗一次租约。
    # pydantic min_length runs before stripping — reject whitespace-only
    # prompts explicitly instead of pushing a blank job into the GPU queue.
    if not req.prompt.strip():
        raise HTTPException(status_code=422, detail="prompt must not be blank")
    capability = detect_capability()
    payload = {
        "engine": _ENGINE,
        "request_version": _PAYLOAD_VERSION,
        "prompt": req.prompt.strip(),
        "lyrics": req.lyrics.strip(),
        "style": req.style.strip(),
        "bpm": req.bpm,
        "duration_sec": req.duration_sec,
        "with_vocals": req.with_vocals,
    }
    queue = get_job_queue()
    try:
        job = queue.enqueue("musicgen", payload, idempotency_key=req.idempotency_key)
    except ValueError as exc:  # 同键不同 payload → 409(与转录路由语义一致)
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    return MusicGenerationAccepted(
        job_id=job.id,
        status=job.status,
        audio_url=None,  # 尚无真实产物 → 显式 None, 绝不给占位 URL
        error=None,
        honest_notice=_honest_notice(capability.capability, capability.detail, job.id),
        capability=capability.capability,
    )


@router.get("/musicgen/capability")
def capability() -> dict[str, Any]:
    """如实探测 ACE-Step 就绪状态(available/pending/unavailable 三态)。

    Honest ACE-Step readiness probe. Recomputed on every call — no caching,
    so a GPU coming up (or going down) is reflected immediately.
    """
    return detect_capability().to_dict()


# ---- musicgen 公开任务视图(白名单 + audio_url) --------------------------------
# _PUBLIC_JOB_FIELDS 与 transcription 路由一致: 内部字段(lease_token / payload /
# 绝对路径 / worker_id)一律不出网。result 白名单换成 musicgen 语义。
# Public whitelist mirrors the transcription router: internal fields never
# leave the server; the result whitelist carries musicgen semantics instead.

_PUBLIC_JOB_FIELDS = (
    "id", "job_type", "status", "error_message", "created_at", "updated_at",
)


def _musicgen_public_view(body: dict) -> dict:
    out = {k: body.get(k) for k in _PUBLIC_JOB_FIELDS}
    result = body.get("result") or {}
    has_audio = bool(result.get("audio_path"))
    out["result"] = {
        "engine": result.get("engine"),
        "model": result.get("model"),
        "duration_sec": result.get("duration_sec"),
        "sample_rate": result.get("sample_rate"),
        "sha256_audio": result.get("sha256_audio"),
        # 相对 URL — 绝对服务器路径不出网(下载走专用端点, 同转录 MIDI 模式)
        "has_audio": has_audio,
        "audio_url": f"/api/v1/musicgen/audio/{body.get('id')}" if has_audio else None,
    }
    return out


def _load_musicgen_job_or_404(job_id: str) -> dict:
    queue = get_job_queue()
    job = queue.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"job '{job_id}' not found")
    body = job.to_dict()
    if body.get("job_type") != "musicgen":
        raise HTTPException(status_code=409, detail="job is not a musicgen job")
    return body


@router.get("/musicgen/jobs/{job_id}")
def musicgen_job_view(job_id: str) -> dict:
    """musicgen 任务公开视图: 状态 + succeeded 时的 audio_url。

    Musicgen public job view: status plus audio_url once the real artifact
    exists. Status polling can also use the existing GET /api/v1/jobs/{job_id};
    this view exists because that generic view's result whitelist is
    transcription-specific and cannot carry audio_url.
    """
    return _musicgen_public_view(_load_musicgen_job_or_404(job_id))


@router.get("/musicgen/audio/{job_id}")
def musicgen_audio(job_id: str) -> FileResponse:
    """下载真实生成的 WAV(仅 succeeded; 加固同转录 MIDI 下载端点)。

    Serve the real generated WAV (succeeded only). Hardened exactly like the
    transcription MIDI download: job-type check, controlled-directory check via
    resolve() + relative_to() (string startswith would wrongly accept sibling
    dirs), and an explicit 410 when the artifact vanished from disk.
    """
    body = _load_musicgen_job_or_404(job_id)
    if body.get("status") != "succeeded":
        raise HTTPException(
            status_code=409,
            detail=f"job status is '{body.get('status')}'; audio available only when succeeded",
        )
    audio_path = Path(str((body.get("result") or {}).get("audio_path", "")))
    try:
        resolved = audio_path.resolve()
        resolved.relative_to(_attempts_root())
    except (ValueError, OSError):
        raise HTTPException(status_code=403, detail="artifact path outside controlled directory")
    if not resolved.is_file():
        raise HTTPException(status_code=410, detail="audio artifact missing on disk")
    return FileResponse(resolved, media_type="audio/wav", filename=f"{job_id}.wav")
