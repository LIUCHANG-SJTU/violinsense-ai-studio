"""P1-6.1 Basic Pitch 真实推理适配器测试: 音频 → MIDI → MusicIR。

使用源码自带的 ICASSP 2022 ONNX 权重(CPU 可跑, 无需 TensorFlow)。
合成受控音频: 单音 A4 与 C 大调三和弦(复音) — ground truth 明确。
只测受控信号, 不冒充真实演奏转谱性能。
真实产出: .wav / .mid / MusicIR JSON, 全部落盘供人工复核。

Basic Pitch real-inference adapter test using the bundled ICASSP 2022 ONNX
weights (CPU, no TensorFlow). Synthetic controlled audio with known notes;
results make no claim about real-performance transcription quality.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
BP_SRC = Path.home() / "violinsense/external/extracted/basic-pitch-main/basic-pitch-main"
sys.path.insert(0, str(BP_SRC))

SR = 22050
OUT = REPO / "runs/basic_pitch_adapter"
OUT.mkdir(parents=True, exist_ok=True)

report: dict = {"checks": []}


def check(name: str, ok: bool, detail: str = ""):
    report["checks"].append({"name": name, "ok": bool(ok), "detail": str(detail)[:220]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name} {str(detail)[:140]}", flush=True)


def note_hz(midi: int) -> float:
    return 440.0 * 2.0 ** ((midi - 69) / 12)


def synth(notes: list[int], dur: float, amp: float = 0.15) -> np.ndarray:
    """简单加法合成(含一次谐波, 更接近乐器音色)/ additive synth + 1 harmonic."""
    t = np.arange(int(SR * dur), dtype=np.float64) / SR
    y = np.zeros_like(t)
    for m in notes:
        f = note_hz(m)
        y += amp * (np.sin(2 * np.pi * f * t) + 0.35 * np.sin(2 * np.pi * 2 * f * t))
    peak = np.abs(y).max() or 1.0
    return (y / peak * amp).astype(np.float32)


def midi_notes_from_bytes(data: bytes) -> set[int]:
    import pretty_midi

    pm = pretty_midi.PrettyMIDI(io := __import__("io").BytesIO(data))
    return {int(n.pitch) for inst in pm.instruments for n in inst.notes}


def run() -> int:
    # 0. 导入官方推理 API(确认 ONNX 后端可用、TensorFlow 不在依赖里)
    try:
        from basic_pitch import ICASSP_2022_MODEL_PATH
        from basic_pitch.inference import predict

        check("import_basic_pitch", True, f"model_path={ICASSP_2022_MODEL_PATH.name}")
    except Exception as e:
        check("import_basic_pitch", False, f"{type(e).__name__}: {e}")
        report["ok"] = False
        (OUT / "report.json").write_text(json.dumps(report, indent=1))
        return 1

    # 1. 单音 A4(ground truth: MIDI 69)
    y = synth([69], 1.5)
    wav1 = OUT / "a4_solo.wav"
    sf.write(wav1, y, SR)
    t0 = time.perf_counter()
    _model_out, midi_data1, _events = predict(str(wav1))
    dt1 = time.perf_counter() - t0
    bytes1 = midi_data1.write(OUT / "a4_solo.mid")
    notes1 = midi_notes_from_bytes((OUT / "a4_solo.mid").read_bytes())
    check("solo_a4_detected", 69 in notes1,
          f"notes={sorted(notes1)} wav={wav1.name} inference={dt1:.2f}s")

    # 2. C 大调三和弦复音(C4=60, E4=64, G4=67)
    y2 = synth([60, 64, 67], 1.5)
    wav2 = OUT / "cmaj_chord.wav"
    sf.write(wav2, y2, SR)
    _mo, _md, _ev = predict(str(wav2))
    bytes2 = _md.write(OUT / "cmaj_chord.mid")
    notes2 = midi_notes_from_bytes((OUT / "cmaj_chord.mid").read_bytes())
    hit = {60, 64, 67} & notes2
    check("chord_polyphony_detected", len(hit) >= 2,
          f"expected={{60,64,67}} got={sorted(notes2)} hits={sorted(hit)}")

    # 3. MIDI bytes → MusicIR(真实转换, 非伪造)
    from musicir.converters.midi import midi_bytes_to_musicir

    doc = midi_bytes_to_musicir((OUT / "cmaj_chord.mid").read_bytes(), title="Cmaj chord")
    doc_mids = {e.midi for e in doc.parts[0].events if getattr(e, "midi", None)}
    check("midi_to_musicir_roundtrip", len(doc.parts) >= 1 and bool(doc_mids),
          f"events={len(doc.parts[0].events)} mids={sorted(doc_mids)[:8]}")
    (OUT / "cmaj_chord_musicir.json").write_text(doc.to_json() if hasattr(doc, "to_json") else json.dumps(doc.to_dict()))

    report["ok"] = all(c["ok"] for c in report["checks"])
    report["runtime_sec"] = {"solo": round(dt1, 2)}
    (OUT / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))
    print(f"BASIC_PITCH_ADAPTER_{'OK' if report['ok'] else 'FAILED'}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(run())
