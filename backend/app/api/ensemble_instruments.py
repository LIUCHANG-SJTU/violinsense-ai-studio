"""按需单音采样端点(V0.5-E Task 2 路线 B MVP)。

GET /api/v1/ensemble/instruments/{program}/{midi}.wav
服务器以 FluidSynth+GeneralUser-GS 渲染单音(velocity 96, 1.6s), 磁盘
缓存于 config.DATA_DIR/ensemble_samples/。采样二进制不进 Git(再分发
许可保守处理 — 本地生成方式已入库, 前端按需拉取)。
"""
from __future__ import annotations

import io
import sys
import wave
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

from .. import config

router = APIRouter(prefix="/ensemble", tags=["ensemble"])

VALID_PROGRAMS = {0: "piano", 40: "violin", 24: "guitar"}


def _render_sample(program: int, midi: int) -> bytes:
    """渲染单音采样(复用既有 FluidSynth 适配器, 不建第二套引擎)。"""
    sys.path.insert(0, str(config.REPO_ROOT))
    from engines.synthesis.fluidsynth_adapter import SynthEvent, render_events_to_wav

    import os

    # 可配置路径(P0.5): 交大服务器经环境变量注入, 不写死在业务代码
    sf2 = Path(os.environ.get(
        "VIOLINSENSE_SOUNDFONT_PATH",
        str(Path.home() / "violinsense/assets/soundfonts/GeneralUser-GS.sf2")))
    if not sf2.exists():
        raise HTTPException(503, "SoundFont 未就绪(设 VIOLINSENSE_SOUNDFONT_PATH)")
    dur = 1.6 if program == 40 else 1.2     # 小提琴持续音更长的 MVP 处理
    events = [SynthEvent(0.0, "program", 0, value=program),
              SynthEvent(0.0, "noteon", 0, midi, 96),
              SynthEvent(dur * 0.7, "noteoff", 0, midi)]
    wav = render_events_to_wav(events, sample_rate=22050, sf2_path=str(sf2),
                               release_sec=0.5, gain=0.85)
    return wav


@router.get("/instruments/{program}/{midi}.wav")
def get_sample(program: int, midi: int):
    if program not in VALID_PROGRAMS:
        raise HTTPException(404, f"program {program} 不受支持")
    if not 0 <= midi <= 127:
        raise HTTPException(404, "midi 越界")
    cache = Path(config.DATA_DIR) / "ensemble_samples" / str(program)
    cache.mkdir(parents=True, exist_ok=True)
    f = cache / f"{midi}.wav"
    if not f.exists():
        wav = _render_sample(program, midi)
        f.write_bytes(wav)
    data = f.read_bytes()
    # RIFF 头校验(缓存完整性)
    if data[:4] != b"RIFF":
        f.unlink(missing_ok=True)
        raise HTTPException(500, "采样缓存损坏, 已失效重试")
    return Response(content=data, media_type="audio/wav",
                    headers={"Cache-Control": "public, max-age=86400"})
