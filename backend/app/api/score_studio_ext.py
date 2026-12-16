"""Score Studio 扩展端点(R5 Agent X): OMR / 钢琴转录异步任务 + FluidSynth 渲染.

链路(全部走持久化任务队列, 不阻塞 API 事件循环; `def` 端点跑在线程池):
  POST /score-studio-ext/omr-jobs              乐谱图片(单页 PNG/JPG)→ 入队 omr 任务
                                               (Worker 调 Audiveris 真实识别)
  POST /score-studio-ext/piano-transcribe-jobs 音频(MP3/WAV)→ 入队 piano_transcription
                                               任务(Worker 调 Transkun 真实推理,
                                               WAV 由 Worker 经 ffmpeg 转 MP3 —
                                               上游 CLI 只读 MP3)
  GET  /score-studio-ext/jobs/{job_id}         公开白名单任务视图; succeeded 附
                                               经校验的 MusicIR 文档
  POST /score-studio-ext/render-audio          MusicIR → FluidSynth 离线渲染 WAV
                                               (确定性, 有界: 音符数/总时长上限)

诚实边界(不伪造):
  - 多页 PDF 本轮不支持 — 显式 415 + 结构化说明(PENDING), 绝不静默降级到单页。
  - 引擎不可用由 Worker 如实 fail(带 stderr 摘录), 端点绝不生成假 MusicIR。
  - Basic Pitch / Transkun / Audiveris 均不输出逐音符置信度 — GET 视图如实带
    confidence=None 标注(见 omr/transcribe 已有契约)。
  挂载约定: 与 omr.py 相同 — 集成者在 main.py
  `app.include_router(score_studio_ext.router, prefix=config.API_PREFIX)`;
  测试用独立 FastAPI app include_router 自验(main.py 不由本模块改动)。

EN: Score Studio extension endpoints (R5 Agent X). OMR (Audiveris) and piano
transcription (Transkun) go through the persistent job queue as new job types;
render-audio is a bounded deterministic offline FluidSynth render. Multi-page
PDF is explicitly 415'd as PENDING (never silently downgraded). Workers fail
honestly with stderr excerpts; no endpoint fabricates MusicIR. Mounting mirrors
omr.py: integrators include_router; tests use an independent FastAPI app.
"""
from __future__ import annotations

import hashlib
import os
from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from ..database.job_queue import get_job_queue
from ..services import storage
from .. import config

router = APIRouter(prefix="/score-studio-ext", tags=["score-studio-ext"])

# 任务类型(与 Worker claim 契约一致) / job types (must match the worker contract)
JOB_TYPE_OMR = "omr"
JOB_TYPE_PIANO_TRANSCRIPTION = "piano_transcription"
_SERVED_JOB_TYPES = {JOB_TYPE_OMR, JOB_TYPE_PIANO_TRANSCRIPTION}

# 上传白名单 + 魔数嗅探(不信任客户端扩展名) — 与 omr.py / transcribe.py 同纪律
# Upload whitelists + magic-byte sniffing — same discipline as omr.py/transcribe.py.
_OMR_ALLOWED_EXTS = {"png", "jpg", "jpeg"}
_OMR_MAGIC = (
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"\xff\xd8\xff", "jpg"),
)
_AUDIO_ALLOWED_EXTS = {"mp3", "wav"}
_AUDIO_MAGIC = (
    (b"RIFF", "wav"),
    (b"ID3", "mp3"),
    (b"\xff\xfb", "mp3"),   # MPEG-1 layer 3 无标签帧头
    (b"\xff\xf3", "mp3"),   # MPEG-2/2.5
    (b"\xff\xf2", "mp3"),
)

OMR_MAX_UPLOAD_BYTES = int(
    os.environ.get("VIOLINSENSE_OMR_MAX_UPLOAD_MB", "30")) * 1024 * 1024
AUDIO_MAX_UPLOAD_BYTES = int(
    os.environ.get("VIOLINSENSE_MAX_UPLOAD_MB", "50")) * 1024 * 1024

# FluidSynth 渲染有界约束(求解器/渲染器上限, 延迟有界) — 引擎自身还有
# MAX_EVENTS/MAX_RENDER_SEC 双保险。/ Bounded render caps (engine has its own
# MAX_EVENTS/MAX_RENDER_SEC as a second guard).
RENDER_MAX_NOTES = int(os.environ.get("VIOLINSENSE_RENDER_MAX_NOTES", "1000"))


def _sniff_ext(data: bytes, filename: str | None, allowed: set[str],
               magic, kind: str) -> str:
    """扩展名 + 魔数 + 非空校验; 返回规范扩展名, 违规抛 4xx。

    Extension + magic-byte + non-empty validation; raises 4xx on violation.
    """
    from pathlib import PurePosixPath

    if filename:
        # 路径穿越拒绝(与 audiotools/omr 同纪律)
        # Reject path traversal separators and dotdot outright.
        name = filename.replace("\\", "/")
        if ".." in name or name.startswith("/") or PurePosixPath(name).is_absolute() \
                or len(PurePosixPath(name).parts) > 1:
            raise HTTPException(status_code=422, detail="filename must be a bare name (no path separators)")
    ext = (filename or "").rsplit(".", 1)[-1].lower() if filename and "." in filename else ""
    if ext not in allowed:
        raise HTTPException(
            status_code=415,
            detail=f"extension .{ext or '(none)'} not allowed; allowed: {sorted(allowed)}",
        )
    if len(data) == 0:
        raise HTTPException(status_code=422, detail="empty upload")
    if not any(data.startswith(m) for m, _e in magic):
        raise HTTPException(
            status_code=415,
            detail=f"file content does not look like {kind} (magic-byte check)",
        )
    return ext


def _enqueue(job_type: str, payload: dict, idempotency_key: Optional[str],
             honest_notice: str) -> dict:
    """统一入队出口: 幂等键冲突 → 409; 返回 job_id + 诚实提示。"""
    queue = get_job_queue()
    try:
        job = queue.enqueue(job_type, payload, idempotency_key=idempotency_key)
    except ValueError as exc:  # 同键不同 payload → 409 / same key, different payload
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"job_id": job.id, "status": job.status, "job_type": job_type,
            "honest_notice": honest_notice}


@router.post("/omr-jobs")
def create_omr_job(
    file: UploadFile = File(...),
    idempotency_key: str | None = Form(default=None, max_length=128),
) -> dict:
    """乐谱图片 → 入队 OMR 任务(Worker 调 Audiveris 真实识别)。

    多页 PDF 显式 PENDING: PDF 一律 415, 提示本轮仅支持单页图片 —
    这是能力边界声明, 不是识别失败。
    Multi-page PDF is explicitly PENDING: PDF always 415s with a clear
    capability-boundary message (this round ships single-page images only).
    """
    data = file.file.read(OMR_MAX_UPLOAD_BYTES + 1)
    filename = file.filename or ""
    # PDF 先于通用嗅探拦截 — 诚实的能力边界, 而非笼统的格式错误
    # Intercept PDF before generic sniffing — an honest capability boundary.
    if filename.lower().endswith(".pdf") or data.startswith(b"%PDF-"):
        raise HTTPException(
            status_code=415,
            detail={
                "status": "pending_multi_page_pdf",
                "message": "multi-page PDF import is PENDING; this round "
                           "supports single-page PNG/JPG only",
            },
        )
    ext = _sniff_ext(data, filename, _OMR_ALLOWED_EXTS, _OMR_MAGIC, "PNG/JPG")
    if len(data) > OMR_MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"upload larger than {OMR_MAX_UPLOAD_BYTES // (1024 * 1024)} MB",
        )
    saved = storage.save_upload(data, ext)   # 内容寻址: 幂等键跨重试稳定
    return _enqueue(
        JOB_TYPE_OMR,
        {"image_path": str(saved), "image_sha256": storage.content_sha256(data),
         "engine": "audiveris"},
        idempotency_key,
        "Queued for the Audiveris OMR worker; poll GET /score-studio-ext/jobs/{job_id}.",
    )


@router.post("/piano-transcribe-jobs")
def create_piano_transcription_job(
    file: UploadFile = File(...),
    idempotency_key: str | None = Form(default=None, max_length=128),
) -> dict:
    """音频(MP3/WAV)→ 入队钢琴转录任务(Worker 调 Transkun 真实推理)。

    WAV 由 Worker 经 ffmpeg 转 MP3(上游 readAudio 只支持 MP3); FLAC 端到端
    路径未接入 — 显式 415, 不假装支持。
    WAV is converted to MP3 by the worker via ffmpeg (upstream reads MP3
    only); FLAC is explicitly 415'd — honest boundary, not fake support.
    """
    data = file.file.read(AUDIO_MAX_UPLOAD_BYTES + 1)
    ext = _sniff_ext(data, file.filename, _AUDIO_ALLOWED_EXTS, _AUDIO_MAGIC,
                     "MP3/WAV audio")
    if len(data) > AUDIO_MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"upload larger than {AUDIO_MAX_UPLOAD_BYTES // (1024 * 1024)} MB",
        )
    saved = storage.save_upload(data, ext)
    return _enqueue(
        JOB_TYPE_PIANO_TRANSCRIPTION,
        {"audio_path": str(saved), "audio_sha256": storage.content_sha256(data),
         "engine": "transkun", "source_ext": ext},
        idempotency_key,
        "Queued for the Transkun piano-transcription worker (WAV is converted "
        "to MP3 by the worker); poll GET /score-studio-ext/jobs/{job_id}.",
    )


# ---- 任务视图 -----------------------------------------------------------------

def _load_ext_job_or_404(job_id: str) -> dict:
    job = get_job_queue().get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"job '{job_id}' not found")
    body = job.to_dict()
    if body.get("job_type") not in _SERVED_JOB_TYPES:
        raise HTTPException(
            status_code=409,
            detail=f"job '{job_id}' is a {body.get('job_type')}; this endpoint "
                   f"serves {sorted(_SERVED_JOB_TYPES)} only",
        )
    return body


# 公开白名单: 内部路径/租约凭证/worker id 不出网(与 transcribe.py 同纪律)
# Public whitelist: internal paths, lease tokens and worker ids never leave.
_EXT_PUBLIC_JOB_FIELDS = (
    "id", "job_type", "status", "error_message", "created_at", "updated_at",
    "attempts",
)


def _load_ext_musicir_document(job_body: dict) -> dict:
    """读取并经 MusicIRDocument 校验的产物(路径严格限定在受控 attempts 目录)。"""
    from pathlib import Path

    result = job_body.get("result") or {}
    controlled = (config.DATA_DIR / "score_studio" / "attempts").resolve()
    doc_path = Path(str(result.get("musicir_path", "")))
    try:
        doc_path.resolve().relative_to(controlled)
    except (ValueError, OSError):
        raise HTTPException(status_code=403, detail="artifact path outside controlled directory")
    if not doc_path.is_file():
        raise HTTPException(status_code=410, detail="musicir artifact missing on disk")
    import json as _json

    from musicir.models import MusicIRDocument

    raw = _json.loads(doc_path.read_text(encoding="utf-8"))
    try:
        doc = MusicIRDocument.from_dict(raw)
    except Exception as exc:  # 结构不匹配 → 显式报错, 不静默透传
        raise HTTPException(
            status_code=500, detail=f"stored MusicIR failed schema validation: {exc}"
        ) from exc
    return doc.to_dict()


@router.get("/jobs/{job_id}")
def ext_job_view(job_id: str) -> dict:
    """任务公开视图(白名单); succeeded 附校验后的 MusicIR 与诚实引擎元数据。"""
    body = _load_ext_job_or_404(job_id)
    result = body.get("result") or {}
    out = {k: body.get(k) for k in _EXT_PUBLIC_JOB_FIELDS}
    out["result"] = {
        "n_notes": result.get("n_notes"),
        "n_parts": result.get("n_parts"),
        "engine": result.get("engine"),
        "duration_sec": result.get("duration_sec"),
        # 诚实标注: 三个引擎都不输出逐音符置信度 / None of the three engines
        # emits per-note confidence — surfaced verbatim to the UI.
        "confidence": result.get("confidence", None),
        "confidence_note": result.get(
            "confidence_note", "engine does not provide per-note confidence"),
        "musicxml_available": bool(result.get("musicxml_path")),
    }
    if body.get("status") == "succeeded":
        out["musicir"] = _load_ext_musicir_document(body)
    return out


@router.get("/jobs/{job_id}/musicxml")
def ext_job_musicxml(job_id: str) -> Response:
    """OMR/Transkun 任务的 MusicXML 原文(Audiveris 输出 / Transkun 经转换)。"""
    body = _load_ext_job_or_404(job_id)
    if body.get("status") != "succeeded":
        raise HTTPException(
            status_code=409,
            detail=f"job status is '{body.get('status')}'; available when succeeded",
        )
    from pathlib import Path

    result = body.get("result") or {}
    controlled = (config.DATA_DIR / "score_studio" / "attempts").resolve()
    xml_path = Path(str(result.get("musicxml_path", "")))
    try:
        xml_path.resolve().relative_to(controlled)
    except (ValueError, OSError):
        raise HTTPException(status_code=403, detail="artifact path outside controlled directory")
    if not xml_path.is_file():
        raise HTTPException(status_code=410, detail="musicxml artifact missing on disk")
    return Response(
        content=xml_path.read_bytes(),
        media_type="application/vnd.recordare.musicxml+xml",
        headers={"Content-Disposition": f'attachment; filename="{job_id}.musicxml"'},
    )


# ---- FluidSynth 离线渲染 -------------------------------------------------------

class RenderRequest(BaseModel):
    """渲染请求: 校验后的 MusicIR 文档 + 可选速度覆盖。/ Render request body."""

    musicir: dict = Field(min_length=1)
    tempo_bpm: Optional[float] = Field(default=None, ge=20, le=300)


def _doc_to_synth_events(doc_dict: dict, tempo_bpm: float | None):
    """MusicIR 文档 → FluidSynth SynthEvent 列表(逐字段校验, 音符数有界)。

    走 engines/synthesis/fluidsynth_adapter.events_from_musicir 的鸭子类型契约
    (notes[].onset_beats/midi/duration_beats + track/program), 不复制第二套
    合成语义(仓库治理: 单一合成引擎)。
    Duck-typed bridge into the canonical fluidsynth adapter (single synthesis
    engine per repo governance) — no second render semantics here.
    """
    from types import SimpleNamespace

    from engines.synthesis.fluidsynth_adapter import events_from_musicir

    parts = doc_dict.get("parts") or []
    if not parts:
        raise HTTPException(status_code=422, detail="document has no parts")
    notes = []
    n_total = 0
    for idx, part in enumerate(parts):
        for ev in part.get("events") or []:
            if ev.get("kind") != "note" or ev.get("midi") is None:
                continue
            n_total += 1
            if n_total > RENDER_MAX_NOTES:
                raise HTTPException(
                    status_code=413,
                    detail=f"more than {RENDER_MAX_NOTES} notes; render endpoint is bounded",
                )
            notes.append(SimpleNamespace(
                midi=int(ev["midi"]),
                onset_beats=float(ev.get("onset_beats", 0.0)),
                duration_beats=float(ev.get("duration_beats", 1.0)),
                velocity=int(ev.get("velocity", 80)),
                track=idx % 16,
                program=int(part.get("midi_program", 0)) % 128,
            ))
    if not notes:
        raise HTTPException(status_code=422, detail="document has no notes to render")
    # 结构校验(validate(): 负时长/越界 MIDI 等) — 不渲染坏文档
    # Structural validation (validate(): negative durations, out-of-range MIDI).
    from musicir.models import MusicIRDocument

    try:
        doc = MusicIRDocument.from_dict(doc_dict)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"invalid MusicIR: {exc}") from exc
    errors = doc.validate()
    if errors:
        raise HTTPException(status_code=422, detail=f"invalid MusicIR: {errors}")
    tempo = float(tempo_bpm or doc_dict.get("tempo_bpm") or 96.0)
    try:
        return events_from_musicir(SimpleNamespace(notes=notes, tempo_bpm=tempo))
    except ValueError as exc:   # 非法时间轴等 → 422(不 500 泄栈)
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _default_sf2_path() -> str:
    """SoundFont 解析顺序: env VIOLINSENSE_SF2 → env VIOLINSENSE_SOUNDFONT_PATH
    → 有界用户级候选(与 audiveris_adapter 候选约定一致, 不做全盘 find)。"""
    import glob as _glob

    for env_name in ("VIOLINSENSE_SF2", "VIOLINSENSE_SOUNDFONT_PATH"):
        p = os.environ.get(env_name, "").strip()
        if p and os.path.isfile(p):
            return p
    for pattern in (
        os.path.expanduser("~/violinsense/assets/soundfonts/*.sf2"),
        os.path.expanduser("~/.local/share/soundfonts/*.sf2"),
    ):
        hits = sorted(_glob.glob(pattern))
        if hits:
            return hits[0]
    raise HTTPException(
        status_code=503,
        detail="no SoundFont found (set VIOLINSENSE_SF2); FluidSynth render unavailable",
    )


@router.post("/render-audio")
def render_audio(req: RenderRequest) -> Response:
    """MusicIR → FluidSynth 离线渲染 WAV(确定性; 离线路径, 非实时)。

    诚实边界: 每音符独立捕获后叠加, 尾音截断于 release(长泛音不完整) —
    引擎文档既有约定, 原样透传给调用方。
    Deterministic offline render (not real-time); per-note tails are truncated
    at release — the adapter's documented boundary, surfaced verbatim.
    """
    events = _doc_to_synth_events(req.musicir, req.tempo_bpm)
    from engines.synthesis.fluidsynth_adapter import render_events_to_wav

    try:
        wav = render_events_to_wav(events, sample_rate=22050,
                                   sf2_path=_default_sf2_path())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        # libfluidsynth / SoundFont 缺失 → 显式 503, 不伪造音频
        # Missing lib/soundfont → explicit 503, never fabricate audio.
        raise HTTPException(status_code=503, detail=f"fluidsynth unavailable: {exc}") from exc
    digest = hashlib.sha256(wav).hexdigest()[:16]
    return Response(
        content=wav,
        media_type="audio/wav",
        headers={"Content-Disposition": 'attachment; filename="score_render.wav"',
                 "X-Render-Sha256": digest,
                 "X-Render-Engine": "fluidsynth (offline, deterministic)"},
    )

