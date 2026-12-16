"""ViolinSense OMR 适配器 — Audiveris(AGPL-3.0, 隔离子进程调用)。

工作流 G / Workflow G. 诚实能力契约 / Honest capability contract:

  [证据标签: Statically inspected — 本节点审计(2026-12-16)]
  - 本地资产: 源码树存在于 ~/violinsense/external/extracted/audiveris-master/
    (Gradle 工程; LICENSE=AGPL-3.0; gradle.properties `theMinJavaVersion = 25`)
  - 本节点 Java = 1.8.0_472(major=8)≠ 所需 25; 无已构建 jar(仅 gradle-wrapper.jar);
    gradle 不在 PATH(gradlew 需网络拉发行包 — 集群网络经 MITM 代理, 未验证)
  - ⇒ 当前 Capability = BLOCKED(缺失清单结构化返回, 绝不伪造识别结果)
  - ⇒ 要完全可用需要: ①匹配 JDK(≥25, 与源码树对应)或官方二进制发行版;
    ②构建产物 Audiveris-*.jar; ③将 jar 路径写入 VIOLINSENSE_AUDIVERIS_JAR

CLI 契约(以源码 org/audiveris/omr/CLI.java 的 args4j 注解为据; jar 缺失,
`-help` 实测留待运行时验证 — 诚实标注 Statically inspected):
    java -jar Audiveris-<ver>.jar -batch -export -output <out-dir> <input.pdf|png|jpg>
  - `-batch` 无 GUI; `-export` 导出 MusicXML; `-output` 输出目录; 位置参数为输入文件
  - 输出文件名随版本可能不同 → 发现器扫描输出目录并以根元素
    `score-partwise`/`score-timewise` 校验(排除 book 内部文件 book.xml,
    据 Book.java BOOK_INTERNALS), 不猜测固定文件名。

安全边界 / Security:
  - subprocess 固定参数列表(shell=False); 输入/输出路径由调用方(受控目录)提供;
    总超时上限; stderr 截断入错误; 识别失败显式报错, 不静默吞掉。
"""
from __future__ import annotations

import glob as _glob
import os
import re
import shutil
import subprocess
import time
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from pathlib import Path

ENGINE_ID = "audiveris"
DISPLAY_NAME = "Audiveris OMR"
# 源码 gradle.properties: theMinJavaVersion = 25(audiveris-master 树, 2026-12-16 审计)
# Source gradle.properties: theMinJavaVersion = 25 (audited for the local tree).
JAVA_REQUIRED_MAJOR_DEFAULT = 25
JAR_PATH_ENV = "VIOLINSENSE_AUDIVERIS_JAR"
JAVA_PATH_ENV = "VIOLINSENSE_AUDIVERIS_JAVA"
MIN_JAVA_ENV = "VIOLINSENSE_AUDIVERIS_MIN_JAVA"
# Java 8 旧式版本串 "1.8.0_472" 与新式 "25"/"21.0.1" 两种形态
_DEFAULT_TIMEOUT_SEC = 900
_STDERR_EXCERPT = 2000
# 有界输出发现上限: 防 OMR 输出目录异常膨胀拖死扫描(纵深防御)
_MAX_SCAN_FILES = 2000
# Audiveris book 内部 XML(非 MusicXML), 据 app/src/.../omr/sheet/Book.java
_BOOK_INTERNALS_NAME = "book.xml"
_MUSICXML_ROOTS = {"score-partwise", "score-timewise"}

# 有界候选搜索(环境变量优先; 不做全盘递归 find — 登录/服务节点纪律)
_JAR_GLOB_CANDIDATES = (
    os.path.expanduser("~/violinsense/external/extracted/audiveris-master"
                       "/audiveris-master/app/build/libs/Audiveris*.jar"),
    os.path.expanduser("~/violinsense/external/extracted/audiveris-master"
                       "/audiveris-master/app/build/install/*/lib/Audiveris*.jar"),
    os.path.expanduser("~/.local/share/Audiveris*/app/build/libs/Audiveris*.jar"),
    "/usr/local/share/audiveris/Audiveris*.jar",
    "/usr/share/java/audiveris*.jar",
)


class AudiverisUnavailableError(RuntimeError):
    """能力缺失(结构化)异常 — missing 清单驱动, 不伪造结果。

    Raised when the engine capability check fails; carries the structured
    capability so callers can render the exact missing-asset list.
    """

    def __init__(self, capability: "AudiverisCapability") -> None:
        super().__init__(
            f"Audiveris unavailable: {capability.status_reason} "
            f"missing={capability.missing} install_hint={capability.install_hint}"
        )
        self.capability = capability


class AudiverisEngineError(RuntimeError):
    """引擎已就绪但识别执行失败(非能力缺失)。

    Raised when the engine is available but the recognition run itself
    failed (non-zero exit, no MusicXML produced, timeout).
    """

    def __init__(self, message: str, *, returncode: int | None = None,
                 stderr_excerpt: str = "") -> None:
        super().__init__(message)
        self.returncode = returncode
        self.stderr_excerpt = stderr_excerpt


@dataclass
class AudiverisCapability:
    """结构化能力状态(可 JSON 化)。Structured, JSON-safe capability state."""

    engine_id: str
    display_name: str
    category: str
    license: str
    java_required_major: int
    java_path: str | None
    java_version_str: str | None
    java_major: int | None
    jar_path: str | None
    jar_search_paths: tuple[str, ...]
    available: bool
    missing: list[str] = field(default_factory=list)
    status_reason: str = ""
    install_hint: str = ""
    # 证据标签 / evidence label: probe 结果属运行时检测(runtime probe),
    # jar 可用性仅到"文件存在"级 — jar 内容有效性在识别执行时验证。
    evidence: str = "runtime probe (jar validated only at recognition time)"


@dataclass
class OMRRecognizeResult:
    """单次识别结果: MusicXML 文本 + 解析后的 MusicIR 文档(仓库统一转换器)。"""

    musicxml_text: str
    musicir: dict            # MusicIRDocument.to_dict() — 经 schema 构造
    xml_path: str            # 命中的 MusicXML 文件路径(供审计/导出)
    returncode: int
    duration_sec: float


def parse_java_major(version_text: str) -> int | None:
    """从 `java -version` 输出解析主版本号: "1.8.0_472"→8, "25"→25, "21.0.1"→21。

    Parse the major version from `java -version` output; legacy "1.x.y_z"
    maps to x per JEP 223, modern strings take the first number. Unparseable
    → None (caller treats as unknown, honest).
    """
    if not version_text:
        return None
    m = re.search(r'version\s+"?([0-9]+)(?:\.([0-9]+))?', version_text)
    if not m:
        return None
    first, second = int(m.group(1)), m.group(2)
    if first == 1 and second is not None:   # JEP 223 旧格式: 1.8.0 → 8
        return int(second)
    return first


def _find_java() -> tuple[str | None, str | None, int | None]:
    """定位 java 并取版本: env 覆盖 → JAVA_HOME → PATH。返回 (路径, 版本串, 主版本)。"""
    java = os.environ.get(JAVA_PATH_ENV) or shutil.which("java")
    if not java and os.environ.get("JAVA_HOME"):
        cand = Path(os.environ["JAVA_HOME"]) / "bin" / "java"
        if cand.is_file():
            java = str(cand)
    if not java:
        return None, None, None
    try:
        # 注意: java -version 打印到 stderr(Java 历史行为), 必须 capture stderr。
        # `java -version` prints to stderr (historical Java behavior).
        proc = subprocess.run(
            [java, "-version"], capture_output=True, text=True, timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return java, None, None
    out = (proc.stderr or "") + (proc.stdout or "")
    major = parse_java_major(out)
    return java, out.strip().splitlines()[0] if out.strip() else None, major


def _find_jar() -> Path | None:
    """定位 Audiveris jar: 环境变量优先, 其后有界候选 glob(无全盘扫描)。"""
    env_path = os.environ.get(JAR_PATH_ENV)
    if env_path:
        p = Path(env_path).expanduser()
        return p if p.is_file() else None
    for pattern in _JAR_GLOB_CANDIDATES:
        for h in sorted(_glob.glob(pattern)):
            return Path(h)
    launcher = shutil.which("audiveris") or shutil.which("Audiveris")
    if launcher:
        return Path(launcher)      # 官方启动脚本(自含 jar 定位)也视作可用入口
    return None


def _required_java_major() -> int:
    raw = os.environ.get(MIN_JAVA_ENV)
    if raw and raw.strip().isdigit():
        return int(raw.strip())
    return JAVA_REQUIRED_MAJOR_DEFAULT


def probe_capability() -> AudiverisCapability:
    """运行时诚实探测: java + jar 就绪则 available=True, 否则 BLOCKED + 缺失清单。

    Honest runtime capability probe. Returns BLOCKED with an explicit missing
    list (java version mismatch / jar absent) — never a fabricated success.
    """
    required = _required_java_major()
    java_path, java_ver, java_major = _find_java()
    jar = _find_jar()
    jar_search = tuple(_JAR_GLOB_CANDIDATES) + (f"env:{JAR_PATH_ENV}",)

    missing: list[str] = []
    if java_path is None:
        missing.append(f"java runtime not found (env {JAVA_PATH_ENV} / PATH / JAVA_HOME)")
    elif java_major is None:
        missing.append(f"java found at {java_path} but version unparseable")
    elif java_major < required:
        missing.append(
            f"java major {java_major} < required {required} "
            f"(source gradle.properties theMinJavaVersion={JAVA_REQUIRED_MAJOR_DEFAULT}; "
            f"override via env {MIN_JAVA_ENV} if your Audiveris build targets older Java)"
        )
    if jar is None:
        missing.append(
            "Audiveris jar/binary not found (no built artifact on this node; "
            f"set env {JAR_PATH_ENV} to a built Audiveris-*.jar or install the "
            "official binary distribution)"
        )

    available = not missing
    if available:
        reason = (f"ready: java {java_major} at {java_path}, jar {jar}")
    elif java_path is None and jar is None:
        reason = "BLOCKED: no java runtime and no Audiveris jar on this node"
    else:
        reason = f"BLOCKED: {len(missing)} missing asset(s) for OMR recognition"
    return AudiverisCapability(
        engine_id=ENGINE_ID,
        display_name=DISPLAY_NAME,
        category="omr",
        license="AGPL-3.0 (isolated subprocess, not linked in-process)",
        java_required_major=required,
        java_path=java_path,
        java_version_str=java_ver,
        java_major=java_major,
        jar_path=str(jar) if jar else None,
        jar_search_paths=jar_search,
        available=available,
        missing=missing,
        status_reason=reason,
        install_hint=(
            "Install JDK >= 25 (or official Audiveris binary bundle with bundled JRE), "
            "build with ./gradlew, then set VIOLINSENSE_AUDIVERIS_JAR to the jar path. "
            "AGPL-3.0: keep the CLI isolated as a subprocess per THIRD_PARTY_LICENSES.md."
        ),
    )


def capability_as_dict() -> dict:
    """JSON 安全能力字典(JSON-safe capability dict)。"""
    return asdict(probe_capability())


def _discover_musicxml(output_dir: Path) -> Path:
    """在输出目录做有界扫描并以根元素校验, 命中唯一 MusicXML。

    Bounded scan of the output dir; a candidate counts only if its root
    element is score-partwise/score-timewise (excludes Audiveris book.xml
    internals). Deterministic: newest mtime wins, name as tiebreaker.
    """
    seen = 0
    candidates: list[tuple[float, str, Path]] = []
    for dirpath, _dirnames, filenames in os.walk(output_dir):
        for name in filenames:
            seen += 1
            if seen > _MAX_SCAN_FILES:
                raise AudiverisEngineError(
                    f"output dir scan exceeded {_MAX_SCAN_FILES} files — aborting "
                    f"MusicXML discovery in {output_dir}"
                )
            if not name.lower().endswith(".xml") or name == _BOOK_INTERNALS_NAME:
                continue
            p = Path(dirpath) / name
            try:
                root = ET.parse(p).getroot()
            except ET.ParseError:
                continue
            tag = root.tag.split("}")[-1]     # 兼容带命名空间的根元素
            if tag in _MUSICXML_ROOTS:
                candidates.append((p.stat().st_mtime, name, p))
    if not candidates:
        raise AudiverisEngineError(
            f"no MusicXML (score-partwise/score-timewise) found in {output_dir} "
            "after a successful-looking run — honest failure, no fabricated output"
        )
    candidates.sort(reverse=True)
    return candidates[0][2]


def recognize(input_path: str | Path, output_dir: str | Path,
              timeout_sec: int = _DEFAULT_TIMEOUT_SEC) -> OMRRecognizeResult:
    """运行 OMR 识别: 上传文件 → Audiveris CLI(子进程) → MusicXML → MusicIR。

    Run full recognition. Raises AudiverisUnavailableError when the capability
    gate fails (structured missing list) and AudiverisEngineError when the
    engine runs but fails (honest error, no fabricated output).

    参数 / Parameters:
        input_path: 受控目录下的 PDF/PNG/JPG 输入(由调用方保证来源)
        output_dir: Audiveris -output 输出目录(必须已存在)
        timeout_sec: 子进程总超时(默认 900s, 纵深防御)
    """
    cap = probe_capability()
    if not cap.available:
        raise AudiverisUnavailableError(cap)

    src = Path(input_path).resolve()
    if not src.is_file():
        raise AudiverisEngineError(f"input file not found: {src}")
    out_dir = Path(output_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    cmd = [cap.java_path, "-Djava.awt.headless=true", "-jar", cap.jar_path,
           "-batch", "-export", "-output", str(out_dir), str(src)]
    t0 = time.monotonic()
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout_sec,
            check=False, cwd=str(out_dir),
        )
    except subprocess.TimeoutExpired as exc:
        raise AudiverisEngineError(
            f"Audiveris timed out after {timeout_sec}s", returncode=None,
            stderr_excerpt=(exc.stderr or "")[:_STDERR_EXCERPT],
        ) from exc
    duration = time.monotonic() - t0
    if proc.returncode != 0:
        raise AudiverisEngineError(
            f"Audiveris exited {proc.returncode}; see stderr excerpt",
            returncode=proc.returncode,
            stderr_excerpt=(proc.stderr or "")[-_STDERR_EXCERPT:],
        )

    xml_path = _discover_musicxml(out_dir)
    xml_text = xml_path.read_text(encoding="utf-8", errors="replace")

    # 复用仓库统一 MusicXML→MusicIR 转换器(与 /scores 导入同实现; 纯 stdlib)
    # Reuse the repo-unified MusicXML→MusicIR converter (pure stdlib).
    from musicir.converters.musicxml import musicxml_to_musicir

    doc = musicxml_to_musicir(xml_text, doc_id=f"omr_{src.stem}")
    n_events = sum(len(p.events) for p in doc.parts)
    if n_events == 0:
        # 诚实边界: 识别"成功"但零音符 → 视为引擎失败(通常是空白页/无法识别)
        # Zero notes after a "successful" run is treated as engine failure.
        raise AudiverisEngineError(
            "Audiveris produced MusicXML with zero note/rest events "
            "(likely blank or unrecognized input)",
            returncode=proc.returncode,
            stderr_excerpt=(proc.stderr or "")[-_STDERR_EXCERPT:],
        )
    return OMRRecognizeResult(
        musicxml_text=xml_text,
        musicir=doc.to_dict(),
        xml_path=str(xml_path),
        returncode=proc.returncode,
        duration_sec=round(duration, 3),
    )
