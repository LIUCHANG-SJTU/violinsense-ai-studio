"""ViolinSense-Transcribe 评价协议(P0 修正版)。

V1.1 的两个致命评价错误在此封堵:
  1. mir_eval.transcription 要求音高为 **Hz**(默认匹配容差 50 cents);
     直接传 MIDI 编号会把 60/61 当成 60/61 Hz(半音距仅 ~28.6 cents),
     相邻半音可能被判为同一音符 — 全部指标作废。统一经 midi_to_hz 转换。
  2. MIDI 0 的 Hz = 8.176 Hz, 恒为正 — **MIDI 0 是合法音高, 不得丢弃**
     (上一版按 pitch>0 过滤 MIDI 编号是错的)。

协议(评审指定):
  - onset F1: offset_ratio=None
  - onset-offset F1: offset_ratio=0.2, offset_min_tolerance=0.05
  - onset_tolerance=0.05 s, 音高匹配容差默认 50 cents(Hz 域)
  - 附 TP/FP/FN(事件级)与逐项计数

Evaluation protocol (P0-corrected): pitches are converted MIDI→Hz before
mir_eval; MIDI 0 stays legal (8.18 Hz > 0). Dual F1s (onset-only and
onset+offset) plus event counts, exactly as specified in the review.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


def midi_to_hz(midi) -> np.ndarray:
    """MIDI 编号 → 频率 Hz: f(m) = 440 × 2^((m-69)/12)。MIDI 0 → 8.176 Hz 合法。"""
    return 440.0 * np.power(2.0, (np.asarray(midi, dtype=float) - 69.0) / 12.0)


@dataclass
class TranscriptionScores:
    onset_precision: float
    onset_recall: float
    onset_f1: float
    onset_offset_f1: float
    true_positives: int
    false_positives: int
    false_negatives: int
    n_ref: int
    n_est: int

    def as_dict(self) -> dict:
        return {
            "onset_precision": round(self.onset_precision, 4),
            "onset_recall": round(self.onset_recall, 4),
            "onset_f1": round(self.onset_f1, 4),
            "onset_offset_f1": round(self.onset_offset_f1, 4),
            "tp": self.true_positives,
            "fp": self.false_positives,
            "fn": self.false_negatives,
            "n_ref": self.n_ref,
            "n_est": self.n_est,
        }


def transcription_metrics(
    ref_pitches_midi,
    ref_onsets,
    ref_offsets,
    est_pitches_midi,
    est_onsets,
    est_offsets,
    onset_tolerance: float = 0.05,
    offset_ratio: float | None = None,
    offset_min_tolerance: float = 0.05,
) -> TranscriptionScores:
    """单一协议封装: MIDI→Hz 转换后调用 mir_eval.transcription。

    offset_ratio=None → onset-only F1; offset_ratio=0.2 → onset-offset F1
    (评审指定的双指标协议)。
    """
    import mir_eval

    ref_p = midi_to_hz(ref_pitches_midi)
    est_p = midi_to_hz(est_pitches_midi)
    ref_iv = np.column_stack([np.asarray(ref_onsets, dtype=float),
                              np.asarray(ref_offsets, dtype=float)]) if len(ref_pitches_midi) else np.empty((0, 2))
    est_iv = np.column_stack([np.asarray(est_onsets, dtype=float),
                              np.asarray(est_offsets, dtype=float)]) if len(est_pitches_midi) else np.empty((0, 2))

    p, r, f, _ = mir_eval.transcription.precision_recall_f1_overlap(
        ref_iv, ref_p, est_iv, est_p,
        onset_tolerance=onset_tolerance,
        offset_ratio=offset_ratio,
        offset_min_tolerance=offset_min_tolerance,
    )
    # 事件级 TP/FP/FN(与 onset 匹配同口径): TP = est 中被匹配上的数量
    if len(est_p) and len(ref_p):
        matching = mir_eval.transcription.match_notes(
            est_iv, est_p, ref_iv, ref_p,
            onset_tolerance=onset_tolerance,
            offset_ratio=offset_ratio,
            offset_min_tolerance=offset_min_tolerance,
        )
        tp = len(matching)
    else:
        tp = 0
    fp = len(est_p) - tp
    fn = len(ref_p) - tp
    return TranscriptionScores(float(p), float(r), float(f), 0.0,
                               tp, fp, fn, len(ref_p), len(est_p))


def dual_protocol_scores(ref_events: list[dict], est_events: list[dict]) -> dict:
    """评审指定的双 F1 协议: onset F1 + onset-offset F1(事件字典列表)。

    事件字典字段: pitch_midi, onset_sec, offset_sec。
    返回 onset_f1 / onset_offset_f1 / tp / fp / fn / 完美性检查字段。
    """
    rp = [e["pitch_midi"] for e in ref_events]
    ro = [e["onset_sec"] for e in ref_events]
    rof = [e["offset_sec"] for e in ref_events]
    ep = [e["pitch_midi"] for e in est_events]
    eo = [e["onset_sec"] for e in est_events]
    eof = [e["offset_sec"] for e in est_events]

    onset = transcription_metrics(rp, ro, rof, ep, eo, eof,
                                  offset_ratio=None)
    with_offset = transcription_metrics(rp, ro, rof, ep, eo, eof,
                                        offset_ratio=0.2,
                                        offset_min_tolerance=0.05)
    return {
        **onset.as_dict(),
        "onset_offset_f1": round(with_offset.onset_f1, 4),
    }
