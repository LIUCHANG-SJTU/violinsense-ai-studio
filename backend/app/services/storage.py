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


def save_upload(data: bytes, ext: str) -> Path:
    _ensure()
    month = datetime.now(timezone.utc).strftime("%Y%m")
    dest = config.AUDIO_DIR / month / f"{uuid.uuid4().hex}.{ext.lstrip('.')}"
    dest.parent.mkdir(parents=True, exist_ok=True)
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
