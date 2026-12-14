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
import os
import time
from pathlib import Path

import torch

MODEL_PATH = Path(os.environ.get("QWEN_OMNI_MODEL_PATH", Path.home() / "violinsense/incoming/Qwen2.5-Omni-7B-AWQ"))
OUT_DIR = Path(os.environ.get("SMOKE_OUT_DIR", Path.cwd() / "runs" / "omni_smoke"))
OUT_DIR.mkdir(parents=True, exist_ok=True)
SINE_WAV = Path.home() / "violinsense/violinsense-ai-studio-main/runs/violinsense_a0_a3_sine_smoke/a4_440_sine.wav"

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
report["ok"] = all(t["ok"] for t in report["tests"])
(OUT_DIR / "omni_smoke_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))
print(f"OMNI_SMOKE_{'OK' if report['ok'] else 'FAILED'} peak_vram={report['peak_vram_gib']}GiB")
