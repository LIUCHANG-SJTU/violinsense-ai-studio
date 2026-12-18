"""ViolinSense backend entry point (V0.2).

Run from the repo root:
    PYTHONPATH=. uvicorn backend.app.main:app --reload
"""
from __future__ import annotations

import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse

from . import config
from pathlib import Path

from .api import academy, analysis, arrange, audiotools, expression, health, musicgen, omni, omr, transcribe, jobs, maestro, research, scores, ensemble, ensemble_instruments, score_studio, score_studio_ext, workspace

config.ensure_dirs()

app = FastAPI(
    title="ViolinSense AI Studio Backend",
    version=config.VERSION,
    description="Real acoustic analysis, MusicIR intelligence, adaptive ensemble, and GPU job gateway (V0.3).",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ORIGINS or ["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
        expose_headers=["X-Violinsense-Gain", "X-Violinsense-Peak-In", "X-Violinsense-Peak-Out"],
)

app.include_router(health.router, prefix=config.API_PREFIX)
app.include_router(academy.router, prefix=config.API_PREFIX)
app.include_router(score_studio_ext.router, prefix=config.API_PREFIX)
app.include_router(analysis.router, prefix=config.API_PREFIX)
app.include_router(expression.router, prefix=config.API_PREFIX)
app.include_router(transcribe.router, prefix=config.API_PREFIX)
app.include_router(scores.router, prefix=config.API_PREFIX)
app.include_router(jobs.router, prefix=config.API_PREFIX)
app.include_router(maestro.router, prefix=config.API_PREFIX)
app.include_router(research.router, prefix=config.API_PREFIX)
app.include_router(ensemble.router, prefix=config.API_PREFIX)
app.include_router(ensemble_instruments.router, prefix=config.API_PREFIX)
# Score Studio (B1): 转录 MusicIR 读取/编辑 + MIDI/MusicXML 导出(挂载在前作契约前缀 /score-studio)
# Score Studio (B1): transcription MusicIR read/edit + MIDI/MusicXML export mounts.
app.include_router(score_studio.router, prefix=config.API_PREFIX)
app.include_router(omr.router, prefix=config.API_PREFIX)
app.include_router(musicgen.router, prefix=config.API_PREFIX)
app.include_router(omni.router, prefix=config.API_PREFIX)
app.include_router(workspace.router, prefix=config.API_PREFIX)
app.include_router(arrange.router, prefix=config.API_PREFIX)
app.include_router(audiotools.router, prefix=config.API_PREFIX)

# E2E 单进程方案: 构建产物存在时由后端直接服务前端(loopback 验收)
from fastapi.staticfiles import StaticFiles  # noqa: E402
from fastapi.responses import FileResponse   # noqa: E402

_DIST = Path(os.environ.get("VIOLINSENSE_DIST_DIR", str(Path(config.REPO_ROOT) / "web" / "dist")))
if _DIST.exists():
    app.mount("/assets", StaticFiles(directory=_DIST / "assets"), name="assets")

    @app.get("/")
    def _index():
        return FileResponse(_DIST / "index.html")

    @app.get("/{full_path:path}", include_in_schema=False)
    def _spa(full_path: str):
        """SPA fallback(评审 P0.2 安全契约): 深链回 index.html; 静态缺失
        404; /api/* 未匹配路由保持 JSON 404; 目录边界 resolve+relative_to。"""
        if full_path.startswith("api/") or full_path == "api":
            from fastapi import HTTPException

            raise HTTPException(404, "not found")
        f = (_DIST / full_path).resolve()
        # A1.2 安全契约: 用 Path.is_relative_to 做真实目录边界判定 —
        # 字符串 startswith 存在前缀兄弟目录误判(如 /web/dist-x 也命中
        # /web/dist 前缀); is_relative_to 按路径组件比较, 无此漏洞。
        # A1.2 security contract: real directory-boundary check — a plain
        # string startswith would also match prefix-sibling directories.
        if f.is_file() and f.is_relative_to(_DIST.resolve()):
            return FileResponse(f)
        return FileResponse(_DIST / "index.html")
