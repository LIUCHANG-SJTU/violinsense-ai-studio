"""ViolinSense 钢琴转录适配器 — Transkun(MIT, Yujia-Yan/Transkun)。

工作流 G / Workflow G. 诚实能力契约 / Honest capability contract:

  [证据标签: Locally tested — sbatch 探针 job 51468893, COMPLETED 0:0, 2026-12-16]
  - 权重: <src>/transkun/pretrained/2.0.pt(56,408,978 B)+ 2.0.conf 均在
  - torch 兼容性实测(vsai venv torch 2.15.0+cu132, Python 3.12):
      torch.load(2.0.pt, map_location="cpu") 默认 weights_only 与显式 False
      均成功 → checkpoint 仅含 `state_dict` — 权重本身可加载 ✔
  - 阻塞项(缺失清单, 探针实测 importlib):
      moduleconf ✗(transcribe.py 顶层导入, 解析 2.0.conf 模型配置)
      ncls       ✗(推理后处理 Data.py createIndexEvents→all_overlaps_both)
      pydub      ✗(上游 CLI readAudio 仅支持 mp3 解码; 且本节点无 ffmpeg/sox)
    sox / torchaudio 仅训练路径需要, 不在推理路径(如实区分)
  - ⇒ 当前 Capability = BLOCKED; 上游 CLI 为 mp3 输入(readAudio 硬编码
    pydub.AudioSegment.from_mp3), WAV 不被上游 CLI 接受 — 如实记录
  - ⇒ 要完全可用: `pip install moduleconf ncls pydub` + 安装 ffmpeg/libav
    (mp3 解码后端); 或提供 WAV 输入改写上游 readAudio(需上游补丁, 超出适配层)

诚实边界 / Honest boundary:
  - Basic Pitch 仍是仓库默认通用转录引擎(本适配器只是可选专业钢琴引擎)。
  - 适配器不改写上游源码、不伪造识别结果; 调用为隔离子进程(同 venv python)。
"""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

ENGINE_ID = "transkun"
DISPLAY_NAME = "Transkun Piano AMT"
# 依赖清单分两类: 推理路径必需 vs 仅训练需要(诚实区分, 缺失清单只列前者)
# Two dep classes: required on the inference path vs training-only.
_INFERENCE_DEPS = ("torch", "moduleconf", "ncls", "pydub", "pretty_midi",
                   "pkg_resources")
_TRAINING_ONLY_DEPS = ("sox", "torchaudio")
# 权重/配置相对路径(上游 CLI 默认; 2.0.conf 为 moduleconf 格式)
_WEIGHT_REL = Path("transkun") / "pretrained" / "2.0.pt"
_CONF_REL = Path("transkun") / "pretrained" / "2.0.conf"
_ENTRY_REL = Path("transkun") / "transcribe.py"
SRC_ENV = "VIOLINSENSE_TRANSKUN_SRC"
# 有界候选(本集群实际落盘位置, 审计实证; 不做全盘 find)
_SRC_CANDIDATES = (
    os.path.expanduser("~/violinsense/external/extracted/Transkun-main/Transkun-main"),
)
_DEFAULT_TIMEOUT_SEC = 1800
_STDERR_EXCERPT = 2000
# 可替换的 which 间接层(测试桩化用; 生产即 shutil.which)
# Indirection for stubbing in tests; production equals shutil.which.
_which = shutil.which


class TranskunUnavailableError(RuntimeError):
    """能力缺失(结构化)异常。Raised when the capability gate fails."""

    def __init__(self, capability: "TranskunCapability") -> None:
        super().__init__(
            f"Transkun unavailable: {capability.status_reason} "
            f"missing={capability.missing} install_hint={capability.install_hint}"
        )
        self.capability = capability


class TranskunEngineError(RuntimeError):
    """引擎已就绪但推理执行失败(非能力缺失)。Engine ran but failed."""

    def __init__(self, message: str, *, returncode: int | None = None,
                 stderr_excerpt: str = "") -> None:
        super().__init__(message)
        self.returncode = returncode
        self.stderr_excerpt = stderr_excerpt


@dataclass
class TranskunCapability:
    """结构化能力状态(可 JSON 化)。Structured, JSON-safe capability state."""

    engine_id: str
    display_name: str
    category: str
    license: str
    hardware: str
    source_dir: str | None
    entry_present: bool
    weight_path: str | None
    weight_present: bool
    weight_bytes: int | None
    conf_path: str | None
    conf_present: bool
    torch_version: str | None
    deps: dict[str, bool]
    training_only_deps: dict[str, bool]
    ffmpeg_present: bool
    available: bool
    missing: list[str] = field(default_factory=list)
    status_reason: str = ""
    install_hint: str = ""
    evidence: str = (
        "runtime probe + one-shot load probe (sbatch job 51468893, 2026-12-16: "
        "2.0.pt loads OK on torch 2.15.0, checkpoint contains state_dict only)"
    )


@dataclass
class TranskunResult:
    """单次推理结果: MIDI 文件路径 + 运行元数据。One inference run result."""

    midi_path: str
    device: str
    duration_sec: float
    returncode: int


def _dep_available(module: str) -> bool:
    """依赖可用性(importlib 元探测, 不真正导入重模块)。

    Dependency probe via importlib metadata (no heavy import side effects).
    `pkg_resources` maps to the setuptools distribution.
    """
    if module == "pkg_resources":
        module = "setuptools"
    return importlib.util.find_spec(module) is not None


def _find_source_dir() -> Path | None:
    """定位上游源码树: 环境变量优先, 其后有界候选。Env override → bounded candidates."""
    env_src = os.environ.get(SRC_ENV)
    if env_src:
        p = Path(env_src).expanduser()
        return p if p.is_dir() else None
    for cand in _SRC_CANDIDATES:
        if (cand / _ENTRY_REL).is_file():
            return cand
    return None


def _torch_version() -> str | None:
    if not _dep_available("torch"):
        return None
    try:
        import torch

        return str(torch.__version__)
    except Exception:
        return None


def probe_capability(src: str | Path | None = None) -> TranskunCapability:
    """运行时诚实探测: 源码树/权重/依赖齐备 → available, 否则 BLOCKED + 缺失清单。

    Honest runtime capability probe. The torch-load compatibility claim is
    backed by the recorded one-shot probe (see evidence field); the probe
    itself does NOT reload the 56 MB checkpoint (cheap static checks only).
    """
    source = Path(src).expanduser() if src else _find_source_dir()
    entry = bool(source and (source / _ENTRY_REL).is_file())
    weight = source / _WEIGHT_REL if source else None
    conf = source / _CONF_REL if source else None
    weight_present = bool(weight and weight.is_file())
    conf_present = bool(conf and conf.is_file())
    weight_bytes = weight.stat().st_size if weight_present else None

    deps = {m: _dep_available(m) for m in _INFERENCE_DEPS}
    train_deps = {m: _dep_available(m) for m in _TRAINING_ONLY_DEPS}
    ffmpeg_present = _which("ffmpeg") is not None

    missing: list[str] = []
    if source is None:
        missing.append(
            f"Transkun source tree not found (set env {SRC_ENV} to the upstream "
            "checkout containing transkun/transcribe.py)"
        )
    else:
        if not entry:
            missing.append(
                "upstream entry transkun/transcribe.py missing under the configured "
                f"source tree (check env {SRC_ENV})"
            )
        if not weight_present:
            missing.append(f"pretrained weight missing: {_WEIGHT_REL}")
        if not conf_present:
            missing.append(f"model conf missing: {_CONF_REL} (moduleconf format)")
    # mp3 解码链: pydub 包 + ffmpeg 后端二进制, 缺一不可(上游 readAudio 限制)
    if not deps["pydub"]:
        missing.append(
            "python package 'pydub' not installed (upstream CLI decodes MP3 via "
            "pydub; WAV input is NOT accepted by upstream readAudio)"
        )
    elif not ffmpeg_present:
        missing.append("ffmpeg/libav backend binary not found (required by pydub mp3 decode)")
    for dep, why in (
        ("moduleconf", "parses pretrained/2.0.conf model config (top-level import in transcribe.py)"),
        ("ncls", "inference post-processing note overlap indexing (Data.py createIndexEvents)"),
    ):
        if not deps[dep]:
            missing.append(f"python package '{dep}' not installed ({why})")
    if not deps["torch"]:
        missing.append("python package 'torch' not installed (inference runtime)")
    if not deps["pretty_midi"]:
        missing.append("python package 'pretty_midi' not installed (MIDI export)")
    if not deps["pkg_resources"]:
        missing.append("setuptools (pkg_resources) missing — upstream CLI uses it for "
                       "default weight/conf resource paths")

    available = not missing
    if available:
        reason = f"ready: source {source}, weight {_WEIGHT_REL}, all inference deps present"
    else:
        reason = f"BLOCKED: {len(missing)} missing asset(s)/dependency(ies) for piano transcription"
    return TranskunCapability(
        engine_id=ENGINE_ID,
        display_name=DISPLAY_NAME,
        category="transcription (piano)",
        license="MIT",
        hardware="GPU recommended (CPU supported via --device cpu, upstream default)",
        source_dir=str(source) if source else None,
        entry_present=entry,
        weight_path=str(weight) if weight else None,
        weight_present=weight_present,
        weight_bytes=weight_bytes,
        conf_path=str(conf) if conf else None,
        conf_present=conf_present,
        torch_version=_torch_version(),
        deps=deps,
        training_only_deps=train_deps,
        ffmpeg_present=ffmpeg_present,
        available=available,
        missing=missing,
        status_reason=reason,
        install_hint=(
            "pip install moduleconf ncls pydub + install ffmpeg (mp3 decode backend); "
            "then set VIOLINSENSE_TRANSKUN_SRC if the tree moves. Note: Basic Pitch "
            "remains the default general transcription engine."
        ),
    )


def capability_as_dict() -> dict:
    """JSON 安全能力字典。JSON-safe capability dict."""
    return asdict(probe_capability())


def transcribe_to_midi(audio_path: str | Path, out_midi_path: str | Path,
                       device: str = "cpu", timeout_sec: int = _DEFAULT_TIMEOUT_SEC,
                       src: str | Path | None = None) -> TranskunResult:
    """调用上游 CLI(隔离子进程)完成钢琴转录。

    Invoke the upstream CLI `python -m transkun.transcribe <audio> <out>
    --weight ... --conf ... --device <device>` as an isolated subprocess with
    PYTHONPATH pinned to the upstream tree. Input MUST be MP3 (upstream
    readAudio hardcodes pydub AudioSegment.from_mp3). Raises
    TranskunUnavailableError (capability gate) or TranskunEngineError (run
    failure) — never fabricates a MIDI.

    参数 / Parameters:
        audio_path: 输入 mp3(上游限制)
        out_midi_path: 输出 MIDI 路径(受控目录)
        device: "cpu"(默认, 上游默认)或 "cuda"
        timeout_sec: 子进程总超时(默认 1800s)
    """
    cap = probe_capability(src=src)
    if not cap.available:
        raise TranskunUnavailableError(cap)

    source = Path(cap.source_dir).resolve()
    audio = Path(audio_path).resolve()
    out_midi = Path(out_midi_path).resolve()
    if not audio.is_file():
        raise TranskunEngineError(f"input audio not found: {audio}")
    if audio.suffix.lower() != ".mp3":
        raise TranskunEngineError(
            f"upstream CLI reads MP3 only (readAudio → pydub from_mp3); got .{audio.suffix}"
        )
    out_midi.parent.mkdir(parents=True, exist_ok=True)

    env = dict(os.environ)
    env["PYTHONPATH"] = str(source) + (os.pathsep + env["PYTHONPATH"]
                                       if env.get("PYTHONPATH") else "")
    cmd = [sys.executable, "-m", "transkun.transcribe", str(audio), str(out_midi),
           "--weight", cap.weight_path, "--conf", cap.conf_path,
           "--device", device]
    t0 = time.monotonic()
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=timeout_sec, check=False,
                              cwd=str(source), env=env)
    except subprocess.TimeoutExpired as exc:
        raise TranskunEngineError(
            f"Transkun timed out after {timeout_sec}s", returncode=None,
            stderr_excerpt=(exc.stderr or "")[:_STDERR_EXCERPT],
        ) from exc
    duration = time.monotonic() - t0
    if proc.returncode != 0:
        raise TranskunEngineError(
            f"Transkun exited {proc.returncode}; see stderr excerpt",
            returncode=proc.returncode,
            stderr_excerpt=(proc.stderr or "")[-_STDERR_EXCERPT:],
        )
    if not out_midi.is_file():
        raise TranskunEngineError(
            "Transkun reported success but no MIDI file was produced "
            "(honest failure, no fabricated output)",
            returncode=proc.returncode,
            stderr_excerpt=(proc.stderr or "")[-_STDERR_EXCERPT:],
        )
    return TranskunResult(
        midi_path=str(out_midi), device=device,
        duration_sec=round(duration, 3), returncode=proc.returncode,
    )
