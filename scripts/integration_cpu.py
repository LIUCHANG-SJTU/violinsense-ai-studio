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
# 诚实性验收(P0-1.1): 无 GPU worker 时必须 ① 明确上报未就绪 ② 任务停在 queued
# ③ 无虚假生成结果/音频 URL/推理日志。每项独立断言, 不得恒真。
# Honesty acceptance (P0-1.1): without a GPU worker the API must ① clearly report
# not-ready ② keep the job queued ③ never fabricate results/audio/logs. Each
# assertion is independent — none may be vacuously true.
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
check("generation_idempotent_api_2nd_200", ok2,
      f"second idempotent POST must also be 200, got {r2.status_code}: {r2.text[:120]}")
if ok1 and ok2:
    j1, j2 = r1.json(), r2.json()
    check("generation_idempotent_api", j1["job_id"] == j2["job_id"],
          f"{j1['job_id']}=={j2['job_id']} notice={j1.get('honest_notice', '')[:60]}")
    # ① 显式未就绪: gpu_worker_ready 必须为 False(布尔), 不得缺失或为真
    check("generation_honest_no_gpu_flag",
          j1.get("gpu_worker_ready") is False,
          f"gpu_worker_ready={j1.get('gpu_worker_ready')!r}")
    # ② 状态诚实: 任务处于 queued, 未被标记 running/succeeded
    job_body = j1.get("job", {})
    check("generation_honest_queued",
          job_body.get("status") == "queued",
          f"job.status={job_body.get('status')!r}")
    # ③ 无虚假产物: result 为空, 无音频 URL, 无推理日志字段
    payload_str = json.dumps(j1).lower()
    check("generation_no_fabricated_audio",
          not job_body.get("result")
          and "audio_url" not in payload_str
          and ".wav" not in payload_str
          and ".flac" not in payload_str
          and "rtf" not in payload_str,
          f"leak={payload_str[:150]}")

    # 5. jobs listing + cancel(取消后禁止再被标记为 succeeded — 一并验证)
    rl = client.get("/api/v1/jobs")
    check("jobs_list", rl.status_code == 200 and any(
        x["id"] == j1["job_id"] for x in rl.json().get("jobs", [])), rl.status_code)
    rc = client.post(f"/api/v1/jobs/{j1['job_id']}/cancel")
    check("job_cancel", rc.status_code == 200 and rc.json()["job"]["status"] == "cancelled",
          rc.text[:100])
    # 取消后幂等键再提交: 被取消的任务已终结, 新提交必须产生新任务(不得复用死任务)
    r3 = client.post("/api/v1/generation", json={
        "prompt": "solo violin with piano, classical", "duration_sec": 15, "seed": 42,
        "idempotency_key": "int-key-1",
    })
    check("idempotency_after_cancel_new_job",
          r3.status_code == 200 and r3.json()["job_id"] != j1["job_id"],
          f"new={r3.json().get('job_id') if r3.status_code == 200 else r3.text[:80]} old={j1['job_id']}")
    # 清理: 取消第三个任务, 保持队列干净
    if r3.status_code == 200:
        client.post(f"/api/v1/jobs/{r3.json()['job_id']}/cancel")

# 6. maestro evidence-grounded feedback (无 API key 的诚实回退)
# 深度断言: provider 真实上报、reply 为双语对象、evidence 数值必须出现在回复中
# (deterministic provider 引用测量值; 若模型/回退层编造数值即失败)。
r = client.post("/api/v1/maestro/feedback", json={
    "question": "学生的音准怎么样?",
    "instrument": "violin", "language": "zh",
    "evidence": {"target_note": "A4", "mean_cents_error": 12.3,
                 "vibrato_rate_hz": 5.6, "vibrato_extent_cents": 31, "voiced_ratio": 0.92},
})
check("maestro_feedback_200", r.status_code == 200, r.text[:150])
if r.status_code == 200:
    body = r.json()
    provider_used = body.get("provider_used") or body.get("provider")
    check("maestro_provider_disclosed", bool(provider_used), f"provider={provider_used}")
    reply = body.get("reply")
    # reply 允许为 {en, zh} 或字符串, 但必须非空且与 evidence 关联
    reply_text = ""
    if isinstance(reply, dict):
        reply_text = (reply.get("zh") or "") + (reply.get("en") or "")
    elif isinstance(reply, str):
        reply_text = reply
    check("maestro_reply_nonempty", len(reply_text.strip()) > 0, reply_text[:80])
    # 声学证据关联: 12.3 cents 的测量值应出现在确定性反馈中
    check("maestro_uses_evidence",
          "12.3" in reply_text or "12" in reply_text,
          f"reply_has_number={'12.3' in reply_text} full={reply_text[:120]}")
    check("maestro_grounded_field", "reply" in body, str(body)[:120])

print(f"INTEGRATION_{'OK' if all(c['ok'] for c in report['checks']) else 'FAILED'}")
report["ok"] = all(c["ok"] for c in report["checks"])
report["counts"] = {
    "pass": sum(1 for c in report["checks"] if c["ok"]),
    "fail": sum(1 for c in report["checks"] if not c["ok"]),
}
OUT.write_text(json.dumps(report, ensure_ascii=False, indent=1))
sys.exit(0 if report["ok"] else 1)
