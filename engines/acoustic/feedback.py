"""ViolinSense teaching feedback (V0.2).

Turns a PitchSummary + target into a short bilingual (en/zh) verdict.
Vibrato is reported as expressive technique, not intonation error.
"""
from __future__ import annotations

from dataclasses import dataclass

from engines.acoustic.pitch import PitchSummary


@dataclass
class Verdict:
    band: str          # excellent | good | developing | needs_work | no_pitch
    en: str
    zh: str


def _band(median_abs_cents: float | None) -> str:
    if median_abs_cents is None:
        return "no_pitch"
    if median_abs_cents <= 5:
        return "excellent"
    if median_abs_cents <= 15:
        return "good"
    if median_abs_cents <= 30:
        return "developing"
    return "needs_work"


_BAND_EN = {
    "excellent": "Excellent intonation center — within 5 cents of the target.",
    "good": "Good intonation center — within 15 cents of the target.",
    "developing": "Developing intonation — the center drifts 15-30 cents from the target.",
    "needs_work": "Intonation needs work — the center is more than 30 cents off the target.",
    "no_pitch": "No stable pitch was detected. Try a quieter room and hold a steady note.",
}
_BAND_ZH = {
    "excellent": "音准中心极佳——与目标音偏差在 5 音分以内。",
    "good": "音准中心良好——与目标音偏差在 15 音分以内。",
    "developing": "音准仍在建立——中心偏离目标音 15-30 音分。",
    "needs_work": "音准需要加强——中心偏离目标音超过 30 音分。",
    "no_pitch": "未检测到稳定音高。请尝试在较安静的环境中保持稳定长音。",
}


def make_feedback(summary: PitchSummary, target_note: str) -> Verdict:
    """Build the bilingual verdict. Vibrato, when detected, is acknowledged."""
    band = _band(
        abs(summary.median_cents_error)
        if summary.median_cents_error is not None
        else None
    )
    en = _BAND_EN[band]
    zh = _BAND_ZH[band]

    if summary.vibrato_detected:
        rate = summary.vibrato_rate_hz or 0.0
        extent = summary.vibrato_extent_cents or 0.0
        en += (
            f" Vibrato detected ({rate:.1f} Hz, ~{extent:.0f} cents peak-to-peak) — "
            "your intonation center is judged separately from the vibrato motion."
        )
        zh += (
            f"检测到揉弦(约 {rate:.1f} Hz,峰峰幅度约 {extent:.0f} 音分)"
            "——音准评估已将揉弦波动与音准中心分开判断。"
        )
    elif band in ("excellent", "good"):
        en += " Steady tone — next step: try adding a gentle vibrato on sustained notes."
        zh += "声音很稳——下一步可以尝试在长音上加入轻微的揉弦。"

    if summary.voiced_ratio < 0.3 and band != "no_pitch":
        en += f" Only {summary.voiced_ratio:.0%} of frames were voiced; play closer to the microphone."
        zh += f"仅有 {summary.voiced_ratio:.0%} 的时间检测到有效音高,请靠近麦克风演奏。"

    if summary.median_cents_error is not None and band not in ("no_pitch",):
        direction = "sharp" if summary.median_cents_error > 0 else "flat"
        en += f" Center: {abs(summary.median_cents_error):.0f} cents {direction} of {target_note}."
        direction_zh = "偏高" if summary.median_cents_error > 0 else "偏低"
        zh += f"当前音准中心较 {target_note} {direction_zh}约 {abs(summary.median_cents_error):.0f} 音分。"
    return Verdict(band=band, en=en, zh=zh)
