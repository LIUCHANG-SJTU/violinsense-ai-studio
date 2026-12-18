"""ACE-Step capability detection — the single authoritative probe (V1.0-K).

EN: One honest three-state taxonomy shared by the musicgen API router and the
GPU worker, so the UI and the queue can never disagree about readiness:
  - available:   weights configured + checkpoints found + CUDA usable +
                 inference interpreter ready → the worker can genuinely run
                 ACE-Step 1.5 inference;
  - pending:     configured (VIOLINSENSE_ACE_STEP_PATH set) but prerequisites
                 are incomplete (weights not staged yet / no CUDA on this host /
                 no prepared interpreter) — jobs queue honestly until the Slurm
                 GPU worker is provisioned; nothing is fabricated meanwhile;
  - unavailable: not configured at all — generation cannot run here until an
                 operator sets the environment variables.

ZH: ACE-Step 能力探测的唯一权威实现，由 musicgen 路由与 GPU Worker 共用，
保证前端与队列对"就绪状态"的说法永远一致：
  - available:   权重已配置且校验通过 + CUDA 可用 + 推理解释器就绪 → 可真实推理；
  - pending:     已配置但前提未齐（权重未就位 / 本机无 CUDA / 解释器未准备）——
                 任务诚实排队等待 Slurm GPU Worker，期间绝不伪造音频；
  - unavailable: 完全未配置——设置环境变量之前无法在本机运行生成。

权重探测复用 model_gateway.ace_step.AceStepAdapter（一份实现，不重复硬编码路径
逻辑）。CUDA / 解释器探测抽成模块级函数，测试可在无 GPU 主机上注入确定性状态。
Weights probing reuses model_gateway.ace_step.AceStepAdapter (one implementation,
no re-hardcoded path logic). CUDA / interpreter probes are module-level functions
so tests can inject deterministic states without a real GPU.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, List

from model_gateway.ace_step import AceStepAdapter

# 环境变量契约(不硬编码私有路径 — AGENTS.md 规则 3):
#   VIOLINSENSE_ACE_STEP_PATH     本地 ACE-Step 1.5 权重目录(AceStepAdapter 读取)
#   VIOLINSENSE_ACE_STEP_PYTHON   预装好 vsace 依赖的解释器(如 venv 里的 python);
#                                 未设置时回退探测当前解释器能否导入 torch。
# Env-var contract (no private paths hardcoded — AGENTS.md rule 3):
#   VIOLINSENSE_ACE_STEP_PATH     local ACE-Step 1.5 weights dir (read by adapter)
#   VIOLINSENSE_ACE_STEP_PYTHON   interpreter with the vsace dependency set;
#                                 unset → probe whether the current interpreter
#                                 can import torch instead.
PATH_ENV = "VIOLINSENSE_ACE_STEP_PATH"
INTERPRETER_ENV = "VIOLINSENSE_ACE_STEP_PYTHON"

CAPABILITY_AVAILABLE = "available"
CAPABILITY_PENDING = "pending"
CAPABILITY_UNAVAILABLE = "unavailable"


def _cuda_available() -> bool:
    """CUDA probe (host-dependent; monkeypatchable in tests).

    CUDA 探测(依赖主机; 测试可 monkeypatch 注入确定性结果)。
    """
    try:
        import torch  # type: ignore
    except Exception:  # ImportError or broken install — both mean "no CUDA here"
        return False
    try:
        return bool(torch.cuda.is_available())
    except Exception:
        return False


def _ace_interpreter_ready() -> bool:
    """Inference-interpreter probe: dedicated venv python if configured, else torch import.

    推理解释器探测: 配置了专用解释器则校验存在且可执行, 否则回退探测当前
    解释器能否导入 torch(vsace 依赖集的核心)。
    """
    raw = os.environ.get(INTERPRETER_ENV, "").strip()
    if raw:
        path = Path(raw).expanduser()
        return path.is_file() and os.access(path, os.X_OK)
    try:
        import torch  # noqa: F401
    except Exception:
        return False
    return True


@dataclass
class AceCapability:
    """Structured, serializable readiness report / 结构化可序列化的就绪报告。"""

    capability: str  # available | pending | unavailable
    configured: bool
    weights_present: bool
    checkpoint_files: int
    gpu_ready: bool
    interpreter_ready: bool
    detail: str
    missing: List[str] = field(default_factory=list)
    path_env: str = PATH_ENV
    interpreter_env: str = INTERPRETER_ENV
    checked_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "capability": self.capability,
            "configured": self.configured,
            "weights_present": self.weights_present,
            "checkpoint_files": self.checkpoint_files,
            "gpu_ready": self.gpu_ready,
            "interpreter_ready": self.interpreter_ready,
            "detail": self.detail,
            "missing": list(self.missing),
            "path_env": self.path_env,
            "interpreter_env": self.interpreter_env,
            "checked_at": self.checked_at,
        }


def detect_capability(device: str | None = None) -> AceCapability:
    """Probe ACE-Step readiness honestly; never guess or overstate.

    如实探测 ACE-Step 就绪状态, 绝不猜测或夸大。判定矩阵:
      未配置 PATH_ENV            → unavailable(缺 configuration)
      已配置 + 权重/解释器齐全    → available
      已配置但缺任一前提         → pending(missing 明确列出缺什么)

    R6.5 设备感知(PI Task 1): device="cpu" 时 cuda 不再是必要前提 —
    ACE-Step CPU 路径已经六轮真实生成验证(rtf 3.15-5.30, jobs
    51539503/51545490 等), 异步批量生成在 CPU 上是真实可用能力。
    device 缺省仍按 cuda 判定(GPU 作业的诚实闸门)。
    """
    device = (device or os.environ.get("MUSICGEN_DEVICE", "cuda")).lower()
    adapter = AceStepAdapter()  # reads PATH_ENV at construct time
    pf = adapter.preflight()
    gpu_ready = _cuda_available()
    interpreter_ready = _ace_interpreter_ready()

    if not pf.configured:
        return AceCapability(
            capability=CAPABILITY_UNAVAILABLE,
            configured=False,
            weights_present=False,
            checkpoint_files=0,
            gpu_ready=gpu_ready,
            interpreter_ready=interpreter_ready,
            detail=(
                f"{PATH_ENV} is not set on this host; ACE-Step generation is "
                "unavailable until an operator configures it."
            ),
            missing=["configuration"],
        )

    missing: List[str] = []
    if not pf.weights_present or pf.checkpoint_files <= 0:
        missing.append("weights")
    if device != "cpu" and not gpu_ready:
        missing.append("cuda")
    if not interpreter_ready:
        missing.append("interpreter")

    if not missing:
        return AceCapability(
            capability=CAPABILITY_AVAILABLE,
            configured=True,
            weights_present=True,
            checkpoint_files=pf.checkpoint_files,
            gpu_ready=True,
            interpreter_ready=True,
            detail=(
                f"ACE-Step weights verified ({pf.checkpoint_files} checkpoint "
                "files), CUDA available, inference interpreter ready."
            ),
        )

    # 已配置但前提未齐 → pending: 权重可能仍在下载/暂存(如 Slurm 作业排队),
    # 或 API 主机本身无 GPU。任务诚实排队, 状态如实呈现。
    # Configured but prerequisites missing → pending: weights may still be
    # staging (e.g. Slurm job pending) or this API host simply has no GPU.
    # Jobs queue honestly; the state is reported as-is.
    return AceCapability(
        capability=CAPABILITY_PENDING,
        configured=True,
        weights_present=pf.weights_present,
        checkpoint_files=pf.checkpoint_files,
        gpu_ready=gpu_ready,
        interpreter_ready=interpreter_ready,
        detail=(
            "Configured, but prerequisites are missing: "
            + ", ".join(missing)
            + ". Jobs queue until the GPU worker is provisioned."
        ),
        missing=missing,
    )
