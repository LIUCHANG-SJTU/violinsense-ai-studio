"""Unified Model Gateway: local SJTU GPU models + server-side BYOK + deterministic coach.

EN: Strict security boundary — API keys are read ONLY from server-side environment
variables (OPENAI_API_KEY, ANTHROPIC_API_KEY, GEMINI_API_KEY). Keys are never echoed
back to clients, logged, or bundled into frontend assets.
ZH: 统一模型网关：支持本地 GPU 模型与服务端 BYOK 外部大模型（仅从服务端环境变量读取密钥，
绝不回传、绝不写入前端）。在无 LLM 可用时提供基于声学证据的确定性规则教学反馈。
"""
from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from typing import Any, Optional

from .ace_step import AceStepAdapter
from .qwen_omni import QwenOmniAdapter


@dataclass
class ProviderStatus:
    id: str
    name: str
    kind: str  # local_gpu | local_cpu | server_byok
    status: str  # ready | configured_server_side | unavailable
    detail: str
    privacy_note: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ModelGateway:
    """Centralized provider registry and evidence-grounded coaching router."""

    def __init__(self) -> None:
        self.qwen = QwenOmniAdapter()
        self.ace_step = AceStepAdapter()

    def list_providers(self) -> list[ProviderStatus]:
        qwen_pf = self.qwen.preflight()
        ace_pf = self.ace_step.preflight()

        providers = [
            ProviderStatus(
                id="deterministic-maestro",
                name="ViolinSense Evidence Coach (Deterministic CPU)",
                kind="local_cpu",
                status="ready",
                detail="Always available locally. Grounds advice strictly in pitch, vibrato, and alignment measurements.",
                privacy_note="100% local; zero external data transfer.",
            ),
            ProviderStatus(
                id="qwen2.5-omni-7b-awq",
                name="Qwen2.5-Omni-7B-AWQ (Local Multimodal)",
                kind="local_gpu",
                status=qwen_pf.status,
                detail=qwen_pf.detail,
                privacy_note="Self-hosted local GPU; audio stays on your machine.",
            ),
            ProviderStatus(
                id="ace-step-1.5",
                name="ACE-Step 1.5 (Local Music Generation)",
                kind="local_gpu",
                status=ace_pf.status,
                detail=ace_pf.detail,
                privacy_note="Self-hosted local GPU; prompts stay on your machine.",
            ),
        ]

        # Server-side BYOK providers (read env only; never expose key value)
        byok_specs = [
            ("openai", "OpenAI (Server BYOK)", "OPENAI_API_KEY"),
            ("anthropic", "Anthropic Claude (Server BYOK)", "ANTHROPIC_API_KEY"),
            ("gemini", "Google Gemini (Server BYOK)", "GEMINI_API_KEY"),
        ]
        for pid, label, env_var in byok_specs:
            present = bool(os.environ.get(env_var, "").strip())
            providers.append(
                ProviderStatus(
                    id=pid,
                    name=label,
                    kind="server_byok",
                    status="configured_server_side" if present else "unavailable",
                    detail=(
                        f"Configured via server environment variable {env_var}."
                        if present
                        else f"Not configured. Set {env_var} on the backend server (never in browser)."
                    ),
                    privacy_note="External API — disabled by default for minors' audio/video.",
                )
            )
        return providers

    def evidence_grounded_coach(
        self,
        *,
        evidence: dict[str, Any],
        question: str,
        instrument: str = "violin",
        language: str = "en",
        preferred_provider: str = "auto",
    ) -> dict[str, Any]:
        """Generate structured, measurable coaching grounded strictly in acoustic/score evidence.

        Never fabricates metrics that are not present in `evidence`.
        """
        mean_cents = evidence.get("mean_cents_error")
        std_cents = evidence.get("std_cents_error")
        voiced_ratio = evidence.get("voiced_ratio")
        vibrato_rate = evidence.get("vibrato_rate_hz")
        vibrato_extent = evidence.get("vibrato_extent_cents")
        alignment_lag_ms = evidence.get("alignment_lag_ms")
        target_note = evidence.get("target_note", "target pitch")

        citations: list[dict[str, Any]] = []
        en_lines: list[str] = []
        zh_lines: list[str] = []
        drills: list[dict[str, Any]] = []

        if mean_cents is not None:
            mc = float(mean_cents)
            citations.append({"metric": "mean_cents_error", "value": round(mc, 2), "unit": "cents"})
            if abs(mc) <= 10.0:
                en_lines.append(
                    f"Intonation center on {target_note} is tightly locked ({mc:+.1f} cents)."
                )
                zh_lines.append(f"{target_note} 的音高中心稳定准确（平均偏差 {mc:+.1f} 音分）。")
            elif mc > 10.0:
                en_lines.append(
                    f"Pitch center tends sharp by {mc:+.1f} cents on {target_note}; release left-hand finger weight and check against an open-string drone."
                )
                zh_lines.append(
                    f"{target_note} 整体偏高 {mc:+.1f} 音分；建议放松左手按弦压力，并配合空弦持续音校准。"
                )
                drills.append(
                    {
                        "id": "drone-intonation",
                        "title_en": "Open-String Drone Calibration",
                        "title_zh": "空弦持续音音准校准",
                        "tempo_bpm": 60,
                        "minutes": 5,
                    }
                )
            else:
                en_lines.append(
                    f"Pitch center sits flat by {mc:+.1f} cents on {target_note}; check left-hand frame alignment and slightly raise finger placement."
                )
                zh_lines.append(
                    f"{target_note} 整体偏低 {mc:+.1f} 音分；建议检查左手手型框架并微调指位上移。"
                )
                drills.append(
                    {
                        "id": "slow-scale-lock",
                        "title_en": "Slow Scale Pitch Lock",
                        "title_zh": "慢速音阶音准锁定",
                        "tempo_bpm": 64,
                        "minutes": 5,
                    }
                )

        if std_cents is not None:
            sc = float(std_cents)
            citations.append({"metric": "std_cents_error", "value": round(sc, 2), "unit": "cents"})
            if sc > 18.0:
                en_lines.append(
                    f"Pitch spread is wide (SD {sc:.1f} cents); isolate steady bow speed at frog-to-tip before adding vibrato."
                )
                zh_lines.append(
                    f"音高波动幅度偏大（标准差 {sc:.1f} 音分）；建议先用无揉弦长弓稳住运弓速度与压力。"
                )

        if vibrato_rate is not None and vibrato_extent is not None:
            vr = float(vibrato_rate)
            ve = float(vibrato_extent)
            citations.append({"metric": "vibrato_rate_hz", "value": round(vr, 2), "unit": "Hz"})
            citations.append({"metric": "vibrato_extent_cents", "value": round(ve, 1), "unit": "cents"})
            if 4.5 <= vr <= 7.2:
                en_lines.append(
                    f"Expressive vibrato detected at {vr:.1f} Hz (±{ve:.0f} cents), well inside standard violin lyric range."
                )
                zh_lines.append(
                    f"检测到自然揉弦：频率 {vr:.1f} Hz，幅度 ±{ve:.0f} 音分，处于标准小提琴歌唱性区间。"
                )
            else:
                en_lines.append(
                    f"Vibrato rate measured at {vr:.1f} Hz (±{ve:.0f} cents); practice rhythmic 4-oscillation pulses per beat at 72 BPM to even out the cycle."
                )
                zh_lines.append(
                    f"当前揉弦频率为 {vr:.1f} Hz（±{ve:.0f} 音分）；建议在 72 BPM 下练习每拍 4 次均匀脉动以稳定周期。"
                )

        if voiced_ratio is not None:
            vr_pct = float(voiced_ratio) * 100.0
            citations.append({"metric": "voiced_ratio", "value": round(vr_pct, 1), "unit": "%"})
            if vr_pct < 65.0:
                en_lines.append(
                    f"Voiced coverage is {vr_pct:.0f}% — check microphone distance or bow-hair contact during string crossings."
                )
                zh_lines.append(
                    f"有效发声占比为 {vr_pct:.0f}% —— 建议检查麦克风距离，并确保换弦时弓毛充分贴弦。"
                )

        if alignment_lag_ms is not None:
            lag = float(alignment_lag_ms)
            citations.append({"metric": "alignment_lag_ms", "value": round(lag, 1), "unit": "ms"})
            en_lines.append(f"Causal score-following lag averaged {lag:.0f} ms.")
            zh_lines.append(f"在线实时乐谱对齐平均延迟为 {lag:.0f} ms。")

        if not citations:
            en_lines.append(
                f"No acoustic measurement was attached yet for {instrument}. Record a take or select an analyzed sample so feedback can cite exact cents and vibrato measurements."
            )
            zh_lines.append(
                f"当前尚未附带 {instrument} 的声学测量数据。请先录制一段音频或选择已分析样本，以便基于真实音分与揉弦数据生成针对性建议。"
            )

        provider_used = "deterministic-maestro"
        note_en = "Grounded strictly in measured telemetry (CPU deterministic coach)."
        note_zh = "严格基于实测声学证据生成（本地 CPU 确定性教学引擎）。"

        if preferred_provider == "qwen2.5-omni-7b-awq":
            qwen_pf = self.qwen.preflight()
            if qwen_pf.status != "ready":
                note_en = f"Qwen2.5-Omni-7B-AWQ unavailable ({qwen_pf.detail}); fell back to deterministic evidence coach."
                note_zh = f"本地 Qwen2.5-Omni-7B-AWQ 当前不可用（{qwen_pf.detail}），已自动回退至本地证据引擎。"

        return {
            "provider_used": provider_used,
            "requested_provider": preferred_provider,
            "instrument": instrument,
            "question": question,
            "citations": citations,
            "reply": {
                "en": " ".join(en_lines),
                "zh": " ".join(zh_lines),
            },
            "drills": drills,
            "provenance_note": {"en": note_en, "zh": note_zh},
        }


_GATEWAY_SINGLETON: Optional[ModelGateway] = None


def get_model_gateway() -> ModelGateway:
    global _GATEWAY_SINGLETON
    if _GATEWAY_SINGLETON is None:
        _GATEWAY_SINGLETON = ModelGateway()
    return _GATEWAY_SINGLETON
