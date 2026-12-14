"""Local filesystem storage for uploads and analysis results (V0.2).

Layout under ``VIOLINSENSE_DATA_DIR``:
  audio/<YYYYMM>/<uuid>.<ext>      raw uploaded audio
  analyses/<uuid>.json             analysis result JSON

Object storage (S3) can replace this later without changing the API.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .. import config


def _ensure() -> None:
    config.ensure_dirs()


def content_sha256(data: bytes) -> str:
    """音频内容指纹 — 幂等键与内容寻址存储的稳定标识(与上传次数无关)。"""
    import hashlib

    return hashlib.sha256(data).hexdigest()


def save_upload(data: bytes, ext: str) -> Path:
    """内容寻址存储(P0-§三 修复): 同一音频内容 → 同一文件名(sha256 前缀),
    使任务 payload 跨重试稳定, 幂等键冲突检查不再被随机路径破坏;
    也天然消除重复音频文件的 inode 堆积。"""
    _ensure()
    month = datetime.now(timezone.utc).strftime("%Y%m")
    sha = content_sha256(data)
    dest = config.AUDIO_DIR / month / f"{sha[:24]}.{ext.lstrip('.')}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists():          # 同内容已存在 → 复用(零重复 inode)
        dest.write_bytes(data)
    return dest


def new_analysis_id() -> str:
    return uuid.uuid4().hex[:16]


def save_analysis(analysis_id: str, payload: dict) -> str:
    _ensure()
    dest = config.ANALYSES_DIR / f"{analysis_id}.json"
    dest.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return analysis_id


def load_analysis(analysis_id: str) -> dict | None:
    """Only accept hex ids — prevents path traversal."""
    if not (analysis_id.isalnum() and analysis_id.isascii()):
        return None
    dest = config.ANALYSES_DIR / f"{analysis_id}.json"
    if not dest.is_file():
        return None
    return json.loads(dest.read_text(encoding="utf-8"))
