"""ViolinSense-Ensemble: Deterministic Rule-Based Adaptive Accompaniment & Drill Planner.

确定性规则版自适应 MIDI 伴奏与薄弱小节练习推荐器（Research Track 03 基线）：
- 严格遵循实时跟随状态（tracking/paused/wrong_note/recovered）决定下一步伴奏调度
- 绝不拿离线生成的 ACE-Step 音频假装实时伴奏，实时层永远由确定性 MIDI 调度保证零漂移同步
"""
from __future__ import annotations

from dataclasses import dataclass

from engines.score_following.online_align import AlignmentStep


@dataclass
class AccompanimentDirective:
    action: str  # play_chord | hold_wait | soften_and_wait | resync_bar
    target_bpm: float
    velocity_scale: float
    chord_midis: list[int]
    note_en: str
    note_zh: str


def next_accompaniment_directive(
    step: AlignmentStep,
    nominal_bpm: float,
    key_root_midi: int = 57,  # A3
) -> AccompanimentDirective:
    """Map causal follower state to deterministic MIDI accompaniment control."""
    adapted_bpm = round(max(36.0, min(200.0, nominal_bpm * step.tempo_ratio)), 1)
    # Simple diatonic triad voicing anchored on current measure beat
    bar_idx = int(step.score_beats // 4) % 4
    prog_offsets = [0, 5, 7, 0]  # I - IV - V - I
    root = key_root_midi + prog_offsets[bar_idx]
    triad = [root, root + 4, root + 7]

    if step.state == "paused":
        return AccompanimentDirective(
            action="hold_wait",
            target_bpm=adapted_bpm,
            velocity_scale=0.0,
            chord_midis=[],
            note_en="Player hesitated — piano accompaniment paused and waiting on current beat.",
            note_zh="检测到演奏停顿——钢琴伴奏已自动等待在当前拍点。",
        )
    if step.state == "wrong_note":
        return AccompanimentDirective(
            action="soften_and_wait",
            target_bpm=adapted_bpm,
            velocity_scale=0.45,
            chord_midis=[root],
            note_en="Pitch mismatch detected — softened bass cue while awaiting recovery.",
            note_zh="检测到错音——已降低伴奏力度并给出低音参考，等待恢复。",
        )
    if step.state == "recovered":
        return AccompanimentDirective(
            action="resync_bar",
            target_bpm=adapted_bpm,
            velocity_scale=0.85,
            chord_midis=triad,
            note_en=f"Re-synchronized at beat {step.score_beats:.1f} ({adapted_bpm} BPM).",
            note_zh=f"已重新对齐至第 {step.score_beats:.1f} 拍（{adapted_bpm} BPM）。",
        )
    return AccompanimentDirective(
        action="play_chord",
        target_bpm=adapted_bpm,
        velocity_scale=0.8,
        chord_midis=triad,
        note_en=f"Tracking smoothly at {adapted_bpm} BPM.",
        note_zh=f"流畅跟随中（{adapted_bpm} BPM）。",
    )


def recommend_practice_drills(
    median_abs_cents: float,
    voiced_ratio: float,
    wrong_note_count: int = 0,
) -> list[dict]:
    """Generate transparent rule-based practice recommendations grounded in acoustic metrics."""
    drills: list[dict] = []
    if median_abs_cents > 12.0:
        drills.append({
            "id": "intonation_drone",
            "minutes": 10,
            "priority": "high",
            "en": f"Sustained open-string & drone intonation drill (current median error {median_abs_cents:.1f} cents).",
            "zh": f"长音与空弦持续音音准校准训练（当前中位偏差 {median_abs_cents:.1f} 音分）。",
        })
    if voiced_ratio < 0.7:
        drills.append({
            "id": "bow_contact",
            "minutes": 8,
            "priority": "medium",
            "en": f"Steady bow contact & tone continuity drill (voiced ratio {voiced_ratio:.0%}).",
            "zh": f"运弓贴弦稳定性与声音连续性训练（有效发声率 {voiced_ratio:.0%}）。",
        })
    if wrong_note_count > 0:
        drills.append({
            "id": "slow_loop",
            "minutes": 12,
            "priority": "high",
            "en": f"Loop problem measures at 70% tempo ({wrong_note_count} pitch mismatches detected).",
            "zh": f"将错音小节放慢至 70% 速度循环练习（检测到 {wrong_note_count} 处音高偏差）。",
        })
    if not drills:
        drills.append({
            "id": "expressive_vibrato",
            "minutes": 10,
            "priority": "normal",
            "en": "Intonation center is solid — work on vibrato width control and phrase shaping.",
            "zh": "音准中心稳定——建议进阶练习揉弦幅度控制与乐句强弱层次。",
        })
    return drills
