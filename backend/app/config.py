"""ViolinSense backend configuration (env-driven, local-first)."""
from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "violinsense-backend"
VERSION = "0.4.0"
API_PREFIX = "/api/v1"

REPO_ROOT = Path(__file__).resolve().parents[2]

# All large artifacts live outside the code tree; self-hosters point these anywhere.
DATA_DIR = Path(os.environ.get("VIOLINSENSE_DATA_DIR", REPO_ROOT / "data"))
AUDIO_DIR = DATA_DIR / "audio"
ANALYSES_DIR = DATA_DIR / "analyses"

CORS_ORIGINS = [
    o.strip()
    for o in os.environ.get(
        "VIOLINSENSE_CORS_ORIGINS",
        "http://localhost:3000,http://localhost:5173,http://localhost:4173",
    ).split(",")
    if o.strip()
]

MAX_UPLOAD_BYTES = int(
    os.environ.get("VIOLINSENSE_MAX_UPLOAD_MB", "50")
) * 1024 * 1024

A4_HZ = float(os.environ.get("VIOLINSENSE_A4_HZ", "440"))

TARGET_SR = 22050  # engine sample rate; audio is resampled on ingest


def ensure_dirs() -> None:
    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    ANALYSES_DIR.mkdir(parents=True, exist_ok=True)
