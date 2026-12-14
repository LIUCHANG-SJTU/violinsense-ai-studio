"""Async job queue endpoints for GPU generation (ACE-Step 1.5) and transcription.

EN: Enqueues requests into the persistent SKIP LOCKED job queue and reports honest
runtime readiness (returns queued/unavailable clearly when GPU worker is offline).
ZH: 面向 GPU 音乐生成（ACE-Step 1.5）与音频转录的异步任务队列接口，绝不伪造离线推理结果。
"""
from __future__ import annotations

from typing import Any, Literal, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..database.job_queue import get_job_queue
from engines.adapters.registry import probe_all_adapters
from model_gateway.gateway import get_model_gateway

router = APIRouter(tags=["jobs"])


class GenerationRequest(BaseModel):
    prompt: str = Field(..., min_length=2, max_length=2000)
    lyrics: str = Field("", max_length=4000)
    bpm: int = Field(92, ge=40, le=220)
    key: str = Field("A major", max_length=32)
    duration_sec: int = Field(30, ge=5, le=240)
    seed: Optional[int] = None
    mode: Literal["backing_track", "style_variation", "full_arrangement"] = "backing_track"
    idempotency_key: Optional[str] = Field(None, max_length=128)


class TranscriptionRequest(BaseModel):
    instrument: Literal["violin", "piano", "guitar", "auto"] = "auto"
    engine: Literal["basic_pitch", "torchcrepe", "transkun", "auto"] = "auto"
    audio_ref: str = Field(..., min_length=1, max_length=512)


@router.post("/generation")
def enqueue_generation(req: GenerationRequest) -> dict[str, Any]:
    gateway = get_model_gateway()
    spec = gateway.ace_step.build_generation_spec(
        prompt=req.prompt,
        lyrics=req.lyrics,
        bpm=req.bpm,
        key=req.key,
        duration_sec=req.duration_sec,
        seed=req.seed,
        mode=req.mode,
    )
    queue = get_job_queue()
    if hasattr(queue, "enqueue"):
        try:
            job = queue.enqueue("generation", spec, idempotency_key=req.idempotency_key)  # type: ignore[call-arg]
        except TypeError:
            job = queue.enqueue("generation", spec)
        except ValueError as exc:
            # 同一幂等键携带不同 payload → 409 Conflict(而非静默返回不匹配任务)
            # Same idempotency key with a different payload → 409 Conflict.
            raise HTTPException(status_code=409, detail=str(exc)) from exc
    else:
        raise HTTPException(status_code=500, detail="Job queue unavailable.")
    ace_ready = spec["preflight"]["status"] == "ready"
    return {
        "job_id": job.id,
        "status": job.status,
        "gpu_worker_ready": ace_ready,
        "honest_notice": (
            "Queued for ACE-Step 1.5 GPU worker."
            if ace_ready
            else "Queued in PostgreSQL/local queue, but ACE-Step 1.5 GPU weights are not active on this host. Run the SJTU A100 worker to execute."
        ),
        "job": job.to_dict(),
    }


@router.post("/transcription")
def enqueue_transcription(req: TranscriptionRequest) -> dict[str, Any]:
    adapters = {a.engine_id: a for a in probe_all_adapters()}
    chosen = req.engine
    if chosen == "auto":
        chosen = "transkun" if req.instrument == "piano" else "basic_pitch"
    cap = adapters.get(chosen)
    available = bool(cap and cap.available)
    queue = get_job_queue()
    job = queue.enqueue(
        "transcription",
        {
            "instrument": req.instrument,
            "engine": chosen,
            "audio_ref": req.audio_ref,
            "engine_available": available,
        },
    )
    return {
        "job_id": job.id,
        "status": job.status,
        "engine_available": available,
        "honest_notice": (
            f"Queued for {chosen} transcription worker."
            if available
            else f"Queued, but optional dependency '{chosen}' is not installed on this host."
        ),
        "job": job.to_dict(),
    }


@router.get("/jobs")
def list_jobs(limit: int = 30) -> dict[str, Any]:
    queue = get_job_queue()
    if hasattr(queue, "list_jobs"):
        jobs = [j.to_dict() for j in queue.list_jobs(limit=min(100, max(1, limit)))]
    else:
        jobs = []
    return {"jobs": jobs}


@router.get("/jobs/{job_id}")
def get_job(job_id: str) -> dict[str, Any]:
    queue = get_job_queue()
    job = queue.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found.")
    return {"job": job.to_dict()}


@router.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: str) -> dict[str, Any]:
    queue = get_job_queue()
    if not hasattr(queue, "cancel"):
        raise HTTPException(status_code=501, detail="Cancel unsupported by active queue backend.")
    job = queue.cancel(job_id)  # type: ignore[attr-defined]
    if not job:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found.")
    return {"job": job.to_dict()}
