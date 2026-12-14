# ViolinSense AI Studio — Architecture & Handoff Context (`AIStudio_Context.md`)

> Single source of truth for SJTU HPC GPU deployment, self-hosted Docker deployment, and AI Studio web development.

## 1. Platform Positioning
**ViolinSense AI Studio** is an open-source, self-hosted, interactive music intelligence platform covering:
- **Multi-Instrument Precision Practice**: Violin (real-time YIN pitch + expressive vibrato), Piano (Web MIDI + polyphonic synth), Guitar (interactive fretboard + Viterbi DP fingering TAB).
- **MusicIR v0.1 Smart Score Studio**: Canonical JSON IR with MusicXML/MIDI round-trip, cross-instrument playability arrangement, and undoable score restoration.
- **ACE-Step UI-Inspired AI Music Studio**: Connected to `/api/v1/generation` + persistent PostgreSQL `SKIP LOCKED` job queue, with honest GPU-readiness reporting and a browser-local deterministic chord/metronome backing generator.
- **Adaptive Ensemble**: Causal online score following (`ViolinSense-Align`) with pause, wrong-note, and tempo-drift recovery driving live adaptive accompaniment.
- **Exam Academy, AI Maestro, Diagnostics & Research Lab**: Versioned ABRSM syllabuses, evidence-grounded coaching (`ModelGateway`), local-only camera posture/FFT acoustic screener, and runnable `ViolinSense-Bench`.

## 2. Capability Truth Matrix
| Capability | Status | Execution Surface |
|---|---|---|
| Live YIN Pitch, Cents, Vibrato & WAV Analysis | **Implemented & Tested** | Browser Web Audio + FastAPI CPU |
| MusicIR v0.1 + MusicXML / MIDI Round-Trip | **Implemented & Tested** | Python stdlib + TypeScript client |
| Guitar Viterbi DP Fingering vs Greedy | **Implemented & Tested** | Python + TypeScript + Bench |
| Cross-Instrument Playability Arrangement | **Implemented & Tested** | Python + TypeScript |
| Causal Online Score Follower | **Implemented & Tested** | Python + TypeScript + Live Simulator |
| Undoable Score Restoration | **Implemented & Tested** | Python + TypeScript |
| PostgreSQL 16 + pgvector + `SKIP LOCKED` Queue | **Implemented (Backend)** | `backend/app/database/` |
| Local `Qwen2.5-Omni-7B-AWQ` Multimodal Coach | **GPU / SJTU Ready** | Set `VIOLINSENSE_QWEN_OMNI_PATH` |
| Local `ACE-Step 1.5` Music Generation | **GPU / SJTU Ready** | Set `VIOLINSENSE_ACE_STEP_PATH` |
| Audiveris OMR / Basic Pitch / Transkun AMT | **Backend Optional Adapter** | Probed honestly via `/api/v1/models` |

## 3. SJTU HPC Quick-Start (Never commit private paths)
```bash
export VIOLINSENSE_QWEN_OMNI_PATH=/path/to/Qwen2.5-Omni-7B-AWQ
export VIOLINSENSE_ACE_STEP_PATH=/path/to/Ace-Step1.5
sbatch scripts/sjtu_a100_gpu_smoke.sbatch
```

## 4. Reproducible 5 GB Small Assets Collection
```bash
python3 scripts/fetch_small_assets.py --out ./ViolinSense_Small_Assets --dry-run
python3 scripts/fetch_small_assets.py --out ./ViolinSense_Small_Assets --profile product_ok --zip
```
Strictly skips the two already-downloaded large base models (`Qwen2.5-Omni-7B-AWQ`, `ACE-Step 1.5`) and enforces SPDX license tiers + SHA256 verification.
