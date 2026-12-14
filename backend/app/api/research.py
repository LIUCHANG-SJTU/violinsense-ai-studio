"""Research & Provenance API — serves upstream audit manifest and ViolinSense-Bench metrics."""
from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter

from .. import config

router = APIRouter(prefix="/research", tags=["research"])


@router.get("/upstream")
def get_upstream_manifest() -> dict[str, Any]:
    manifest_path = config.REPO_ROOT / "manifests" / "upstream_sources.json"
    if not manifest_path.exists():
        return {"status": "missing", "repositories": [], "datasets": [], "papers": []}
    with manifest_path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


@router.get("/benchmarks")
def run_lightweight_benchmarks() -> dict[str, Any]:
    from benchmarks.violinsense_bench import run_all_benchmarks

    return run_all_benchmarks()
