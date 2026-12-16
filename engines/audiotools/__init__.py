"""Audio tools engine (G1 / Instrument Doctor foundation).

纯 numpy + stdlib 信号统计工具; 不依赖 librosa/scipy, 无文件 IO。
Pure numpy + stdlib signal-statistics toolkit; no librosa/scipy, no file IO.

声学提示(acoustic hints)≠ 实体乐器诊断 — 结果仅描述录音信号本身。
Acoustic hints are not physical instrument diagnostics; they describe the
recorded signal only.
"""
from .analysis import analyze_audio, decay_envelope, tuning_deviation_cents

__all__ = ["analyze_audio", "decay_envelope", "tuning_deviation_cents"]
