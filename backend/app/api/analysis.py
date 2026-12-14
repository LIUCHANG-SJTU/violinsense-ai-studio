"""Real acoustic analysis endpoint (V0.2).

POST /api/v1/analysis — upload audio, get the same ``Analysis`` JSON the
frontend already renders from static files, now computed from the recording.
"""
from __future__ import annotations

import io
import json
import math
from pathlib import Path

import numpy as np
import soundfile as sf
from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from engines.acoustic.feedback import make_feedback
from engines.acoustic.notes import hz_to_note, note_to_hz
from engines.acoustic.pitch import (
    VIOLIN_FMAX_HZ,
    VIOLIN_FMIN_HZ,
    cents_error,
    extract_pitch,
    summarize_pitch,
)
from .. import config
from ..schemas import (
    Analysis,
    AnalysisAccepted,
    AnalysisMeta,
    AnalysisSource,
    AnalysisSummary,
    Feedback,
    PitchPoint,
    RecordingType,
    VibratoInfo,
)
from ..services import storage

router = APIRouter()

_ALLOWED_EXTS = {"wav", "flac", "ogg", "aiff", "mp3"}  # mp3 needs libsndfile >= 1.1


def _load_audio(data: bytes) -> tuple[np.ndarray, int]:
    try:
        y, sr = sf.read(io.BytesIO(data), dtype="float32", always_2d=True)
    except Exception as exc:
        raise HTTPException(
            status_code=415,
            detail=(
                f"cannot decode audio ({exc}). Supported: WAV/FLAC/OGG. "
                "Convert MP3 to WAV first, or install ffmpeg-based decoding."
            ),
        ) from exc
    y = y.mean(axis=1)  # mono mixdown
    if y.size < 2048:
        raise HTTPException(status_code=422, detail="audio too short (need >= ~0.1s)")
    if sr != config.TARGET_SR:
        import librosa

        y = librosa.resample(y, orig_sr=sr, target_sr=config.TARGET_SR)
        sr = config.TARGET_SR
    return y.astype(np.float32), sr


def _resolve_target(
    target_note: str | None,
    target_frequency_hz: float | None,
    a4_hz: float,
) -> tuple[str, float]:
    # a4_hz 由请求显式携带(契约 §2) — 音名换算以请求者的音乐会音高为准,
    # 而非服务器全局默认; 与前端上传表单的 a4_hz 字段闭环。
    # a4_hz is carried by the request (contract §2) — note conversion follows
    # the caller's concert pitch rather than a server-wide default.
    if target_frequency_hz and target_frequency_hz > 0:
        return hz_to_note(target_frequency_hz, a4_hz), float(target_frequency_hz)
    if target_note:
        try:
            return target_note.strip(), note_to_hz(target_note, a4_hz)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    raise HTTPException(
        status_code=422,
        detail="provide target_note (e.g. 'A4') or target_frequency_hz",
    )


@router.post("/analysis", response_model=AnalysisAccepted)
def analyze_audio(
    file: UploadFile = File(...),
    target_note: str | None = Form(default=None),
    target_frequency_hz: float | None = Form(default=None),
    recording_type: RecordingType = Form(default="phrase"),
    title: str | None = Form(default=None),
    sample_id: str | None = Form(default=None),
    a4_hz: float | None = Form(default=None),
) -> AnalysisAccepted:
    ext = (file.filename or "").rsplit(".", 1)[-1].lower() or "wav"
    if ext not in _ALLOWED_EXTS:
        raise HTTPException(
            status_code=415,
            detail=f"extension .{ext} not allowed; allowed: {sorted(_ALLOWED_EXTS)}",
        )
    data = file.file.read()
    if len(data) == 0:
        raise HTTPException(status_code=422, detail="empty upload")
    if len(data) > config.MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"upload larger than {config.MAX_UPLOAD_BYTES // (1024 * 1024)} MB",
        )

    y, sr = _load_audio(data)
    # 请求级 A4(缺省回退服务器配置); 合法范围 380-500 Hz, 防御离谱输入
    # Request-level A4 (falls back to server config); sane range 380-500 Hz.
    effective_a4 = a4_hz if a4_hz and 380.0 <= a4_hz <= 500.0 else config.A4_HZ
    note, freq = _resolve_target(target_note, target_frequency_hz, effective_a4)

    track = extract_pitch(y, sr, fmin=VIOLIN_FMIN_HZ, fmax=VIOLIN_FMAX_HZ)
    summary = summarize_pitch(track, freq)
    verdict = make_feedback(summary, note)

    duration = track.duration_sec or float(y.size / sr)
    curve = [
        PitchPoint(
            time=float(t),
            f0=None if math.isnan(f) else float(f),
            cents=None if math.isnan(f) else float(cents_error(f, freq)),
        )
        for t, f in zip(track.times.tolist(), track.f0.tolist())
    ]

    analysis_id = storage.new_analysis_id()
    analysis = Analysis(
        sample_id=sample_id or f"upload_{analysis_id}",
        title=title or f"{note} — uploaded recording",
        engine=track.engine,
        recording_type=recording_type,
        target_note=note,
        target_frequency_hz=freq,
        duration_sec=duration,
        summary=AnalysisSummary(
            mean_f0_hz=summary.mean_f0_hz,
            median_f0_hz=summary.median_f0_hz,
            std_f0_hz=summary.std_f0_hz,
            mean_cents_error=summary.mean_cents_error,
            median_cents_error=summary.median_cents_error,
            voiced_ratio=summary.voiced_ratio,
            stable_frames_ratio=summary.stable_frames_ratio_within_10cents,
        ),
        pitch_curve=curve,
        feedback=Feedback(en=verdict.en, zh=verdict.zh, band=verdict.band),
        source=AnalysisSource(
            source_name="user_upload",
            source_url="",
            license="private",
            attribution="user",
            can_show_publicly=False,
        ),
        meta=AnalysisMeta(
            engine=track.engine,
            n_frames=summary.n_frames,
            n_voiced=summary.n_voiced,
            sample_rate=sr,
            target_a4_hz=effective_a4,
            vibrato=VibratoInfo(
                detected=summary.vibrato_detected,
                rate_hz=summary.vibrato_rate_hz,
                extent_cents=summary.vibrato_extent_cents,
            ),
        ),
    )

    storage.save_upload(data, ext)  # keep raw audio for reproducibility
    storage.save_analysis(analysis_id, analysis.model_dump(mode="json"))
    return AnalysisAccepted(analysis_id=analysis_id, analysis=analysis)


@router.get("/analysis/{analysis_id}", response_model=Analysis)
def get_analysis(analysis_id: str) -> Analysis:
    payload = storage.load_analysis(analysis_id)
    if payload is None:
        raise HTTPException(status_code=404, detail="analysis not found")
    return Analysis.model_validate(payload)
