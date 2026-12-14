"""ViolinSense backend entry point (V0.2).

Run from the repo root:
    PYTHONPATH=. uvicorn backend.app.main:app --reload
"""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse

from . import config
from .api import analysis, health

config.ensure_dirs()

app = FastAPI(
    title="ViolinSense AI Backend",
    version=config.VERSION,
    description="Real acoustic analysis for music practice (V0.2).",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ORIGINS or ["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router, prefix=config.API_PREFIX)
app.include_router(analysis.router, prefix=config.API_PREFIX)


@app.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    return RedirectResponse(url="/docs")
