"""ViolinSense OMR(光学乐谱识别)包 — 工作流 G 交付。

Package exports for OMR engine adapters (workflow G). 上游引擎以隔离子进程
方式调用, 不在本进程内链接(AGPL 隔离边界, 见 THIRD_PARTY_LICENSES.md)。
Upstream engines are invoked via isolated subprocess — never linked in-process.
"""
from engines.omr.audiveris_adapter import (  # noqa: F401
    AudiverisCapability,
    AudiverisEngineError,
    AudiverisUnavailableError,
    OMRRecognizeResult,
    parse_java_major,
    probe_capability,
    recognize,
)
