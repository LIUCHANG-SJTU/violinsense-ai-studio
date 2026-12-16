"""ViolinSense 钢琴转录适配器 — Transkun(MIT, Yujia-Yan/Transkun)。

工作流 G / Workflow G. 诚实能力契约 / Honest capability contract:

  [证据标签: Locally tested — 真实推理, sbatch job, 2026-12-16]
  - 独立推理环境 ~/venvs/vsomr(隔离 venv, 不动 vsai/vsomni/vsace):
      python 3.12.15(base=miniconda excn-backend)
      + torch 2.11.0+cpu + torchaudio 2.11.0+cpu(CPU 轮子对,
        download.pytorch.org/whl/cpu; torchaudio 为 MelSpectrum 前端所必需)
      + moduleconf + ncls + pydub + pretty_midi + soxr + mir_eval + scipy
      + numpy + soundfile + imageio-ffmpeg
  - 权重: <src>/transkun/pretrained/2.0.pt(56,408,978 B)+ 2.0.conf 均在;
    torch.load 兼容性: 探针 job 51468893(torch 2.15.0)载入 OK, 最终推理环境
    torch 2.11.0+cpu 经完整真实推理再次验证(checkpoint 仅含 state_dict)
  - ffmpeg + ffprobe = conda-forge ffmpeg 包(~/miniconda3/envs/ffmpegrt), 两
    二进制符号链入 ~/venvs/vsomr/bin/ — pydub 解码(mpeg)与 mediainfo(ffprobe)
    均经 PATH 使用。注: imageio-ffmpeg 只带 ffmpeg 无 ffprobe, 首次真实推理
    实测 No such file 'ffprobe' → 换 conda-forge 全量发行(诚实修正)
  - 真实推理管线: 合成 C4-E4-G4 琶音 WAV(44100 Hz, soundfile)→ ffmpeg 转 MP3
    → 上游 CLI(pydub from_mp3)→ MIDI; 与 Basic Pitch 同音频对比见
    benchmarks/results/transkun_vs_basicpitch.json
  - 上游 CLI 仅接受 MP3(readAudio 硬编码 pydub.AudioSegment.from_mp3)— WAV
    输入由调用方先行转码, 适配器不改写上游源码

诚实边界 / Honest boundary:
  - Basic Pitch 仍是仓库默认通用转录引擎(本适配器只是可选专业钢琴引擎)。
  - 适配器不改写上游源码、不伪造识别结果; 调用为隔离子进程(引擎 python 可
    经 VIOLINSENSE_TRANSKUN_PYTHON 指定, 默认 ~/venvs/vsomr/bin/python)。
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
# soxr: 上游 transcribe.py 在输入采样率 ≠ 模型 fs(44100)时才导入 — 属推理
# 条件路径, 故列入推理依赖(44100 Hz 输入可绕过, 但能力契约按完整路径声明)。
# soxr: imported by upstream transcribe.py only when input fs != model fs
# (44100) — a conditional inference path; declared on the inference path.
# mir_eval: ModelTransformer → Evaluation 顶层导入(推理路径 import-time 必需,
# 首次真实推理实测缺它 — ModelModuleNotFound; scipy 为其传递依赖)。
# mir_eval: top-level import via ModelTransformer→Evaluation (import-time
# requirement on the inference path; found by the first real inference run).
# torchaudio: Util.MelSpectrum.__init__ 顶层导入(mel 滤波组前端) — 先前被误标
# 为训练专用, 首次真实推理实测纠正(诚实修正, 证据=benchmark 失败栈)。
# torchaudio: imported by Util.MelSpectrum.__init__ (mel filterbank frontend) —
# previously mis-classified as training-only, corrected by the first real
# inference run (evidence = the benchmark failure traceback).
_INFERENCE_DEPS = ("torch", "moduleconf", "ncls", "pydub", "pretty_midi",
                   "pkg_resources", "soxr", "mir_eval", "torchaudio")
_TRAINING_ONLY_DEPS = ("sox",)
# 权重/配置相对路径(上游 CLI 默认; 2.0.conf 为 moduleconf 格式)
_WEIGHT_REL = Path("transkun") / "pretrained" / "2.0.pt"
_CONF_REL = Path("transkun") / "pretrained" / "2.0.conf"
_ENTRY_REL = Path("transkun") / "transcribe.py"
SRC_ENV = "VIOLINSENSE_TRANSKUN_SRC"
# 引擎解释器: 依赖探测与推理子进程都用它(与调用方解释器解耦)。
# Engine interpreter: both dep probing and the inference subprocess run under
# it, so the adapter stays honest even when the caller (e.g. backend on vsai)
# lacks the transkun deps. Env override first, then bounded candidates.
PYTHON_ENV = "VIOLINSENSE_TRANSKUN_PYTHON"
_ENGINE_PY_CANDIDATES = (
    os.path.expanduser("~/venvs/vsomr/bin/python"),
)
# 有界候选(本集群实际落盘位置, 审计实证; 不做全盘 find)
_SRC_CANDIDATES = (
    os.path.expanduser("~/violinsense/external/extracted/Transkun-main/Transkun-main"),
)
_DEFAULT_TIMEOUT_SEC = 1800
_STDERR_EXCERPT = 2000
# 引擎解释器依赖探测子进程超时(仅 importlib 元探测, 无重模块导入)
# Timeout for the engine-interpreter dep probe (importlib metadata only).
_PROBE_TIMEOUT_SEC = 120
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
    python_path: str | None
    torch_version: str | None
    deps: dict[str, bool]
    training_only_deps: dict[str, bool]
    ffmpeg_present: bool
    ffprobe_present: bool
    available: bool
    missing: list[str] = field(default_factory=list)
    status_reason: str = ""
    install_hint: str = ""
    evidence: str = (
        "real inference OK (slurm job 51473839, 2026-12-16): synthetic C4-E4-G4 "
        "arpeggio WAV(44100Hz) -> ffmpeg MP3 -> upstream CLI -> MIDI parsed by "
        "pretty_midi; engine env = isolated venv vsomr (torch 2.11.0+cpu + "
        "torchaudio 2.11.0+cpu); upstream CPU time 31.8s for 4.3s audio; "
        "note-level F1@50ms vs Basic Pitch on same audio = transkun 0.80 / "
        "basic_pitch 0.86 (benchmarks/results/transkun_vs_basicpitch.json); "
        "weights load-validated on torch 2.15.0 by probe job 51468893"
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


def _engine_python() -> str:
    """解析引擎解释器: env 覆盖 → 有界候选 → 调用方解释器(兜底)。

    Resolve the engine interpreter: env override → bounded candidates → the
    calling interpreter as the final fallback. The engine interpreter is used
    for BOTH the dep probe and the inference subprocess, so capability stays
    honest even when the caller's interpreter lacks transkun deps.
    """
    env_py = os.environ.get(PYTHON_ENV)
    if env_py:
        p = Path(env_py).expanduser()
        if p.is_file():
            return str(p)
    for cand in _ENGINE_PY_CANDIDATES:
        p = Path(cand)
        if p.is_file():
            return str(p)
    return sys.executable


# 引擎解释器依赖探测片段(一次性, 仅 importlib 元探测 — 不导入重模块)。
# One-shot dep probe snippet for the engine interpreter (importlib metadata
# only — no heavy module imports; torch version comes from importlib.metadata).
_PROBE_SNIPPET = (
    "import importlib.util, importlib.metadata as md, json\n"
    "mods = __mods__\n"
    "out = {m: importlib.util.find_spec(m) is not None for m in mods}\n"
    "try:\n"
    "    out['_torch_version'] = md.version('torch')\n"
    "except Exception:\n"
    "    out['_torch_version'] = None\n"
    "print(json.dumps(out))\n"
)


def _probe_deps_remote(engine_py: str) -> tuple[dict[str, bool], str | None, bool, str]:
    """在引擎解释器内做依赖探测(一次性子进程, 结果按调用方依赖名回填)。

    Probe the deps inside the engine interpreter via a one-shot subprocess
    (isolated with -I: no user-site/env leakage). Returns
    (deps_by_caller_name, torch_version, probe_ok, failure_detail).
    probe_ok=False means the probe itself failed (broken engine python) — the
    caller turns that into an explicit missing item rather than guessing, and
    failure_detail carries the rc/stderr excerpt for honest diagnostics.
    """
    mods = ["setuptools" if m == "pkg_resources" else m
            for m in _INFERENCE_DEPS + _TRAINING_ONLY_DEPS]
    snippet = _PROBE_SNIPPET.replace("__mods__", repr(mods))
    detail = ""
    try:
        proc = subprocess.run(
            [engine_py, "-I", "-c", snippet], capture_output=True, text=True,
            timeout=_PROBE_TIMEOUT_SEC, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        detail = f"spawn failed: {type(exc).__name__}: {exc}"
        return {}, None, False, detail
    if proc.returncode != 0:
        detail = (f"rc={proc.returncode} "
                  f"stderr={(proc.stderr or '')[-300:]}")
        return {}, None, False, detail
    import json as _json

    try:
        raw = _json.loads(proc.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        detail = (f"unparseable probe output "
                  f"stdout={(proc.stdout or '')[-200:]} stderr={(proc.stderr or '')[-300:]}")
        return {}, None, False, detail
    deps: dict[str, bool] = {}
    for m in _INFERENCE_DEPS + _TRAINING_ONLY_DEPS:
        key = "setuptools" if m == "pkg_resources" else m
        deps[m] = bool(raw.get(key, False))
    return deps, (raw.get("_torch_version") or None), True, detail


def _torch_version() -> str | None:
    if not _dep_available("torch"):
        return None
    try:
        import torch

        return str(torch.__version__)
    except Exception:
        return None


def _engine_bin_dir(engine_py: str | None) -> Path | None:
    """引擎解释器所在 bin 目录(字面路径, 不 resolve — venv python 是指向共享
    基解释器的符号链, resolve() 会错指到基础 env 的 bin)。

    Literal bin dir of the engine interpreter. Deliberately NOT resolve()d:
    venv pythons are symlinks to a shared base interpreter, and resolving
    would point at the base env's bin instead of the engine venv's bin (where
    a bundled/symlinked ffmpeg lives).
    """
    if not engine_py:
        return None
    return Path(engine_py).expanduser().parent


def _find_ffmpeg(engine_py: str | None = None) -> str | None:
    """定位 ffmpeg: PATH 优先, 其后引擎解释器同目录 venv bin(如 vsomr/bin/ffmpeg)。

    Locate ffmpeg: PATH first, then the engine interpreter's venv bin dir (e.g.
    a bundled/symlinked static binary next to the venv python). pydub needs it
    for MP3 decode on the upstream inference path.
    """
    found = _which("ffmpeg")
    if found:
        return found
    bin_dir = _engine_bin_dir(engine_py)
    if bin_dir:
        cand = bin_dir / "ffmpeg"
        if cand.is_file() and os.access(cand, os.X_OK):
            return str(cand)
    return None


def _find_ffprobe(engine_py: str | None = None) -> str | None:
    """定位 ffprobe(pydub mediainfo 必需 — imageio-ffmpeg 只带 ffmpeg 不带
    ffprobe, 首次真实推理实测; conda-forge ffmpeg 包两者齐备)。

    Locate ffprobe (required by pydub mediainfo — imageio-ffmpeg ships ffmpeg
    only, discovered by the first real inference run; conda-forge ffmpeg has
    both). Same lookup order as _find_ffmpeg.
    """
    found = _which("ffprobe")
    if found:
        return found
    bin_dir = _engine_bin_dir(engine_py)
    if bin_dir:
        cand = bin_dir / "ffprobe"
        if cand.is_file() and os.access(cand, os.X_OK):
            return str(cand)
    return None


def _same_interpreter(engine_py: str) -> bool:
    """判定引擎解释器是否就是调用方解释器(决定进程内探测 or 引擎子进程探测)。

    Decide whether the engine interpreter IS the calling interpreter. Venv
    pythons are symlinks to one shared base interpreter, so binary-path
    resolve() would wrongly equate vsai and vsomr; identity is judged by the
    venv root (sys.prefix) instead — exactly the environment whose
    site-packages the probe should reflect.
    """
    p = Path(engine_py)
    if str(p) == str(sys.executable):
        return True
    return p.resolve().parent.parent == Path(sys.prefix).resolve()


def probe_capability(src: str | Path | None = None) -> TranskunCapability:
    """运行时诚实探测: 源码树/权重/依赖齐备 → available, 否则 BLOCKED + 缺失清单。

    Honest runtime capability probe. Deps are probed inside the ENGINE
    interpreter (VIOLINSENSE_TRANSKUN_PYTHON / ~/venvs/vsomr/bin/python), not
    the caller's — the backend process may run a different venv than the
    transkun engine. When the engine interpreter equals the caller's, the
    probe is in-process (zero subprocess). The torch-load compatibility claim
    is backed by recorded probes (see evidence field); the probe itself does
    NOT reload the 56 MB checkpoint (cheap static checks only).
    """
    source = Path(src).expanduser() if src else _find_source_dir()
    entry = bool(source and (source / _ENTRY_REL).is_file())
    weight = source / _WEIGHT_REL if source else None
    conf = source / _CONF_REL if source else None
    weight_present = bool(weight and weight.is_file())
    conf_present = bool(conf and conf.is_file())
    weight_bytes = weight.stat().st_size if weight_present else None

    engine_py = _engine_python()
    same_interpreter = _same_interpreter(engine_py)
    probe_ok = True
    probe_detail = ""
    if same_interpreter:
        deps = {m: _dep_available(m) for m in _INFERENCE_DEPS}
        train_deps = {m: _dep_available(m) for m in _TRAINING_ONLY_DEPS}
        torch_version = _torch_version()
    else:
        deps, torch_version, probe_ok, probe_detail = _probe_deps_remote(engine_py)
        train_deps = {m: deps.get(m, False) for m in _TRAINING_ONLY_DEPS}
        deps = {m: deps.get(m, False) for m in _INFERENCE_DEPS}
    ffmpeg_present = _find_ffmpeg(engine_py) is not None
    ffprobe_present = _find_ffprobe(engine_py) is not None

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
    elif not ffprobe_present:
        missing.append("ffprobe binary not found (pydub mediainfo probes it; "
                       "imageio-ffmpeg ships ffmpeg only — use a full ffmpeg "
                       "distribution, e.g. conda-forge ffmpeg)")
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
    if not deps["soxr"]:
        missing.append("python package 'soxr' not installed (resample when input "
                       "fs != model fs 44100)")
    if not deps["mir_eval"]:
        missing.append("python package 'mir_eval' not installed (imported by "
                       "ModelTransformer -> Evaluation on the inference path)")
    if not deps["torchaudio"]:
        missing.append("python package 'torchaudio' not installed (Util.MelSpectrum "
                       "mel filterbank frontend, inference path)")
    if not probe_ok:
        missing.append(
            f"engine interpreter probe failed: {engine_py} could not be probed "
            f"({probe_detail}) — fix env {PYTHON_ENV} or the engine venv"
        )

    available = not missing
    if available:
        reason = (f"ready: source {source}, weight {_WEIGHT_REL}, engine python "
                  f"{engine_py}, all inference deps present")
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
        python_path=engine_py,
        torch_version=torch_version,
        deps=deps,
        training_only_deps=train_deps,
        ffmpeg_present=ffmpeg_present,
        ffprobe_present=ffprobe_present,
        available=available,
        missing=missing,
        status_reason=reason,
        install_hint=(
            "pip install torch==2.11.0+cpu torchaudio==2.11.0+cpu moduleconf ncls "
            "pydub pretty_midi soxr mir_eval scipy (index "
            "https://download.pytorch.org/whl/cpu for the torch pair) into the "
            f"engine venv (e.g. ~/venvs/vsomr) + put a FULL ffmpeg distribution "
            "(ffmpeg + ffprobe, e.g. conda-forge ffmpeg; imageio-ffmpeg lacks "
            f"ffprobe) on PATH or the venv bin dir; set {PYTHON_ENV} to that "
            "venv's python and VIOLINSENSE_TRANSKUN_SRC if the tree moves. Note: "
            "Basic Pitch remains the default general transcription engine."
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
    --weight ... --conf ... --device <device>` as an isolated subprocess under
    the engine interpreter (capability.python_path, env
    VIOLINSENSE_TRANSKUN_PYTHON, default ~/venvs/vsomr/bin/python) with
    PYTHONPATH pinned to the upstream tree. Input MUST be MP3 (upstream
    readAudio hardcodes pydub AudioSegment.from_mp3; convert WAV via ffmpeg
    upstream of this call). Raises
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
    # 引擎解释器同目录 bin 加入 PATH: pydub 在子进程内经 PATH 找 ffmpeg
    # (venv 自带/符号链的静态二进制), 不要求系统级安装。
    # Put the engine venv bin dir on the subprocess PATH so pydub finds a
    # venv-bundled ffmpeg without a system-wide install.
    engine_bin = str(_engine_bin_dir(cap.python_path) or Path(sys.executable).parent)
    env["PATH"] = engine_bin + os.pathsep + env.get("PATH", "")
    cmd = [cap.python_path or sys.executable, "-m", "transkun.transcribe",
           str(audio), str(out_midi),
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
