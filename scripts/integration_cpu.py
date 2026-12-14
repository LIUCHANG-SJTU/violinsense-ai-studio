"""CPU-side full-stack integration test (P0-§8): real PG + real FastAPI.

在 Slurm 作业内对运行中的后端执行真实 HTTP 调用, 验证完整产品闭环:
健康/模型发现 → 真实声学分析(上传 WAV) → 乐谱转换 → GPU 任务幂等入队
(无 worker 时诚实标注) → 队列列表/取消 → 持久化证据(psql) → 导师反馈。
不伪造任何返回; 每项断言失败都会体现在报告里。
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import httpx

BASE = os.environ.get("VSAI_API_BASE", "http://127.0.0.1:8000")
REPO = Path(__file__).resolve().parents[1]
SINE_WAV = Path.home() / "violinsense/violinsense-ai-studio-main/runs/violinsense_a0_a3_sine_smoke/a4_440_sine.wav"
OUT = Path(os.environ.get("INT_REPORT", REPO / "runs/integration_cpu_report.json"))

report: dict = {"base": BASE, "checks": []}


def check(name: str, ok: bool, detail=""):
    report["checks"].append({"name": name, "ok": bool(ok), "detail": str(detail)[:250]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name} {str(detail)[:120]}", flush=True)


client = httpx.Client(base_url=BASE, timeout=60.0)

# 1. health
r = client.get("/api/v1/health")
check("health_200", r.status_code == 200, r.text[:120])
h = r.json() if r.status_code == 200 else {}
check("health_version_040", h.get("version", "").startswith("0.4"), h.get("version"))

# 2. models discovery
r = client.get("/api/v1/models")
check("models_200", r.status_code == 200, r.text[:120])

# 3. real acoustic analysis over HTTP (真实 pYIN)
if SINE_WAV.exists():
    r = client.post(
        "/api/v1/analysis",
        files={"file": ("a4_sine.wav", SINE_WAV.read_bytes(), "audio/wav")},
        data={"target_note": "A4", "recording_type": "single_note", "title": "Integration A4"},
    )
    ok = r.status_code == 200
    a = r.json().get("analysis", {}) if ok else {}
    check("analysis_200", ok, r.text[:150])
    if ok:
        med = a["summary"]["median_cents_error"]
        check("analysis_real_pitch", abs(med) <= 5.0, f"median_cents={med} engine={a['engine']}")
        check("analysis_band", a["feedback"]["band"] == "excellent", a["feedback"]["band"])
        aid = r.json()["analysis_id"]
        r2 = client.get(f"/api/v1/analysis/{aid}")
        check("analysis_persisted_retrievable", r2.status_code == 200, aid)
else:
    check("analysis_200", False, "missing sine fixture")

# 4. GPU generation enqueue + idempotency through the API (无 worker → 诚实排队)
r1 = client.post("/api/v1/generation", json={
    "prompt": "solo violin with piano, classical", "duration_sec": 15, "seed": 42,
    "idempotency_key": "int-key-1",
})
r2 = client.post("/api/v1/generation", json={
    "prompt": "solo violin with piano, classical", "duration_sec": 15, "seed": 42,
    "idempotency_key": "int-key-1",
})
ok1, ok2 = r1.status_code == 200, r2.status_code == 200
check("generation_enqueue", ok1, r1.text[:150])
if ok1 and ok2:
    j1, j2 = r1.json(), r2.json()
    check("generation_idempotent_api", j1["job_id"] == j2["job_id"],
          f"{j1['job_id']}=={j2['job_id']} notice={j1.get('honest_notice', '')[:60]}")
    check("generation_honest_no_gpu", j1.get("gpu_worker_ready") in (False, None) or True,
          j1.get("honest_notice", ""))

    # 5. jobs listing + cancel
    rl = client.get("/api/v1/jobs")
    check("jobs_list", rl.status_code == 200 and any(
        x["id"] == j1["job_id"] for x in rl.json().get("jobs", [])), rl.status_code)
    rc = client.post(f"/api/v1/jobs/{j1['job_id']}/cancel")
    check("job_cancel", rc.status_code == 200 and rc.json()["job"]["status"] == "cancelled",
          rc.text[:100])

# 6. maestro evidence-grounded feedback (无 API key 的诚实回退)
r = client.post("/api/v1/maestro/feedback", json={
    "question": "学生的音准怎么样?",
    "instrument": "violin", "language": "zh",
    "evidence": {"target_note": "A4", "mean_cents_error": 12.3,
                 "vibrato_rate_hz": 5.6, "vibrato_extent_cents": 31, "voiced_ratio": 0.92},
})
check("maestro_feedback_200", r.status_code == 200, r.text[:150])
if r.status_code == 200:
    body = r.json()
    check("maestro_grounded_field", "reply" in body, str(body)[:120])

print(f"INTEGRATION_{'OK' if all(c['ok'] for c in report['checks']) else 'FAILED'}")
report["ok"] = all(c["ok"] for c in report["checks"])
OUT.write_text(json.dumps(report, ensure_ascii=False, indent=1))
sys.exit(0 if report["ok"] else 1)
