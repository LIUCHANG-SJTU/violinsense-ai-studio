"""Shared fixtures: repo import path + synthetic audio with known ground truth."""
from __future__ import annotations

import io
import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

SR = 22050


def _write_wav(y: np.ndarray, sr: int = SR) -> bytes:
    buf = io.BytesIO()
    sf.write(buf, y, sr, subtype="FLOAT", format="WAV")
    return buf.getvalue()


@pytest.fixture(scope="session")
def sine_440_wav() -> bytes:
    t = np.linspace(0.0, 3.0, SR * 3, endpoint=False)
    return _write_wav((0.2 * np.sin(2 * np.pi * 440.0 * t)).astype(np.float32))


@pytest.fixture(scope="session")
def sine_443_wav() -> bytes:
    t = np.linspace(0.0, 3.0, SR * 3, endpoint=False)
    return _write_wav((0.2 * np.sin(2 * np.pi * 443.0 * t)).astype(np.float32))


@pytest.fixture(scope="session")
def vibrato_440_wav() -> bytes:
    """A4 with ±25 cents vibrato at 5.5 Hz — expressive, not out of tune."""
    t = np.linspace(0.0, 4.0, SR * 4, endpoint=False)
    inst_cents = 25.0 * np.sin(2 * np.pi * 5.5 * t)
    inst_hz = 440.0 * 2.0 ** (inst_cents / 1200.0)
    phase = 2 * np.pi * np.cumsum(inst_hz) / SR
    return _write_wav((0.2 * np.sin(phase)).astype(np.float32))


@pytest.fixture(scope="session")
def silence_wav() -> bytes:
    return _write_wav(np.zeros(SR * 2, dtype=np.float32))


@pytest.fixture()
def client():
    from fastapi.testclient import TestClient

    from backend.app.main import app

    return TestClient(app)
