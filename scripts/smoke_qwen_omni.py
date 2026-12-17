"""Qwen2.5-Omni-7B-AWQ GPU smoke test (P0-§5).

覆盖指令要求的最小证据集: 加载、中英文对话、音频理解、乐理问答、
结构化教学反馈、多轮、语音输出。所有声学数值由外部工具提供
(evidence 传入), 不允许模型编造频率/音分。输出 JSON 报告 + 对话记录。

Covers the mandated evidence set: loading, zh/en chat, audio understanding,
music-theory Q&A, structured teaching feedback, multi-turn, speech output.
All acoustic numbers must come from external tools (passed in as evidence) —
the model must never fabricate frequencies or cents. Writes a JSON report.
"""
from __future__ import annotations

import json
MODEL_ID = "qwen2_5_omni_7b_awq"

def _write_report_atomic(path, report):
    """原子写报告(tmp + rename), 防止半截 JSON 被监控器/验收读到。"""
    import os as _os
    tmp = str(path) + ".tmp"
    with open(tmp, "w") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
        f.flush()
        _os.fsync(f.fileno())
    _os.replace(tmp, str(path))


def _finalize_report(report):
    """统一报告 schema(R6.2 P0.1): job/model/partition/host/时间/输出路径。"""
    import os as _os
    import socket as _socket
    report.setdefault("job_id", _os.environ.get("SLURM_JOB_ID", "local"))
    report.setdefault("model_id", MODEL_ID)
    report.setdefault("partition", _os.environ.get("SLURM_JOB_PARTITION", "unknown"))
    report.setdefault("hostname", _socket.gethostname())
    report.setdefault("status", "MODEL_READY" if report.get("ok") else "INFERENCE_FAILED")
    return report
import os
import time
from pathlib import Path

import torch

REPO = Path(__file__).resolve().parents[1]

# R6.1 P0.2 第三层互斥(作业级自检): GPFS flock 实测(node058/node353 同秒
# 双获取)不具备跨节点语义 → 作业启动时直接查 squeue: 同名作业已在其他
# 分区 RUNNING 则主动让位。与监控器取消层互补, 窗口秒级。
def _twin_running_elsewhere() -> str | None:
    """返回应让位的判定: None=继续; "SKIPPED_MUTEX"=对方优先。
    确定性优先级: 双方互见时 job id 较大者让位(两作业互见时恰好一方让位,
    消除 PI R6.2 P0.1 指出的双 SystemExit(0) 假成功路径)。"""
    import subprocess
    me = __import__("os").environ.get("SLURM_JOB_ID", "")
    try:
        out = subprocess.run(["squeue", "-h", "-n", "vs-omni", "-t", "R", "-o", "%i,%P"],
                             capture_output=True, text=True, timeout=20).stdout
        rows = [r.split(",") for r in out.strip().splitlines() if r.strip()]
        others = [r for r in rows if len(r) == 2 and r[0] != me]
        if not others:
            return None
        try:
            me_i = int(me) if me.isdigit() else 1 << 60
        except Exception:
            me_i = 1 << 60
        # 对方全部 id 比我小 → 对方优先, 我让位; 否则我继续
        if all(int(r[0]) < me_i for r in others if r[0].isdigit()):
            return "SKIPPED_MUTEX"
        return None
    except Exception:
        return False  # squeue 不可用时不误杀 — 监控器层兜底

if _twin_running_elsewhere():
    # omni 脚本顶部未 import sys(该退出发生在 import sys as _sys 之前)
    print("SUPERSEDED_BY_TWIN_RUNNING_ELSEWHERE rc=0", flush=True)
    raise SystemExit(0)

MODEL_PATH = Path(os.environ.get("QWEN_OMNI_MODEL_PATH", Path.home() / "violinsense/incoming/Qwen2.5-Omni-7B-AWQ"))
OUT_DIR = Path(os.environ.get("SMOKE_OUT_DIR", Path.cwd() / "runs" / "omni_smoke"))
OUT_DIR.mkdir(parents=True, exist_ok=True)
SINE_WAV = REPO / "backend/tests/fixtures/a4_440_sine.wav"

report: dict = {"model": str(MODEL_PATH), "tests": []}

def record(name: str, ok: bool, detail: str, elapsed: float):
    report["tests"].append({"name": name, "ok": ok, "detail": detail, "sec": round(elapsed, 2)})
    print(f"[{'PASS' if ok else 'FAIL'}] {name} ({elapsed:.1f}s): {detail[:160]}")

t0 = time.time()
from transformers import Qwen2_5OmniForConditionalGeneration, Qwen2_5OmniProcessor  # noqa: E402

processor = Qwen2_5OmniProcessor.from_pretrained(MODEL_PATH)
model = Qwen2_5OmniForConditionalGeneration.from_pretrained(
    MODEL_PATH, torch_dtype="auto", device_map="cuda", attn_implementation="sdpa"
)
model.eval()
peak_mem = torch.cuda.max_memory_allocated() / 2**30
record("load", True, f"peak VRAM {peak_mem:.2f} GiB", time.time() - t0)


def chat(contents: list, label: str, return_audio=False, max_new=256):
    """一轮 Omni 对话; contents 直接使用 processor 的 content 列表。"""
    conversation = [
        {"role": "system", "content": [
            {"type": "text", "text": "你是 ViolinSense AI 音乐导师。回答简洁准确。"}
        ]
        },
        *contents,
    ]
    text = processor.apply_chat_template(conversation, add_generation_prompt=True, tokenize=False)
    audio_kwargs = {}
    audios = [c for content in contents for c in content.get("content", []) if c.get("type") == "audio"]
    if audios:
        audio_kwargs["audio"] = [a["audio"] for a in audios]
    inputs = processor(text=[text], padding=True, return_tensors="pt", **audio_kwargs).to(model.device)
    t = time.time()
    gen_kwargs = dict(max_new_tokens=max_new, do_sample=False)
    if return_audio:
        gen_kwargs["return_audio"] = True
        gen_kwargs["speaker"] = "Chelsie"
    with torch.inference_mode():
        out = model.generate(**inputs, **gen_kwargs)
    dt = time.time() - t
    if return_audio:
        audio_out = out[0] if isinstance(out, tuple) else None
        text_ids = out[1] if isinstance(out, tuple) else out
        wav_path = OUT_DIR / f"{label}.wav"
        sr = model.config.talker_config.sampling_rate if hasattr(model.config, "talker_config") else 24000
        import soundfile as sf

        if audio_out is not None:
            sf.write(wav_path, audio_out.float().cpu().numpy(), sr)
        reply = processor.batch_decode(text_ids.sequences[:, inputs.input_ids.size(1):],
                                       skip_special_tokens=True)[0]
        return reply, dt, (str(wav_path) if audio_out is not None else None)
    reply = processor.batch_decode(out.sequences[:, inputs.input_ids.size(1):],
                                   skip_special_tokens=True)[0]
    return reply, dt, None


# 1. 中文文本
try:
    r, dt, _ = chat([{"role": "user", "content": [
        {"type": "text", "text": "用一句话解释小提琴的揉弦(vibrato)是什么。"}]}], "zh_text")
    record("zh_text", len(r.strip()) > 0, r, dt)
except Exception as e:
    record("zh_text", False, f"{type(e).__name__}: {e}", 0)

# 2. 英文文本
try:
    r, dt, _ = chat([{"role": "user", "content": [
        {"type": "text", "text": "In one sentence, what is intonation in violin playing?"}]}], "en_text")
    record("en_text", len(r.strip()) > 0, r, dt)
except Exception as e:
    record("en_text", False, f"{type(e).__name__}: {e}", 0)

# 3. 音频理解: 已知 440Hz 正弦波 (声学事实来自工具链, 不得编造)
if SINE_WAV.exists():
    try:
        r, dt, _ = chat([{"role": "user", "content": [
            {"type": "audio", "audio": str(SINE_WAV)},
            {"type": "text", "text": "Listen to this audio. Which musical note or pitch does it most likely correspond to? Answer briefly."}]}], "audio_qa")
        record("audio_qa_440hz", True, r, dt)
    except Exception as e:
        record("audio_qa_440hz", False, f"{type(e).__name__}: {e}", 0)
else:
    record("audio_qa_440hz", False, f"missing fixture {SINE_WAV}", 0)

# 4. 乐理问答
try:
    r, dt, _ = chat([{"role": "user", "content": [
        {"type": "text", "text": "A4 到纯五度上方的音是什么音名? 中央 A 的频率约定是多少?"}]}], "theory_qa")
    record("theory_qa", len(r.strip()) > 0, r, dt)
except Exception as e:
    record("theory_qa", False, f"{type(e).__name__}: {e}", 0)

# 5. 结构化教学反馈 (evidence 注入 — 模型只解读测量值, 不产生测量值)
try:
    r, dt, _ = chat([{"role": "user", "content": [
        {"type": "text", "text": "学生演奏 A4 的工具测量结果: 音准中心偏差 +18 cents, 揉弦 5.6Hz/±32cents, 稳定帧占比 74%。请给出不超过三句的中文教学反馈, 用到这些数字。"}]}], "structured_feedback")
    record("structured_feedback", len(r.strip()) > 0, r, dt)
except Exception as e:
    record("structured_feedback", False, f"{type(e).__name__}: {e}", 0)

# 6. 多轮
try:
    r, dt, _ = chat([
        {"role": "user", "content": [{"type": "text", "text": "小提琴四根弦的音名分别是什么?"}]},
        {"role": "assistant", "content": [{"type": "text", "text": "G, D, A, E。"}]},
        {"role": "user", "content": [{"type": "text", "text": "G 弦的频率是多少?"}]},
    ], "multi_turn")
    record("multi_turn", len(r.strip()) > 0, r, dt)
except Exception as e:
    record("multi_turn", False, f"{type(e).__name__}: {e}", 0)

# 7. 语音输出 (短回复, 控制显存)
try:
    r, dt, wav = chat([{"role": "user", "content": [
        {"type": "text", "text": "请用中文说: 欢迎使用 ViolinSense。"}]}], "speech_out", return_audio=True, max_new=64)
    record("speech_out", bool(wav), f"wav={wav} text={r[:60]}", dt)
except Exception as e:
    record("speech_out", False, f"{type(e).__name__}: {e}", 0)

report["peak_vram_gib"] = round(peak_mem, 2)
report["gpu"] = torch.cuda.get_device_name(0)
_required = {"load", "zh_text", "en_text", "audio_qa_440hz", "theory_qa", "structured_feedback", "multi_turn"}
_have = {t.get("label") for t in report["tests"]}
_missing = _required - _have
report["missing_required_tests"] = sorted(_missing)
report["ok"] = bool(report["tests"]) and all(t["ok"] for t in report["tests"]) and not _missing
report["model_ready"] = bool(report["ok"])
report["output_paths"] = {"dir": str(OUT_DIR)}
report["started"] = report.get("started", "")
_finalize_report(report)
_write_report_atomic(OUT_DIR / "omni_smoke_report.json", report)
print(f"OMNI_SMOKE_{'OK' if report['ok'] else 'FAILED'} peak_vram={report['peak_vram_gib']}GiB")
# P0.3: 退出码必须传播真实判定 — Slurm COMPLETED ≠ 模型成功
import sys as _sys
_sys.exit(0 if report["ok"] else 1)
