"""Audio utilities API (G1 / Instrument Doctor foundation).

POST /api/v1/audiotools/analyze    上传音频 → 信号统计 JSON(含调音音分偏差
                                   与衰减时间常数)
POST /api/v1/audiotools/normalize  峰值归一化 → WAV bytes(全程内存
                                   io.BytesIO, 不落盘)

约束 / Constraints:
  - 上限 50MB(config.MAX_UPLOAD_BYTES), 白名单 .wav/.flac/.mp3;
    mp3 解码依赖 libsndfile >= 1.1(当前环境 1.2.2), 不支持时诚实 415。
  - 文件名路径穿越(分隔符/..)一律 422; 上传内容不写入磁盘。
  - 输出为录音信号的声学提示(acoustic hints), 不是实体乐器诊断;
    响应携带 disclaimer 字段, 不得移除。

Asynchronous heavy DSP / GPU 不在此路由 — 本路由是纯 CPU 快路径。
"""
from __future__ import annotations

import io
import math

import numpy as np
import soundfile as sf
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import Response

from engines.audiotools.analysis import (
    analyze_audio,
    decay_envelope,
    tuning_deviation_cents,
)

from .. import config

router = APIRouter(prefix="/audiotools", tags=["audiotools"])   # API_PREFIX 补 /api/v1

# 白名单按任务契约: wav/flac/mp3(ogg/aiff 不在本工具范围, 见 /analysis 路由)
# Whitelist per task contract: wav/flac/mp3 only for these utilities.
_ALLOWED_EXTS = {"wav", "flac", "mp3"}
# 引擎分窗/自相关的最小可用长度(~46ms @22050); 更短直接 422
# Minimum usable length for windowing/autocorrelation (~46 ms at 22050).
_MIN_SAMPLES = 1024
_DEFAULT_REF_HZ = 440.0
_DEFAULT_TARGET_PEAK = 0.9
_DISCLAIMER = (
    "acoustic hints computed from recording signal statistics; "
    "not a physical instrument diagnosis"
)


def _validate_upload_name(filename: str | None) -> str:
    """文件名安全检查: 路径穿越 422, 扩展名白名单 415。

    Filename safety: path separators / '..' → 422; extension outside the
    whitelist → 415. 返回小写扩展名。Returns the lowercase extension.
    """
    name = filename or ""
    if "/" in name or "\\" in name or ".." in name:
        raise HTTPException(
            status_code=422,
            detail="filename must not contain path separators or '..'",
        )
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in _ALLOWED_EXTS:
        raise HTTPException(
            status_code=415,
            detail=f"extension .{ext or '(none)'} not allowed; allowed: {sorted(_ALLOWED_EXTS)}",
        )
    return ext


def _read_upload(file: UploadFile) -> bytes:
    """读入内存并强制大小上限(请求时读 config → 测试可覆写)。

    Read into memory and enforce the size cap. The cap is read from config
    at request time so tests can shrink it without a 50 MB payload.
    分块读取且超限即断: 恶意超大请求不会先占满内存才报 413
    (内存上界 = 上限值 + 1MB; Starlette 已把 >1MB 请求体落盘缓冲)。
    Chunked read with early abort: an oversized hostile request is cut at
    the cap instead of being fully buffered in RAM before the 413.
    """
    max_bytes = config.MAX_UPLOAD_BYTES   # 缺省 50MB / default 50 MB
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = file.file.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"upload larger than {max_bytes // (1024 * 1024)} MB",
            )
        chunks.append(chunk)
    data = b"".join(chunks)
    if len(data) == 0:
        raise HTTPException(status_code=422, detail="empty upload")
    return data


def _decode(data: bytes) -> tuple[np.ndarray, int]:
    """soundfile 解码为 (n, ch) float32; 失败 415, 过短 422。

    Decode via soundfile to (n, ch) float32. Undecodable → 415;
    shorter than _MIN_SAMPLES → 422. 不落盘 / never written to disk.
    """
    try:
        y, sr = sf.read(io.BytesIO(data), dtype="float32", always_2d=True)
    except Exception as exc:
        raise HTTPException(
            status_code=415,
            detail=(
                f"cannot decode audio ({exc}). Supported: WAV/FLAC/MP3 "
                "(mp3 needs libsndfile >= 1.1)."
            ),
        ) from exc
    if y.shape[0] < _MIN_SAMPLES:
        raise HTTPException(
            status_code=422,
            detail=f"audio too short (need >= {_MIN_SAMPLES} samples, got {y.shape[0]})",
        )
    return y, int(sr)


@router.post("/analyze")
def analyze(file: UploadFile = File(...), ref_hz: float = Form(default=_DEFAULT_REF_HZ)) -> dict:
    """上传音频 → 信号统计 + 调音偏差 + 衰减包络(JSON)。"""
    _validate_upload_name(file.filename)
    data = _read_upload(file)
    y, sr = _decode(data)
    if not math.isfinite(ref_hz) or not 20.0 <= ref_hz <= 20000.0:
        raise HTTPException(status_code=422, detail=f"ref_hz out of range: {ref_hz}")

    mono = y.mean(axis=1)   # 引擎按单声道统计 / engine statistics are mono
    result = analyze_audio(mono, sr)

    cents = tuning_deviation_cents(mono, sr, float(ref_hz))
    voiced = math.isfinite(cents)
    result["tuning"] = {
        "ref_hz": float(ref_hz),
        "estimated_f0_hz": float(ref_hz) * 2.0 ** (cents / 1200.0) if voiced else None,
        "deviation_cents": float(cents) if voiced else None,
        "method": "fft_autocorrelation",
    }
    result["decay"] = decay_envelope(mono, sr)
    result["disclaimer"] = _DISCLAIMER
    return result


@router.post("/normalize")
def normalize(
    file: UploadFile = File(...),
    target_peak: float = Form(default=_DEFAULT_TARGET_PEAK),
) -> Response:
    """峰值归一化 → WAV bytes(PCM_16, 通道布局保留, 不落盘)。

    Peak normalization to target_peak (default 0.9): gain = target / peak,
    applied to all channels with layout preserved; output is PCM_16 WAV
    built in memory. 增益/输入输出峰值写入响应头便于核对。
    Gain and in/out peaks are echoed via response headers.
    """
    _validate_upload_name(file.filename)
    data = _read_upload(file)
    y, sr = _decode(data)
    if not math.isfinite(target_peak) or not 0.1 <= target_peak <= 1.0:
        raise HTTPException(
            status_code=422,
            detail=f"target_peak out of range (0.1–1.0): {target_peak}",
        )
    peak_in = float(np.max(np.abs(y)))
    if peak_in <= 1e-10:
        raise HTTPException(status_code=422, detail="audio is silent — nothing to normalize")
    gain = float(target_peak) / peak_in
    y_norm = np.clip(y.astype(np.float64) * gain, -1.0, 1.0)

    buf = io.BytesIO()
    sf.write(buf, y_norm.astype(np.float32), sr, format="WAV", subtype="PCM_16")
    peak_out = float(np.max(np.abs(y_norm)))
    return Response(
        content=buf.getvalue(),
        media_type="audio/wav",
        headers={
            "Content-Disposition": 'attachment; filename="normalized.wav"',
            "X-Violinsense-Gain": f"{gain:.6f}",
            "X-Violinsense-Peak-In": f"{peak_in:.6f}",
            "X-Violinsense-Peak-Out": f"{peak_out:.6f}",
        },
    )
