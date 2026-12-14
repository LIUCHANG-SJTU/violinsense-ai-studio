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
    if importlib.util.find_spec(module_name) is None:
        return False, None
    try:
        mod = __import__(module_name)
        return True, getattr(mod, "__version__", "installed")
    except Exception:
        return False, None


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
