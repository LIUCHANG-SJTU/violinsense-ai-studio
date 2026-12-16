"""Executable Upstream Music Engine Adapters & Capability Probing.

上游专业音乐引擎适配器注册表：
- 诚实检测当前运行环境已安装的引擎（basic-pitch, torchcrepe, transkun, audiveris, matchmaker, fluidsynth, mediapipe）
- 若引擎或系统二进制缺失，明确返回 available=False 与真实安装/测试说明，绝不以假数据冒充成功
"""
from __future__ import annotations

import importlib.util
import shutil
from dataclasses import asdict, dataclass


@dataclass
class AdapterCapability:
    engine_id: str
    display_name: str
    category: str
    license: str
    hardware: str
    available: bool
    version: str | None
    install_hint: str
    status_reason: str


def _pkg_version(module_name: str) -> tuple[bool, str | None]:
    """诚实探测已安装引擎版本 — 用发行元数据而非 __import__。

    缺陷修复(QA 矩阵 51475355 实证): 旧实现 __import__("partitura") 会执行
    其包 __init__ → partitura.utils.fluidsynth 在 fluidsynth 可导入时于导入期
    从 ftp:// 下载 40MB MuseScore_General.sf3(score_studio.py 对此早有警示) —
    让单元测试背上隐性网络依赖并拖慢 291s。importlib.metadata 只读 dist
    元数据, 零副作用, 报告的版本仍是真实安装版本。
    Defect fix (QA matrix job 51475355): the old __import__ executed the
    package __init__, which — once fluidsynth is importable — downloads a
    40MB soundfont over ftp at import time (score_studio.py already warns
    about this hazard), adding a hidden network dependency to unit tests.
    importlib.metadata reads dist metadata with zero side effects; the
    reported version is still the actually installed one.
    """
    from importlib.metadata import PackageNotFoundError
    from importlib.metadata import version as _dist_version

    try:
        return True, _dist_version(module_name)
    except PackageNotFoundError:
        # dist 元数据缺失不等于模块不存在(极少数非 pip 安装) — 仅回退 find_spec
        # 判可用性, 不导入模块本身。
        # Missing dist metadata does not imply the module is absent (rare
        # non-pip installs) — fall back to find_spec for availability only,
        # never importing the module itself.
        if importlib.util.find_spec(module_name) is None:
            return False, None
        return True, "installed"


def probe_all_adapters() -> list[AdapterCapability]:
    """Probe every configured music engine honestly at runtime."""
    caps: list[AdapterCapability] = []

    py_checks = [
        ("basic_pitch", "Spotify Basic Pitch", "transcription", "Apache-2.0", "CPU / GPU", "basic_pitch", "pip install basic-pitch"),
        ("torchcrepe", "torchcrepe F0", "pitch", "MIT", "CPU / GPU", "torchcrepe", "pip install torchcrepe"),
        ("transkun", "Transkun Piano AMT", "transcription", "MIT", "GPU (CPU slow)", "transkun", "pip install transkun"),
        ("matchmaker", "Matchmaker Follower", "score_following", "Apache-2.0", "CPU", "matchmaker", "pip install pymatchmaker"),
        ("music21", "music21 Theory & XML", "notation", "BSD-3-Clause", "CPU", "music21", "pip install music21"),
        ("partitura", "CPJKU Partitura", "alignment", "Apache-2.0", "CPU", "partitura", "pip install partitura"),
        ("mediapipe", "MediaPipe Kinematics", "motion", "Apache-2.0", "CPU / Browser", "mediapipe", "pip install mediapipe"),
    ]
    for eid, name, cat, lic, hw, mod, hint in py_checks:
        ok, ver = _pkg_version(mod)
        caps.append(
            AdapterCapability(
                engine_id=eid,
                display_name=name,
                category=cat,
                license=lic,
                hardware=hw,
                available=ok,
                version=ver,
                install_hint=hint,
                status_reason="ready" if ok else f"Python package '{mod}' not installed in this runtime",
            )
        )

    # System binary checks (Audiveris AGPL isolated CLI, FluidSynth LGPL CLI)
    aud_bin = shutil.which("audiveris") or shutil.which("Audiveris")
    caps.append(
        AdapterCapability(
            engine_id="audiveris",
            display_name="Audiveris OMR (Isolated CLI)",
            category="omr",
            license="AGPL-3.0 (isolated subprocess)",
            hardware="CPU (Java 17+)",
            available=bool(aud_bin),
            version="cli_detected" if aud_bin else None,
            install_hint="Install Audiveris 5.3+ & Java 17; run via isolated container or subprocess",
            status_reason=f"binary: {aud_bin}" if aud_bin else "audiveris binary not found on PATH",
        )
    )

    fs_bin = shutil.which("fluidsynth")
    caps.append(
        AdapterCapability(
            engine_id="fluidsynth",
            display_name="FluidSynth + GeneralUser GS",
            category="synthesis",
            license="LGPL-2.1",
            hardware="CPU",
            available=bool(fs_bin),
            version="cli_detected" if fs_bin else None,
            install_hint="apt-get install fluidsynth && provide GeneralUser_GS.sf2 via VIOLINSENSE_SOUNDFONT_PATH",
            status_reason=f"binary: {fs_bin}" if fs_bin else "fluidsynth binary not found on PATH",
        )
    )
    return caps


def require_adapter(engine_id: str) -> AdapterCapability:
    """Return adapter capability or raise RuntimeError explicitly when unavailable."""
    for cap in probe_all_adapters():
        if cap.engine_id == engine_id:
            if not cap.available:
                raise RuntimeError(
                    f"Engine '{engine_id}' is unavailable ({cap.status_reason}). Install: {cap.install_hint}"
                )
            return cap
    raise ValueError(f"Unknown adapter '{engine_id}'")


def capabilities_as_dicts() -> list[dict]:
    return [asdict(c) for c in probe_all_adapters()]
