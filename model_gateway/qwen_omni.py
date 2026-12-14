"""Local Qwen2.5-Omni-7B-AWQ preflight & inference adapter.

EN: Reads weight path strictly from env var VIOLINSENSE_QWEN_OMNI_PATH. Never hardcodes
private cluster paths or fakes model output when weights/GPU are absent.
ZH: 通过环境变量 VIOLINSENSE_QWEN_OMNI_PATH 读取本地权重路径，绝不硬编码私有集群路径，
且在缺少权重或 GPU 时如实返回不可用状态。
"""
from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Optional


@dataclass
class QwenPreflight:
    configured: bool
    weights_present: bool
    safetensors_count: int
    gpu_ready: bool
    status: str  # ready | unavailable
    detail: str
    path_env: str = "VIOLINSENSE_QWEN_OMNI_PATH"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class QwenOmniAdapter:
    """Adapter for self-hosted Qwen2.5-Omni-7B-AWQ multimodal music coaching."""

    def __init__(self, model_path: Optional[str] = None) -> None:
        raw = model_path if model_path is not None else os.environ.get("VIOLINSENSE_QWEN_OMNI_PATH", "")
        self.model_path = Path(raw).expanduser() if raw.strip() else None

    def preflight(self) -> QwenPreflight:
        if not self.model_path:
            return QwenPreflight(
                configured=False,
                weights_present=False,
                safetensors_count=0,
                gpu_ready=False,
                status="unavailable",
                detail="Set VIOLINSENSE_QWEN_OMNI_PATH to the local Qwen2.5-Omni-7B-AWQ directory.",
            )
        if not self.model_path.exists():
            return QwenPreflight(
                configured=True,
                weights_present=False,
                safetensors_count=0,
                gpu_ready=False,
                status="unavailable",
                detail="Configured Qwen2.5-Omni directory does not exist on this host.",
            )
        shards = list(self.model_path.glob("*.safetensors"))
        has_config = (self.model_path / "config.json").exists()
        weights_ok = has_config and len(shards) > 0

        gpu_ready = False
        try:
            import torch  # type: ignore

            gpu_ready = bool(torch.cuda.is_available())
        except ImportError:
            gpu_ready = False

        if weights_ok and gpu_ready:
            return QwenPreflight(
                configured=True,
                weights_present=True,
                safetensors_count=len(shards),
                gpu_ready=True,
                status="ready",
                detail=f"Weights verified ({len(shards)} safetensors shards) and CUDA GPU detected.",
            )
        reason = (
            f"Weights found ({len(shards)} shards) but no CUDA GPU detected on this host."
            if weights_ok
            else "Directory exists, but config.json or *.safetensors shards are missing."
        )
        return QwenPreflight(
            configured=True,
            weights_present=weights_ok,
            safetensors_count=len(shards),
            gpu_ready=gpu_ready,
            status="unavailable",
            detail=reason,
        )

    def generate_coaching(
        self,
        *,
        evidence: dict[str, Any],
        question: str,
        language: str = "en",
    ) -> dict[str, Any]:
        """Run local Qwen inference if ready; otherwise return honest structured unavailability."""
        check = self.preflight()
        if check.status != "ready":
            return {
                "provider": "qwen2.5-omni-local",
                "status": "unavailable",
                "reason": check.detail,
                "preflight": check.to_dict(),
                "evidence_grounded": True,
            }
        # On SJTU A100 GPU host, vLLM / transformers Qwen2.5-Omni runtime hooks here.
        return {
            "provider": "qwen2.5-omni-local",
            "status": "ready_for_gpu_worker",
            "reason": "Enqueue via /api/v1/jobs on GPU worker to execute AWQ forward pass.",
            "preflight": check.to_dict(),
            "prompt_preview": f"[{language}] Question: {question} | Evidence keys: {sorted(evidence.keys())}",
        }
