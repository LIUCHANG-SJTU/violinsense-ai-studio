"""OMR(乐谱识别)API 路由 — 工作流 G / Workflow G。

POST /api/v1/omr/recognize     上传 PDF/PNG/JPG(≤30MB)→ 能力检测 →
                               识别结果(MusicIR + MusicXML)或 BLOCKED JSON
GET  /api/v1/omr/capability    引擎能力状态矩阵(Audiveris OMR + Transkun 钢琴
                               转录), 供 UI/集成方诚实展示

挂载约定 / Mounting contract:
  - 本路由**不**在 main.py 挂载 — 集成者统一执行
    `app.include_router(omr.router, prefix=config.API_PREFIX)`(与其它路由一致)。
    测试用独立 FastAPI app include_router 自验(见 backend/tests/test_omr.py)。
  - 路由内常量自包含(OMR 上传上限独立于 config.MAX_UPLOAD_BYTES), 零公共文件改动。

诚实契约 / Honest contract:
  - 能力检测不可用 → 200 + status="blocked"(端点本身健康, 引擎缺资产),
    携带结构化缺失清单与安装指引; 绝不伪造识别结果。
  - 引擎就绪但执行失败 → 502 + status="engine_failed" + stderr 摘录(截断)。
  - Basic Pitch 仍是默认通用转录引擎(音频域); OMR 是独立能力轴。
  - 上传内容魔数嗅探(不信任扩展名), 服务器路径不出网(公开白名单纪律)。
"""
from __future__ import annotations

import hashlib
import os
from dataclasses import asdict
from typing import Literal

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from engines.omr.audiveris_adapter import (
    AudiverisCapability,
    AudiverisEngineError,
    probe_capability as _probe_audiveris,
    recognize as _audiveris_recognize,
)
from engines.transcribe.transkun_adapter import capability_as_dict as _transkun_capability_dict

from .. import config

router = APIRouter(prefix="/omr", tags=["omr"])   # API_PREFIX 由集成者补 /api/v1


def _audiveris_capability_dict() -> dict:
    """能力字典统一出口: 单一探测点(测试经 _probe_audiveris 打桩)。

    Single probe exit point: both endpoints build their payload through this
    wrapper so tests can stub one reference (omr_api._probe_audiveris).
    """
    return asdict(_probe_audiveris())


# 任务契约: 上传 ≤30MB(独立于音频域 50MB 上限; env 可调, 零强制 env — 默认即可用)
# Task contract: 30 MB OMR upload cap (independent from the audio-domain 50 MB).
OMR_MAX_UPLOAD_BYTES = int(
    os.environ.get("VIOLINSENSE_OMR_MAX_UPLOAD_MB", "30")
) * 1024 * 1024

# 白名单 + 魔数嗅探(顺序即前缀匹配; 不信任客户端扩展名)
_ALLOWED_EXTS = {"pdf", "png", "jpg", "jpeg"}
_MAGIC = (  # 真实格式嗅探(前 12 字节)
    (b"%PDF-", "pdf"),
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"\xff\xd8\xff", "jpg"),   # JPEG SOI
)
# 报错用 stderr 摘录上限(诊断上下文, 不外泄全量日志)
_STDERR_EXCERPT = 1200


def _validate_upload(data: bytes, filename: str | None) -> str:
    """扩展名 + 魔数 + 非空校验; 返回规范扩展名。返回前抛 4xx。

    Extension + magic-byte + non-empty validation; raises 4xx on violation.
    Returns the normalized extension.
    """
    from pathlib import PurePosixPath

    if filename:
        # 路径穿越拒绝: 分隔符与 .. 一律 422(与 audiotools 同纪律)
        # Reject path traversal separators and dotdot outright.
        name = filename.replace("\\", "/")
        if ".." in name or name.startswith("/") or PurePosixPath(name).is_absolute() \
                or len(PurePosixPath(name).parts) > 1:
            raise HTTPException(status_code=422, detail="filename must be a bare name (no path separators)")
    ext = (filename or "").rsplit(".", 1)[-1].lower() if filename and "." in filename else ""
    if ext not in _ALLOWED_EXTS:
        raise HTTPException(
            status_code=415,
            detail=f"extension .{ext or '(none)'} not allowed; allowed: {sorted(_ALLOWED_EXTS)}",
        )
    if len(data) == 0:
        raise HTTPException(status_code=422, detail="empty upload")
    if not any(data.startswith(m) for m, _e in _MAGIC):
        raise HTTPException(
            status_code=415,
            detail="file content does not look like PDF/PNG/JPG (magic-byte check)",
        )
    return ext


@router.get("/capability")
def omr_capability() -> dict:
    """能力状态矩阵: OMR(Audiveris)+ 钢琴转录(Transkun), 结构化缺失清单。

    Capability status matrix for both adapters — honest BLOCKED payloads with
    explicit missing-asset lists when assets are absent.
    """
    return {
        "omr": _audiveris_capability_dict(),
        "piano_transcription": _transkun_capability_dict(),
        "default_transcription_engine": "basic_pitch",
        "honest_notice": (
            "Capability is probed at request time on this node; blocked engines "
            "never fabricate results. Basic Pitch remains the default general "
            "audio-transcription engine."
        ),
    }


@router.post("/recognize")
def omr_recognize(
    file: UploadFile = File(...),
    engine: Literal["auto", "audiveris"] = Form(default="auto"),
) -> dict:
    """上传乐谱 → 能力检测 → 识别结果或 BLOCKED JSON。

    Upload sheet music; probe capability; run recognition when ready,
    otherwise return an honest BLOCKED JSON (200) with the structured missing
    list — the endpoint is healthy, the engine lacks assets on this node.

    校验 / Validation: 415 扩展名/魔数不符; 413 超限; 422 空文件/路径穿越文件名;
    非法 engine 由 Literal 契约自动 422(FastAPI 语义, 无手工死代码)。
    """
    # 大小上限: 读 MAX+1 即断流, 防内存放大(与 /transcribe 同纪律)
    # Read cap+1 then abort to bound memory amplification.
    data = file.file.read(OMR_MAX_UPLOAD_BYTES + 1)
    ext = _validate_upload(data, file.filename)
    if len(data) > OMR_MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"upload larger than {OMR_MAX_UPLOAD_BYTES // (1024 * 1024)} MB",
        )

    # 单次探测, 复用同一份能力字典(不重复跑 java -version 子进程)
    # Probe once; reuse the same capability dict (no repeated java probes).
    cap: AudiverisCapability = _probe_audiveris()
    cap_dict = asdict(cap)
    if not cap.available:
        # 诚实 BLOCKED: 端点健康, 引擎缺资产 — 结构化缺失清单 + 安装指引
        # Honest BLOCKED: endpoint healthy, engine lacks assets.
        return {
            "status": "blocked",
            "engine": cap_dict,
            "notice": (
                "OMR engine unavailable on this node; no recognition was attempted "
                "and no result is fabricated. Install the missing assets listed in "
                "engine.missing, then retry."
            ),
        }

    # 受控目录落盘: DATA_DIR/omr/uploads(内容寻址, 同内容零重复 inode)
    # Controlled-dir content-addressed storage (no duplicate inodes for same content).
    sha = hashlib.sha256(data).hexdigest()
    upload_dir = (config.DATA_DIR / "omr" / "uploads").resolve()
    upload_dir.mkdir(parents=True, exist_ok=True)
    upload_path = upload_dir / f"{sha[:24]}.{ext}"
    if not upload_path.exists():
        upload_path.write_bytes(data)

    work_dir = (config.DATA_DIR / "omr" / "work" / sha[:16]).resolve()
    try:
        result = _audiveris_recognize(upload_path, work_dir)
    except AudiverisEngineError as exc:
        # 引擎就绪但执行失败 — 显式 502 + 截断 stderr, 不静默吞掉
        # Engine ran but failed — explicit 502 with truncated stderr.
        raise HTTPException(
            status_code=502,
            detail={
                "status": "engine_failed",
                "message": str(exc),
                "returncode": exc.returncode,
                "stderr_excerpt": exc.stderr_excerpt[:_STDERR_EXCERPT],
            },
        ) from exc

    doc = result.musicir
    return {
        "status": "recognized",
        "engine": cap_dict,
        "duration_sec": result.duration_sec,
        "n_parts": len(doc.get("parts", [])),
        "n_events": sum(len(p.get("events", [])) for p in doc.get("parts", [])),
        # MusicXML 文本随响应返回(UI 可直接渲染/编辑); MusicIR 为校验后的文档
        # MusicXML text returned inline for rendering/editing; MusicIR validated.
        "musicir": doc,
        "musicxml_text": result.musicxml_text,
    }
