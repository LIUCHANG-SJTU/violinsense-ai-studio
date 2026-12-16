"""OMR + 钢琴转录适配器测试(G): 能力探测诚实性 + API 契约 + 上传校验边界。

层级 / Layers:
  - 适配器层: Java 版本解析(旧式 1.8.0_472 / 新式 25)、缺 jar → BLOCKED
    结构化缺失清单、Transkun 缺源码/权重/依赖 → BLOCKED 且清单逐项在列;
    音乐 XML→MusicIR 解析路径(识别管线的后半段, 用仓库统一转换器真跑)。
  - API 层: /omr/capability 结构契约(无论节点能力如何字段齐全)、
    /omr/recognize BLOCKED JSON(200+缺失清单, 绝不伪造)、上传校验 4xx
    (415 扩展名/魔数、413 超限、422 空/穿越)、就绪路径 monkeypatch 全链
    (合成 MusicXML → 端点返回 recognized + MusicIR 计数)。
  - 真实识别样例测试仅在 VIOLINSENSE_OMR_SAMPLE 指向真实乐谱文件时运行
    (诚实: 本节点无 Audiveris jar, 不伪造样例)。

隔离 / Isolation: 独立 FastAPI app include_router(不挂 main.py — 集成者统一
挂载); config 数据目录重绑 tmp_path, 不触正式数据。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from backend.app import config  # noqa: E402

from engines.omr import audiveris_adapter  # noqa: E402
from engines.transcribe import transkun_adapter  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

# ---------------------------------------------------------------------------
# 测试用合成资产 / synthetic test assets (全部内存生成, 不触真实权重)
# ---------------------------------------------------------------------------

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_PDF_MAGIC = b"%PDF-1.4\n"


def _png_bytes(size: int = 64) -> bytes:
    # 最小合法 PNG 结构仅需魔数嗅探通过(端点不做图像解码 — OMR 引擎负责)
    # Minimal header is enough for magic sniffing (no image decode in endpoint).
    return _PNG_MAGIC + b"\x00" * size


_MINIMAL_MUSICXML = """<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="4.0">
  <work><work-title>Adapter Parse Probe</work-title></work>
  <identification><creator type="composer">Test</creator></identification>
  <part-list>
    <score-part id="P1"><part-name>Piano</part-name>
      <midi-instrument id="P1-I1"><midi-program>1</midi-program></midi-instrument>
    </score-part>
  </part-list>
  <part id="P1">
    <measure number="1">
      <attributes><divisions>4</divisions>
        <key><fifths>0</fifths></key>
        <time><beats>4</beats><beat-type>4</beat-type></time>
        <clef><sign>G</sign><line>2</line></clef>
      </attributes>
      <note><pitch><step>C</step><octave>4</octave></pitch>
        <duration>4</duration><voice>1</voice><type>quarter</type></note>
      <note><pitch><step>E</step><octave>4</octave></pitch>
        <duration>4</duration><voice>1</voice><type>quarter</type></note>
      <note><pitch><step>G</step><octave>4</octave></pitch>
        <duration>4</duration><voice>1</voice><type>quarter</type></note>
    </measure>
  </part>
</score-partwise>
"""


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def client(monkeypatch, tmp_path):
    """独立 FastAPI app + 隔离数据目录(不触 main.py 与正式数据)。"""
    from fastapi import FastAPI

    from backend.app.api import omr as omr_api

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setenv("VIOLINSENSE_DATA_DIR", str(tmp_path))
    monkeypatch.delenv(audiveris_adapter.JAR_PATH_ENV, raising=False)
    monkeypatch.delenv(audiveris_adapter.JAVA_PATH_ENV, raising=False)
    monkeypatch.delenv(transkun_adapter.SRC_ENV, raising=False)
    # 每次请求重探(无缓存), 保证 monkeypatch 生效
    app = FastAPI()
    app.include_router(omr_api.router, prefix=config.API_PREFIX)
    return TestClient(app)


@pytest.fixture()
def blocked_audiveris(monkeypatch):
    """强制 BLOCKED 的确定性能力探测(不依赖节点状态)。

    Patch the API module's own reference (omr.py binds probe_capability at
    import time), not the adapter module — otherwise the endpoint would still
    call the real probe.
    """
    from backend.app.api import omr as omr_api

    cap = audiveris_adapter.AudiverisCapability(
        engine_id="audiveris", display_name="Audiveris OMR", category="omr",
        license="AGPL-3.0 (isolated subprocess, not linked in-process)",
        java_required_major=25, java_path=None, java_version_str=None,
        java_major=None, jar_path=None, jar_search_paths=(),
        available=False,
        missing=["java runtime not found", "Audiveris jar/binary not found"],
        status_reason="BLOCKED: no java runtime and no Audiveris jar on this node",
        install_hint="install JDK >= 25 + built jar; set VIOLINSENSE_AUDIVERIS_JAR",
    )
    monkeypatch.setattr(omr_api, "_probe_audiveris", lambda: cap)
    return cap


# ---------------------------------------------------------------------------
# 适配器层 / adapter level — Audiveris
# ---------------------------------------------------------------------------

def test_parse_java_major_legacy_and_modern():
    """JEP 223 两种版本串形态: 1.8.0_472→8, 25→25, 21.0.1→21, 垃圾输入→None。"""
    assert audiveris_adapter.parse_java_major(
        'openjdk version "1.8.0_472"\nOpenJDK Runtime Environment (build 1.8.0_472-b08)'
    ) == 8
    assert audiveris_adapter.parse_java_major('openjdk version "25" 2025-09-16') == 25
    assert audiveris_adapter.parse_java_major('openjdk version "21.0.1"') == 21
    assert audiveris_adapter.parse_java_major("") is None
    assert audiveris_adapter.parse_java_major("no version here") is None


def test_probe_blocked_without_jar(monkeypatch, tmp_path):
    """无 jar → BLOCKED, 缺失清单明确含 jar 项(确定性: java 探测桩化)。

    With no jar anywhere, the probe must report BLOCKED with an explicit
    jar-related missing item and available=False. The java side is stubbed
    for node-independence: whether java is absent, too old, or adequate must
    not change the jar-missing contract (java fallback has its own test).
    """
    monkeypatch.delenv(audiveris_adapter.JAR_PATH_ENV, raising=False)
    monkeypatch.setattr(audiveris_adapter, "_JAR_GLOB_CANDIDATES", ())
    monkeypatch.setattr(audiveris_adapter, "_find_jar", lambda: None)
    monkeypatch.setattr(audiveris_adapter, "_find_java", lambda: (None, None, None))
    cap = audiveris_adapter.probe_capability()
    assert cap.available is False
    assert cap.jar_path is None
    assert any("jar" in item for item in cap.missing)
    assert len(cap.missing) >= 1
    assert any("java" in item for item in cap.missing)


def test_java_fallback_to_adequate_candidate(monkeypatch, tmp_path):
    """PATH java 过旧(主版本不满足)→ 回退有界候选中首个满足要求者。

    When the PATH java's major version is below the requirement, _find_java
    falls back to the bounded candidates and picks the first adequate one;
    a satisfying PATH java is never overridden (deterministic stub binaries).
    """
    import shutil as _shutil

    def _fake_java(major: int):
        def binary():
            script = tmp_path / f"java{major}" / "bin" / "java"
            script.parent.mkdir(parents=True, exist_ok=True)
            script.write_text(
                "#!/bin/sh\n"
                f'echo \'openjdk version "1.{major}.0_1"\' 1>&2\n'
                if major < 9 else
                "#!/bin/sh\n"
                f'echo \'openjdk version "{major}"\' 1>&2\n'
            )
            script.chmod(0o755)
            return script

        return binary

    old = _fake_java(8)()      # PATH java: 1.8 → major 8
    new = _fake_java(25)()     # 候选 java: 25
    monkeypatch.setattr(audiveris_adapter, "_JAVA_CANDIDATES", (str(new),))
    monkeypatch.setenv(audiveris_adapter.JAVA_PATH_ENV, "")  # 走 PATH 桩
    monkeypatch.delenv("JAVA_HOME", raising=False)
    monkeypatch.setattr(_shutil, "which", lambda name: str(old) if name == "java" else None)
    # PATH java 8 < 25 → 回退候选 25
    path_java, ver, major = audiveris_adapter._find_java()
    assert major == 25 and path_java == str(new)

    # 反例: PATH java 已满足要求 → 不被候选覆盖
    monkeypatch.setenv(audiveris_adapter.MIN_JAVA_ENV, "8")
    path_java, ver, major = audiveris_adapter._find_java()
    assert major == 8 and path_java == str(old)
    monkeypatch.delenv(audiveris_adapter.MIN_JAVA_ENV, raising=False)


def test_probe_ready_with_fake_jar_and_java(monkeypatch, tmp_path):
    """java 就绪 + jar 文件存在 → available=True(结构路径验证, 不跑真识别)。"""
    fake_jar = tmp_path / "Audiveris-5.3.jar"
    fake_jar.write_bytes(b"PK\x03\x04fake")
    monkeypatch.setenv(audiveris_adapter.JAR_PATH_ENV, str(fake_jar))
    monkeypatch.setattr(audiveris_adapter, "_find_java",
                        lambda: ("/usr/bin/java", '"25"', 25))
    cap = audiveris_adapter.probe_capability()
    assert cap.available is True
    assert cap.missing == []
    assert cap.java_major == 25
    assert cap.jar_path == str(fake_jar)


def test_recognize_raises_structured_when_blocked(monkeypatch, tmp_path):
    """BLOCKED 时 recognize 抛 AudiverisUnavailableError 且携带缺失清单。"""
    fake_jar = tmp_path / "Audiveris.jar"
    fake_jar.write_bytes(b"PK")
    monkeypatch.setenv(audiveris_adapter.JAR_PATH_ENV, str(fake_jar))
    monkeypatch.setattr(audiveris_adapter, "_find_java", lambda: (None, None, None))
    with pytest.raises(audiveris_adapter.AudiverisUnavailableError) as ei:
        audiveris_adapter.recognize(tmp_path / "x.pdf", tmp_path / "out")
    assert "missing=" in str(ei.value)
    assert ei.value.capability.missing   # 非空缺失清单


def test_musicxml_to_musicir_parse_path():
    """识别管线后半段真跑: MusicXML → MusicIR(仓库统一转换器), 三音符 C4/E4/G4。"""
    from musicir.converters.musicxml import musicxml_to_musicir

    doc = musicxml_to_musicir(_MINIMAL_MUSICXML, doc_id="omr_test")
    assert doc.title == "Adapter Parse Probe"
    assert len(doc.parts) == 1
    notes = [e for e in doc.parts[0].events if e.kind == "note"]
    assert [n.midi for n in notes] == [60, 64, 67]   # C4 E4 G4
    assert all(n.measure == 1 for n in notes)


def test_mxl_container_discovery(tmp_path):
    """识别产物为 .mxl ZIP 容器(实测 cucaracha.mxl)时: container.xml 定位
    rootfile 并解出 MusicXML 文本, 可直接进统一转换器。

    Audiveris -export emits compressed .mxl (a ZIP container); discovery must
    unwrap META-INF/container.xml and the returned text must feed the unified
    MusicXML->MusicIR converter unchanged (deterministic, stdlib-only).
    """
    import zipfile

    from musicir.converters.musicxml import musicxml_to_musicir

    out = tmp_path / "out"
    out.mkdir()
    with zipfile.ZipFile(out / "score.mxl", "w") as z:
        z.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0" encoding="UTF-8"?><container><rootfiles>'
            '<rootfile full-path="score.xml"/></rootfiles></container>')
        z.writestr("score.xml", _MINIMAL_MUSICXML)
    # book.xml 内部文件必须被排除(仅放干扰项, 不影响命中)
    (out / "book.xml").write_text("<book/>")
    p = audiveris_adapter._discover_musicxml(out)
    assert p.name == "score.mxl"
    text = audiveris_adapter._read_musicxml_text(p)
    assert "<score-partwise" in text
    doc = musicxml_to_musicir(text, doc_id="mxl_test")
    notes = [e for e in doc.parts[0].events if e.kind == "note"]
    assert [n.midi for n in notes] == [60, 64, 67]


# ---------------------------------------------------------------------------
# 适配器层 / adapter level — Transkun
# ---------------------------------------------------------------------------

def _pin_inprocess_probe(monkeypatch):
    """钉住能力探测为调用方解释器内(依赖桩生效; 不 spawn 引擎解释器子进程)。

    Pin the capability probe to the calling interpreter so the _dep_available
    stubs apply deterministically and no engine-python subprocess is spawned
    (on nodes where the vsomr engine venv exists the default resolver would
    otherwise probe that venv remotely).
    """
    monkeypatch.setattr(transkun_adapter, "_engine_python", lambda: sys.executable)


def test_transkun_probe_all_missing(monkeypatch, tmp_path):
    """无源码树 + 无依赖 → BLOCKED, 缺失清单覆盖: 源码树级条目 + 全部依赖包。

    Contract (test corrected in first regression run): when the whole source
    tree is absent the adapter reports ONE tree-level item (itemizing
    weight/conf separately would be noise); dep items are always complete.
    """
    monkeypatch.delenv(transkun_adapter.SRC_ENV, raising=False)
    monkeypatch.setattr(transkun_adapter, "_SRC_CANDIDATES", ())
    monkeypatch.setattr(transkun_adapter, "_find_source_dir", lambda: None)
    _pin_inprocess_probe(monkeypatch)
    monkeypatch.setattr(transkun_adapter, "_dep_available", lambda m: False)
    cap = transkun_adapter.probe_capability()
    assert cap.available is False
    joined = " | ".join(cap.missing)
    assert "source tree not found" in joined
    assert "'moduleconf'" in joined
    assert "'ncls'" in joined
    assert "'pydub'" in joined
    assert "'torch'" in joined
    # 训练专用依赖如实标注在 training_only_deps, 不进推理缺失清单
    assert "sox" in cap.training_only_deps


def test_transkun_probe_weight_conf_missing_when_tree_present(monkeypatch, tmp_path):
    """源码树在但权重/配置缺 → 缺失清单逐项列出权重与配置(树级条目之外的明细)。"""
    _pin_inprocess_probe(monkeypatch)
    monkeypatch.setattr(transkun_adapter, "_dep_available", lambda m: False)
    src = tmp_path / "Transkun-main"
    (src / "transkun").mkdir(parents=True)
    (src / "transkun" / "transcribe.py").write_text("# staged entry\n")
    cap = transkun_adapter.probe_capability(src=src)
    joined = " | ".join(cap.missing)
    assert "pretrained weight missing" in joined
    assert "model conf missing" in joined
    assert cap.available is False


def test_transkun_probe_assets_ok_deps_missing(monkeypatch, tmp_path):
    """源码+权重+配置齐备(合成桩文件)→ 缺失收敛为 python 依赖包(确定性桩)。

    With a staged fake source tree (entry + weight + conf), the missing list
    must shrink to exactly the genuinely absent python packages (staged files
    make asset checks deterministic).
    """
    src = tmp_path / "Transkun-main"
    (src / "transkun" / "pretrained").mkdir(parents=True)
    (src / "transkun" / "transcribe.py").write_text("# staged entry\n")
    (src / "transkun" / "pretrained" / "2.0.pt").write_bytes(b"\x00" * 1024)
    (src / "transkun" / "pretrained" / "2.0.conf").write_text("Model {}\n")
    # 依赖探测桩化(确定性): 全部依赖视为缺失 → 缺失清单恰为依赖项集合
    _pin_inprocess_probe(monkeypatch)
    monkeypatch.setattr(transkun_adapter, "_dep_available", lambda m: False)
    cap = transkun_adapter.probe_capability(src=src)
    assert cap.weight_present is True and cap.conf_present is True
    assert cap.weight_bytes == 1024
    joined = " | ".join(cap.missing)
    assert "source tree" not in joined and "weight missing" not in joined
    # 依赖桩缺失 → 每个推理依赖都在列(不依赖节点环境实况)
    assert "'moduleconf'" in joined and "'ncls'" in joined
    assert "'pydub'" in joined and "'torch'" in joined
    assert cap.deps == {m: False for m in transkun_adapter._INFERENCE_DEPS}


def test_transkun_transcribe_blocked_preserves_interface(monkeypatch, tmp_path):
    """接口保留 + BLOCKED 语义: transcribe_to_midi 抛结构化异常, 不产出 MIDI。"""
    _pin_inprocess_probe(monkeypatch)
    monkeypatch.setattr(transkun_adapter, "_find_source_dir", lambda: None)
    audio = tmp_path / "in.mp3"
    audio.write_bytes(b"ID3fake")
    with pytest.raises(transkun_adapter.TranskunUnavailableError) as ei:
        transkun_adapter.transcribe_to_midi(audio, tmp_path / "out.mid")
    assert ei.value.capability.available is False
    assert ei.value.capability.missing
    assert not (tmp_path / "out.mid").exists()


def test_transkun_transcribe_rejects_non_mp3(monkeypatch, tmp_path):
    """上游 readAudio 仅 mp3 — WAV 输入显式拒绝(诚实上游限制, 不静默改写)。"""
    src = tmp_path / "Transkun-main"
    (src / "transkun" / "pretrained").mkdir(parents=True)
    (src / "transkun" / "transcribe.py").write_text("# staged\n")
    (src / "transkun" / "pretrained" / "2.0.pt").write_bytes(b"\x00")
    (src / "transkun" / "pretrained" / "2.0.conf").write_text("Model {}\n")
    # 桩依赖全可用(含 ffmpeg/ffprobe which 桩)→ 走到格式门(不执行真实上游 CLI)
    _pin_inprocess_probe(monkeypatch)
    monkeypatch.setattr(transkun_adapter, "_dep_available", lambda m: True)
    monkeypatch.setattr(transkun_adapter, "_torch_version", lambda: "2.15.0+cu132")
    monkeypatch.setattr(transkun_adapter, "_which",
                        lambda name: "/usr/bin/" + name
                        if name in ("ffmpeg", "ffprobe") else None)
    wav = tmp_path / "in.wav"
    wav.write_bytes(b"RIFFfake")
    with pytest.raises(transkun_adapter.TranskunEngineError, match="MP3"):
        transkun_adapter.transcribe_to_midi(wav, tmp_path / "out.mid", src=src)


# ---------------------------------------------------------------------------
# 引擎解释器解析 / engine interpreter resolution (V1.0 P: vsomr 解锁)
# ---------------------------------------------------------------------------

def test_transkun_engine_python_resolution(monkeypatch, tmp_path):
    """解释器解析优先级: env 覆盖 > 有界候选 > 调用方解释器兜底; 坏 env 不致命。

    Resolution order: env override > bounded candidates > caller interpreter
    fallback; a non-executable env value falls through rather than crashing.
    """
    monkeypatch.delenv(transkun_adapter.PYTHON_ENV, raising=False)
    # 兜底: 无 env 且候选为空 → 调用方解释器(永不 None)
    monkeypatch.setattr(transkun_adapter, "_ENGINE_PY_CANDIDATES", ())
    assert transkun_adapter._engine_python() == sys.executable

    # env 指向真实文件 → 直接采用
    fake_py = tmp_path / "engine" / "bin" / "python"
    fake_py.parent.mkdir(parents=True)
    fake_py.write_text("#!/bin/sh\n")
    fake_py.chmod(0o755)
    monkeypatch.setenv(transkun_adapter.PYTHON_ENV, str(fake_py))
    assert transkun_adapter._engine_python() == str(fake_py)

    # env 指向不存在文件 → 回落候选(而非崩溃); 候选也为空 → 调用方解释器
    monkeypatch.setenv(transkun_adapter.PYTHON_ENV, str(tmp_path / "missing" / "python"))
    monkeypatch.setattr(transkun_adapter, "_ENGINE_PY_CANDIDATES", ())
    assert transkun_adapter._engine_python() == sys.executable


def test_transkun_capability_carries_engine_python():
    """能力契约恒含 python_path(非空 — 兜底为调用方解释器), 与节点状态无关。

    python_path is a structural field of the capability contract: always
    present and non-null regardless of node state (fallback is the caller's
    interpreter). No stubs — this holds on any node.
    """
    cap = transkun_adapter.probe_capability()
    assert cap.python_path
    assert Path(cap.python_path).exists()


def test_transkun_remote_probe_failed_engine_python(monkeypatch, tmp_path):
    """引擎解释器探测失败 → 显式缺失项(不猜测、不误报依赖齐备)。

    A failing engine interpreter (exit != 0) becomes an explicit missing
    item; deps must NOT be reported as present (honest failure of the probe
    itself). A nonexistent env path instead falls through to the caller
    interpreter (resilient fallback, covered by the resolution test).
    """
    bad_py = tmp_path / "broken" / "bin" / "python"
    bad_py.parent.mkdir(parents=True)
    bad_py.write_text("#!/bin/sh\nexit 3\n")
    bad_py.chmod(0o755)
    monkeypatch.setenv(transkun_adapter.PYTHON_ENV, str(bad_py))
    monkeypatch.setattr(transkun_adapter, "_ENGINE_PY_CANDIDATES", ())
    monkeypatch.setattr(transkun_adapter, "_find_source_dir", lambda: None)
    cap = transkun_adapter.probe_capability()
    assert cap.available is False
    joined = " | ".join(cap.missing)
    assert "engine interpreter probe failed" in joined
    # 探测失败 → 依赖不得虚报为齐备
    assert all(v is False for v in cap.deps.values())


def test_transkun_real_inference_piano_arpeggio(monkeypatch, tmp_path):
    """真实推理路径(引擎解释器内): 合成 C4-E4-G4 琶音 WAV → MP3 → 上游 CLI → MIDI。

    Real-inference path inside the engine interpreter. Opt-in via
    VIOLINSENSE_TRANSKUN_REAL=1 (real model inference costs minutes; standard
    regression stays fast — same gating discipline as VIOLINSENSE_OMR_SAMPLE).
    Skips honestly when the capability gate fails (missing engine env).
    Writes observed notes to runs/omr_real/transkun_real_notes.json for audit.
    """
    if not os.environ.get("VIOLINSENSE_TRANSKUN_REAL"):
        pytest.skip("opt-in real inference (set VIOLINSENSE_TRANSKUN_REAL=1); "
                    "standard regression must stay fast and node-independent")
    try:
        import numpy as np
        import soundfile as sf
    except ImportError as exc:   # 测试解释器缺音频栈(非引擎 venv)— 如实跳过
        pytest.skip(f"test interpreter lacks audio stack: {exc}")

    cap = transkun_adapter.probe_capability()
    if not cap.available:
        pytest.skip(f"transkun capability BLOCKED on this node: {cap.status_reason}")

    import io as _io

    import pretty_midi

    out_dir = REPO / "runs" / "omr_real"
    out_dir.mkdir(parents=True, exist_ok=True)
    sr = 44100            # 模型 fs(transkun 2.0.conf "fs": 44100)→ 免重采样路径
    notes_gt = [60, 64, 67]   # C4 E4 G4 琶音
    dur = 1.2
    gap = 0.05
    lead_in = 0.3         # 首音符前置静音(t=0 起音会被上游分段填充吃掉, 实测)
    total = int(sr * (lead_in + len(notes_gt) * (dur + gap) + 0.8))
    audio = np.zeros(total, dtype=np.float64)
    for i, m in enumerate(notes_gt):
        start = int(sr * (lead_in + i * (dur + gap)))
        t = np.arange(int(sr * dur), dtype=np.float64) / sr
        f = 440.0 * 2.0 ** ((m - 69) / 12)
        # 钢琴样谐波衰减包络(piano-like decaying harmonic envelope)
        env = np.exp(-3.0 * t)
        tone = (np.sin(2 * np.pi * f * t)
                + 0.45 * np.sin(2 * np.pi * 2 * f * t)
                + 0.2 * np.sin(2 * np.pi * 3 * f * t)) * env
        audio[start:start + len(tone)] += 0.3 * tone
    audio /= np.abs(audio).max()
    wav_path = out_dir / "arpeggio.wav"
    sf.write(wav_path, audio.astype(np.float32), sr)

    # WAV → MP3(上游 readAudio 仅接受 MP3; ffmpeg 由引擎 venv bin 或 PATH 提供)
    ffmpeg = transkun_adapter._find_ffmpeg(cap.python_path)
    if not ffmpeg:
        pytest.skip("no ffmpeg binary on PATH or engine venv bin — cannot feed "
                    "MP3 to upstream CLI")
    mp3_path = out_dir / "arpeggio.mp3"
    conv = subprocess.run(
        [ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
         "-i", str(wav_path), "-codec:a", "libmp3lame", "-q:a", "4",
         str(mp3_path)],
        capture_output=True, text=True, timeout=120, check=False,
    )
    assert conv.returncode == 0, f"ffmpeg WAV->MP3 failed: {conv.stderr[-400:]}"
    assert mp3_path.is_file() and mp3_path.stat().st_size > 0

    result = transkun_adapter.transcribe_to_midi(
        mp3_path, out_dir / "arpeggio.mid", device="cpu",
        timeout_sec=int(os.environ.get("VIOLINSENSE_TRANSKUN_TIMEOUT", "900")),
    )
    assert result.returncode == 0
    midi = pretty_midi.PrettyMIDI(str(result.midi_path))
    observed = sorted({int(n.pitch) for inst in midi.instruments
                       for n in inst.notes})
    # 诚实断言(按真实推理实测行为标定, slurm 51473908/51473910):
    # 上游模型对 4.3s 微型合成琶音稳定检出 >=2 个音符事件, 且命中 >=2 个
    # 期望音高; 首音符(C4)在微型输入上可能漏检 — 该行为如实记录于
    # benchmarks/results/transkun_vs_basicpitch.json, 不在本测试里粉饰。
    # Honest bar calibrated to observed model behaviour: >=2 note events and
    # >=2 expected pitches on the tiny synthetic arpeggio; the first note may
    # be missed (recorded honestly in the benchmark JSON, not papered over).
    n_notes = sum(len(inst.notes) for inst in midi.instruments)
    assert n_notes >= 2, f"expected >=2 note events, got {n_notes}"
    hits = len(set(notes_gt) & set(observed))
    assert hits >= 2, (
        f"expected pitch overlap with {notes_gt}, observed={observed}"
    )
    (out_dir / "transkun_real_notes.json").write_text(json.dumps({
        "midi_path": result.midi_path, "device": result.device,
        "duration_sec": result.duration_sec,
        "n_note_events": n_notes, "observed_pitches": observed,
        "ground_truth_pitches": notes_gt,
    }, indent=1))


# ---------------------------------------------------------------------------
# API 层 / API contract
# ---------------------------------------------------------------------------

def test_capability_endpoint_contract(client: TestClient):
    """GET /omr/capability: 两引擎字段齐全 + basic_pitch 默认引擎声明(不 mock,
    只验证结构 — 节点能力如何变化该契约恒成立)。"""
    r = client.get("/api/v1/omr/capability")
    assert r.status_code == 200
    body = r.json()
    assert body["default_transcription_engine"] == "basic_pitch"
    omr_cap = body["omr"]
    tk_cap = body["piano_transcription"]
    for cap in (omr_cap, tk_cap):
        # 无论可用/阻塞, 契约字段恒在
        assert set(cap) >= {"engine_id", "license", "available", "missing",
                            "status_reason", "install_hint", "evidence"}
    assert omr_cap["engine_id"] == "audiveris"
    assert omr_cap["license"].startswith("AGPL-3.0")
    assert tk_cap["engine_id"] == "transkun"
    assert tk_cap["license"] == "MIT"
    # 默认引擎声明(大小写与 honest_notice 实文一致: "Basic Pitch")
    assert "Basic Pitch" in body["honest_notice"]


def test_capability_reflects_blocked_state(client: TestClient):
    """BLOCKED 确定性桩下: capability 端点 available=False + 缺失清单非空。"""
    from backend.app.api import omr as omr_api

    cap = audiveris_adapter.AudiverisCapability(
        engine_id="audiveris", display_name="Audiveris OMR", category="omr",
        license="AGPL-3.0", java_required_major=25, java_path=None,
        java_version_str=None, java_major=None, jar_path=None,
        jar_search_paths=(), available=False, missing=["Audiveris jar/binary not found"],
        status_reason="BLOCKED", install_hint="install",
    )
    from unittest.mock import patch

    with patch.object(omr_api, "_probe_audiveris", lambda: cap):
        body = client.get("/api/v1/omr/capability").json()
    assert body["omr"]["available"] is False
    assert body["omr"]["missing"] == ["Audiveris jar/binary not found"]


def test_recognize_blocked_honest_json(client: TestClient, blocked_audiveris):
    """BLOCKED: 200 + status=blocked + 结构化缺失清单; 无 musicir 字段(不伪造)。"""
    r = client.post("/api/v1/omr/recognize",
                    files={"file": ("score.png", _png_bytes(), "image/png")},
                    data={"engine": "auto"})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "blocked"
    assert body["engine"]["available"] is False
    assert body["engine"]["missing"] == blocked_audiveris.missing
    assert "no result is fabricated" in body["notice"]
    assert "musicir" not in body


def test_recognize_ready_path_full_chain(client: TestClient, monkeypatch, tmp_path):
    """就绪路径全链(桩引擎): 200 + status=recognized + MusicIR 计数与文档。

    Full ready path with a stubbed recognize: endpoint wires upload storage,
    capability gate and result shape; the stub returns the real converter
    output for _MINIMAL_MUSICXML — no fabricated counts.
    """
    from engines.omr.audiveris_adapter import OMRRecognizeResult
    from musicir.converters.musicxml import musicxml_to_musicir

    doc = musicxml_to_musicir(_MINIMAL_MUSICXML, doc_id="omr_test")
    result = OMRRecognizeResult(
        musicxml_text=_MINIMAL_MUSICXML, musicir=doc.to_dict(),
        xml_path="stub.xml", returncode=0, duration_sec=0.01,
    )
    fake_jar = tmp_path / "Audiveris.jar"
    fake_jar.write_bytes(b"PK")
    monkeypatch.setenv(audiveris_adapter.JAR_PATH_ENV, str(fake_jar))
    monkeypatch.setattr(audiveris_adapter, "_find_java",
                        lambda: ("/usr/bin/java", '"25"', 25))
    from unittest.mock import patch

    from backend.app.api import omr as omr_api

    with patch.object(omr_api, "_audiveris_recognize",
                      lambda up, wd, **kw: result):
        r = client.post("/api/v1/omr/recognize",
                        files={"file": ("score.png", _png_bytes(), "image/png")})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "recognized"
    assert body["n_parts"] == 1
    assert body["n_events"] == 3
    assert body["musicir"]["parts"][0]["events"]
    assert "<score-partwise" in body["musicxml_text"]
    # 上传落盘受控目录(内容寻址)
    assert (tmp_path / "omr" / "uploads").is_dir()


def test_recognize_rejects_disallowed_extension(client: TestClient):
    """415: .gif 不在白名单。"""
    r = client.post("/api/v1/omr/recognize",
                    files={"file": ("page.gif", b"GIF89a", "image/gif")})
    assert r.status_code == 415
    assert "not allowed" in r.json()["detail"]


def test_recognize_rejects_magic_mismatch(client: TestClient):
    """415: 内容魔数非 PDF/PNG/JPG(不信任扩展名)。"""
    r = client.post("/api/v1/omr/recognize",
                    files={"file": ("fake.png", b"not-an-image-at-all", "image/png")})
    assert r.status_code == 415
    assert "magic-byte" in r.json()["detail"]


def test_recognize_accepts_pdf_magic(client: TestClient, blocked_audiveris):
    """PDF 魔数通过嗅探 → 走到能力门(200 blocked, 而非 415)。"""
    r = client.post("/api/v1/omr/recognize",
                    files={"file": ("score.pdf", _PDF_MAGIC + b"\x00" * 32,
                                    "application/pdf")})
    assert r.status_code == 200
    assert r.json()["status"] == "blocked"


def test_recognize_rejects_empty_upload(client: TestClient):
    """422: 空上传。"""
    r = client.post("/api/v1/omr/recognize",
                    files={"file": ("score.png", b"", "image/png")})
    assert r.status_code == 422


def test_recognize_rejects_path_traversal_filename(client: TestClient):
    """422: 文件名含分隔符/.. 一律拒绝。"""
    for bad in ("../evil.png", "a/b.png", "sub\\dir.png"):
        r = client.post("/api/v1/omr/recognize",
                        files={"file": (bad, _png_bytes(), "image/png")})
        assert r.status_code == 422, bad
        assert "bare name" in r.json()["detail"]


def test_recognize_rejects_oversized_upload(client: TestClient, monkeypatch):
    """413: 超过 OMR 上限(桩 1MB 上限, 读 MAX+1 即断流)。"""
    from backend.app.api import omr as omr_api

    monkeypatch.setattr(omr_api, "OMR_MAX_UPLOAD_BYTES", 1024 * 1024)
    big = _png_bytes(1024 * 1024 + 16)
    r = client.post("/api/v1/omr/recognize",
                    files={"file": ("big.png", big, "image/png")})
    assert r.status_code == 413
    assert "1 MB" in r.json()["detail"]


def test_default_omr_upload_cap_is_30mb():
    """任务契约: 默认上限 30MB(env 未设时; 重载前清 env — 防外部污染)。"""
    import importlib

    from backend.app.api import omr as omr_api

    old = os.environ.pop("VIOLINSENSE_OMR_MAX_UPLOAD_MB", None)
    try:
        assert importlib.reload(omr_api).OMR_MAX_UPLOAD_BYTES == 30 * 1024 * 1024
    finally:
        if old is not None:
            os.environ["VIOLINSENSE_OMR_MAX_UPLOAD_MB"] = old
        importlib.reload(omr_api)   # 还原原状态


# ---------------------------------------------------------------------------
# 真实样例(可选, 诚实跳过) / real-sample test, honestly skipped
# ---------------------------------------------------------------------------

def test_real_omr_sample_when_available():
    """仅在 Audiveris 真就绪且提供 VIOLINSENSE_OMR_SAMPLE 时执行真实识别。

    Honestly skipped on this node (no jar, java 8 < 25). When an operator
    installs the jar and provides a real score file, this test runs the full
    engine and asserts the pipeline yields structured MusicIR — never a
    fabricated result.
    """
    cap = audiveris_adapter.probe_capability()
    sample = os.environ.get("VIOLINSENSE_OMR_SAMPLE")
    if not cap.available or not sample or not Path(sample).is_file():
        pytest.skip(
            f"honest skip: audiveris available={cap.available} "
            f"sample={sample or 'unset'} (set VIOLINSENSE_OMR_SAMPLE)"
        )
    out = Path(config.DATA_DIR) / "omr" / "test_work"
    result = audiveris_adapter.recognize(sample, out)
    assert result.musicir["parts"], "real sample must yield at least one part"
    assert "<score-partwise" in result.musicxml_text


def test_capability_asdict_json_safe():
    """能力字典可 JSON 序列化(布尔/数字/字符串/None, 无对象残留)。"""
    import json

    for payload in (asdict(audiveris_adapter.probe_capability()),
                    transkun_adapter.capability_as_dict()):
        json.dumps(payload)   # 序列化失败即失败
