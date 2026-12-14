"""Score Intelligence API — MusicIR import/export, cross-instrument arrangement & repair.

EN: Exposes real deterministic MusicIR v0.1 converters, arrangement playability
optimization, guitar Viterbi DP fingering, and undoable score restoration.
ZH: 乐谱智能接口：提供真实的 MusicIR v0.1 转换、跨乐器可演奏性编曲、吉他 DP 指法优化及可撤销乐谱修复。
"""
from __future__ import annotations

import base64
from dataclasses import asdict
from typing import Any, Literal, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from engines.arrangement.playability import arrange_score
from engines.guitar.fingering import optimize_guitar_fingering
from engines.restoration.score_repair import (
    RestorationSession,
    apply_repair,
    detect_repair_candidates,
)
from musicir.converters.midi import midi_bytes_to_musicir, musicir_to_midi_bytes
from musicir.converters.musicxml import musicir_to_musicxml, musicxml_to_musicir
from musicir.models import MusicIRDocument

router = APIRouter(prefix="/score", tags=["scores"])


class ScoreImportRequest(BaseModel):
    format: Literal["musicxml", "midi_base64", "musicir"]
    content: Any
    title: str = "Imported Score"


class ScoreConvertRequest(BaseModel):
    musicir: dict[str, Any]
    target_format: Literal["musicxml", "midi_base64", "musicir"]


class ScoreArrangeRequest(BaseModel):
    musicir: dict[str, Any]
    target_instrument: Literal["violin", "piano", "guitar"]
    mode: Literal["faithful", "beginner", "performance", "ensemble"] = "faithful"


class ScoreRepairRequest(BaseModel):
    musicir: dict[str, Any]
    apply_all: bool = False
    candidate_ids: Optional[list[str]] = None


class GuitarFingeringRequest(BaseModel):
    midi_notes: list[int] = Field(..., min_length=1, max_length=512)
    max_fret: int = Field(19, ge=5, le=24)


@router.post("/import")
def import_score(req: ScoreImportRequest) -> dict[str, Any]:
    try:
        if req.format == "musicxml":
            doc = musicxml_to_musicir(str(req.content))
        elif req.format == "midi_base64":
            raw = base64.b64decode(str(req.content))
            doc = midi_bytes_to_musicir(raw, title=req.title)
        else:
            doc = MusicIRDocument.from_dict(dict(req.content))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed to parse {req.format}: {exc}") from exc

    return {"status": "ok", "musicir": doc.to_dict()}


@router.post("/convert")
def convert_score(req: ScoreConvertRequest) -> dict[str, Any]:
    try:
        doc = MusicIRDocument.from_dict(req.musicir)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid MusicIR payload: {exc}") from exc

    if req.target_format == "musicxml":
        return {"format": "musicxml", "content": musicir_to_musicxml(doc)}
    if req.target_format == "midi_base64":
        midi_bytes = musicir_to_midi_bytes(doc)
        return {
            "format": "midi_base64",
            "content": base64.b64encode(midi_bytes).decode("ascii"),
            "byte_length": len(midi_bytes),
        }
    return {"format": "musicir", "content": doc.to_dict()}


@router.post("/arrange")
def arrange_score_endpoint(req: ScoreArrangeRequest) -> dict[str, Any]:
    try:
        doc = MusicIRDocument.from_dict(req.musicir)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid MusicIR payload: {exc}") from exc

    arranged, report = arrange_score(
        doc,
        target_instrument=req.target_instrument,
        mode=req.mode,
    )
    return {
        "status": "ok",
        "arranged_musicir": arranged.to_dict(),
        "report": asdict(report),
    }


@router.post("/repair")
def repair_score_endpoint(req: ScoreRepairRequest) -> dict[str, Any]:
    try:
        doc = MusicIRDocument.from_dict(req.musicir)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid MusicIR payload: {exc}") from exc

    candidates = detect_repair_candidates(doc)
    session = RestorationSession(original=doc, current=doc)
    applied: list[str] = []

    if req.apply_all or req.candidate_ids:
        target_ids = set(req.candidate_ids or [c.candidate_id for c in candidates])
        for cand in candidates:
            if cand.candidate_id in target_ids:
                apply_repair(session, cand)
                applied.append(cand.candidate_id)

    return {
        "status": "ok",
        "candidates": [asdict(c) for c in candidates],
        "applied_ids": applied,
        "repaired_musicir": session.current.to_dict(),
    }


@router.post("/fingering/guitar")
def guitar_fingering_endpoint(req: GuitarFingeringRequest) -> dict[str, Any]:
    res = optimize_guitar_fingering(req.midi_notes, max_fret=req.max_fret)
    return {"status": "ok", "result": asdict(res)}
