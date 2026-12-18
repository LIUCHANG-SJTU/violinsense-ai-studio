"""Qwen2.5-Omni 就绪探测(诚实三态, 与 ace_capability 同约定)。

R6.6 P0: Omni Thinker 音频理解走常驻 CPU worker(反量化 BF16 副本)。
本探测只回答"权重是否在位" — 模型文件齐 → available(任务入队后等待
worker 消费); 不齐 → unavailable(路由返回诚实提示, 绝不入队占位任务)。
不 import torch/transformers — API 进程保持轻量, 探测只看磁盘事实。
EN: honest three-state readiness probe for the Omni CPU worker. Checks
on-disk model facts only (config.json + shards); never imports torch in
the API process.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_DEQUANT_DIR = str(
    Path.home() / "violinsense/incoming/Qwen2.5-Omni-7B-AWQ-dequant-bf16")


@dataclass(frozen=True)
class OmniCapability:
    capability: str  # available | unavailable
    detail: str


def dequant_dir() -> Path:
    """模型目录: 环境变量优先, 与 omni_worker 的默认值保持一致。"""
    return Path(os.environ.get("VIOLINSENSE_OMNI_DEQUANT_DIR",
                               DEFAULT_DEQUANT_DIR))


def detect_capability() -> OmniCapability:
    """磁盘事实探测: config.json + ≥1 个 safetensors 分片。

    EN: model dir must contain config.json and at least one safetensors
    shard — the same facts the worker needs to actually load.
    """
    d = dequant_dir()
    if not d.is_dir():
        return OmniCapability(
            "unavailable",
            f"dequantized model dir not found: {d} "
            "(set VIOLINSENSE_OMNI_DEQUANT_DIR; run scripts/r6_gpu/"
            "dequant_awq_manual.py to produce it)")
    cfg = d / "config.json"
    if not cfg.is_file():
        return OmniCapability(
            "unavailable", f"config.json missing in {d}")
    shards = sorted(d.glob("*.safetensors"))
    if not shards:
        return OmniCapability(
            "unavailable", f"no *.safetensors shards in {d}")
    total_gb = sum(s.stat().st_size for s in shards) / (1024 ** 3)
    return OmniCapability(
        "available",
        f"qwen2.5-omni-7b dequant bf16 ready: {len(shards)} shards, "
        f"{total_gb:.1f} GB, device=cpu (Thinker only; Talker disabled)")
