"""Audiveris 真实 OMR 识别测试: 上游示例乐谱 PNG → MusicXML → MusicIR。

[V1.0 工作流 P 尽力项] 前置条件(全部真实构建, 非伪造):
  - JDK 25 = ~/miniconda3/envs/jdk25(conda-forge openjdk=25.0.5.1)
  - jar = gradle :app:installDist 产物 app/build/install/app/lib/audiveris.jar
    (构建 job 51473261 BUILD SUCCESSFUL; 源码树补 git 元数据以过 :app:getCommit)
  - 示例乐谱 = 上游自带 data/examples/cucaracha.png(公开样例, 非仓库伪造)

真实 OMR recognition test using an upstream-shipped example score PNG. Exit
code 0 only when MusicXML with note events is actually produced and parsed
into MusicIR; every failure mode exits non-zero with the stderr excerpt.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from engines.omr import audiveris_adapter  # noqa: E402

SAMPLE = Path(os.environ.get(
    "VIOLINSENSE_AUDIVERIS_SAMPLE",
    str(Path.home() / "violinsense/external/extracted/audiveris-master"
        "/audiveris-master/data/examples/cucaracha.png"),
))
OUT_RUNS = REPO / "runs/omr_audiveris"
OUT_RESULTS = REPO / "benchmarks/results/audiveris_omr_real.json"


def run() -> int:
    report: dict = {
        "task": "audiveris real OMR recognition (V1.0 workflow P, best effort)",
        "sample": str(SAMPLE),
        "job_id": os.environ.get("SLURM_JOB_ID"),
    }
    OUT_RUNS.mkdir(parents=True, exist_ok=True)
    OUT_RESULTS.parent.mkdir(parents=True, exist_ok=True)

    cap = audiveris_adapter.probe_capability()
    report["capability"] = {
        "java": cap.java_version_str, "java_major": cap.java_major,
        "jar": cap.jar_path, "available": cap.available,
        "missing": cap.missing,
    }
    print("capability:", json.dumps(report["capability"], ensure_ascii=False),
          flush=True)
    if not cap.available:
        report["status"] = "BLOCKED"
        OUT_RESULTS.write_text(json.dumps(report, indent=1, ensure_ascii=False))
        print("WROTE", OUT_RESULTS)
        return 1
    if not SAMPLE.is_file():
        report["status"] = "FAILED"
        report["reason"] = f"sample score not found: {SAMPLE}"
        OUT_RESULTS.write_text(json.dumps(report, indent=1, ensure_ascii=False))
        print("WROTE", OUT_RESULTS)
        return 1

    t0 = time.monotonic()
    try:
        result = audiveris_adapter.recognize(SAMPLE, OUT_RUNS / "out")
    except audiveris_adapter.AudiverisEngineError as exc:
        report["status"] = "FAILED"
        report["stage"] = "recognition"
        report["returncode"] = exc.returncode
        report["stderr_excerpt"] = exc.stderr_excerpt[-1500:]
        report["wall_sec"] = round(time.monotonic() - t0, 1)
        OUT_RESULTS.write_text(json.dumps(report, indent=1, ensure_ascii=False))
        print("FAILED:", str(exc)[:300], flush=True)
        print("WROTE", OUT_RESULTS)
        return 1
    except audiveris_adapter.AudiverisUnavailableError as exc:
        report["status"] = "BLOCKED"
        report["reason"] = str(exc)[:400]
        OUT_RESULTS.write_text(json.dumps(report, indent=1, ensure_ascii=False))
        print("WROTE", OUT_RESULTS)
        return 1

    parts = result.musicir.get("parts", [])
    n_notes = sum(1 for p in parts for e in p.get("events", [])
                  if e.get("kind") == "note")
    report.update({
        "status": "OK",
        "duration_sec": result.duration_sec,
        "xml_path": result.xml_path,
        "n_parts": len(parts),
        "n_events": sum(len(p.get("events", [])) for p in parts),
        "n_notes": n_notes,
        "musicxml_root_present": "<score-partwise" in result.musicxml_text
                                 or "score-partwise" in result.musicxml_text,
    })
    (OUT_RUNS / "cucaracha_musicxml.xml").write_text(
        result.musicxml_text, encoding="utf-8")
    OUT_RESULTS.write_text(json.dumps(report, indent=1, ensure_ascii=False))
    print("OK:", json.dumps({k: report[k] for k in
                             ("duration_sec", "n_parts", "n_notes")} ,
                            ensure_ascii=False), flush=True)
    print("WROTE", OUT_RESULTS)
    return 0 if n_notes > 0 else 1


if __name__ == "__main__":
    sys.exit(run())
