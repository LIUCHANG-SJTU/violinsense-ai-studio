"""Local ACE-Step 1.5 music generation preflight & job adapter.

EN: Reads weight path strictly from VIOLINSENSE_ACE_STEP_PATH. Supports honest
preflight checks on SJTU A100 nodes without faking audio generation on CPU-only hosts.
ZH: 通过环境变量 VIOLINSENSE_ACE_STEP_PATH 读取本地 ACE-Step 1.5 权重路径，
在纯 CPU 主机上如实报告不可用状态，绝不伪造生成音频。
"""
from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Optional


@dataclass
class AceStepPreflight:
    configured: bool
    weights_present: bool
    checkpoint_files: int
    gpu_ready: bool
    status: str  # ready | unavailable
    detail: str
    path_env: str = "VIOLINSENSE_ACE_STEP_PATH"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class AceStepAdapter:
    """Adapter for self-hosted ACE-Step 1.5 conditional music generation."""

    def __init__(self, model_path: Optional[str] = None) -> None:
        raw = model_path if model_path is not None else os.environ.get("VIOLINSENSE_ACE_STEP_PATH", "")
        self.model_path = Path(raw).expanduser() if raw.strip() else None

    def preflight(self) -> AceStepPreflight:
        if not self.model_path:
            return AceStepPreflight(
                configured=False,
                weights_present=False,
                checkpoint_files=0,
                gpu_ready=False,
                status="unavailable",
                detail="Set VIOLINSENSE_ACE_STEP_PATH to the local ACE-Step 1.5 weights directory.",
            )
        if not self.model_path.exists():
            return AceStepPreflight(
                configured=True,
                weights_present=False,
                checkpoint_files=0,
                gpu_ready=False,
                status="unavailable",
                detail="Configured ACE-Step 1.5 directory does not exist on this host.",
            )
        ckpts = list(self.model_path.rglob("*.safetensors")) + list(self.model_path.rglob("*.pt"))
        weights_ok = len(ckpts) > 0

        gpu_ready = False
        try:
            import torch  # type: ignore

            gpu_ready = bool(torch.cuda.is_available())
        except ImportError:
            gpu_ready = False

        if weights_ok and gpu_ready:
            return AceStepPreflight(
                configured=True,
                weights_present=True,
                checkpoint_files=len(ckpts),
                gpu_ready=True,
                status="ready",
                detail=f"ACE-Step weights verified ({len(ckpts)} files) and CUDA GPU detected.",
            )
        reason = (
            f"Weights found ({len(ckpts)} files) but no CUDA GPU detected on this host."
            if weights_ok
            else "Directory exists, but no *.safetensors or *.pt checkpoints were found."
        )
        return AceStepPreflight(
            configured=True,
            weights_present=weights_ok,
            checkpoint_files=len(ckpts),
            gpu_ready=gpu_ready,
            status="unavailable",
            detail=reason,
        )

    def build_generation_spec(
        self,
        *,
        prompt: str,
        lyrics: str = "",
        bpm: int = 92,
        key: str = "A major",
        duration_sec: int = 30,
        seed: Optional[int] = None,
        mode: str = "backing_track",
    ) -> dict[str, Any]:
        """Normalize request payload for ACE-Step 1.5 GPU worker."""
        return {
            "engine": "ace-step-1.5",
            "mode": mode,
            "prompt": prompt.strip(),
            "lyrics": lyrics.strip(),
            "bpm": max(40, min(220, int(bpm))),
            "key": key,
            "duration_sec": max(5, min(240, int(duration_sec))),
            "seed": seed if seed is not None else 42,
            "preflight": self.preflight().to_dict(),
        }
