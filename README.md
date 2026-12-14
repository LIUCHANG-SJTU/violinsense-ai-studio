# ViolinSense AI Studio (V0.4)

> **Professional Open-Source, Local-First & Self-Hosted Music Intelligence Studio**  
> Violin · Piano · Guitar · MusicIR Smart Scores · Causal Live Accompaniment · Exact 150-pt Exam Self-Checks · AI DAW & Audio DSP · Reproducible Research

---

## Core Design Principles

- **Zero Mandatory Env Vars / Zero Paid APIs**: Starts immediately in **Browser Local Mode** with no `.env`, no API keys, and no external database required.
- **Honest Scientific Reporting**: Never fabricates acoustic takes, exam scores, or neural GPU outputs. Explicitly distinguishes Browser Procedural Synth vs. ACE-Step GPU, Synthetic State-Machine Tests vs. Real Microphone Following, and Platform Self-Checks vs. Official ABRSM Grades.
- **Self-Hosted & SJTU HPC Ready**: Cleanly scales to self-hosted **FastAPI + PostgreSQL + Alembic** and GPU servers running **Qwen2.5-Omni-7B-AWQ** and **ACE-Step 1.5** (see [`SJTU_INTEGRATION.md`](./SJTU_INTEGRATION.md)).

---

## Three Explicit Runtime Modes

| Mode | Requirements | Capabilities |
| :--- | :--- | :--- |
| **1. Browser Local Mode (Default)** | None (0 env vars, 0 keys) | Live Violin YIN tuner/vibrato/metronome/WAV recording, Piano Web MIDI + sustain + Piano Roll + chords, Guitar tunings/capo/chord diagrams + Viterbi DP, interactive Score Studio (Undo/Redo, MusicXML & MIDI I/O), exact 150-pt ABRSM self-check, Browser Procedural WAV Synth, DSP (Denoise/Normalize/Trim), WAV/LRC/SRT/WebM export, IndexedDB persistence, ViolinSense-Bench. |
| **2. Self-Hosted Backend Mode** | FastAPI + PostgreSQL + local models | Adds persistent PostgreSQL storage, async job queue with idempotency & cancellation, local `Qwen2.5-Omni-7B-AWQ` multimodal coaching, `ACE-Step 1.5` GPU music generation, and optional `Basic Pitch` / `torchcrepe` / `Transkun` transcription. |
| **3. Optional Cloud Mode (BYOK)** | Server-side `.env` keys only | Optional OpenAI-compatible or cloud LLM fallback configured strictly on the backend (never stored in browser or committed to Git). |

---

## Quick Start (Linux / macOS / Windows)

### 1. Frontend Workstation (Zero-Env Browser Local Mode)

```bash
npm install
npm run dev
# Opens on http://localhost:3000
```

### 2. Optional Self-Hosted Backend + PostgreSQL

```bash
cp .env.example .env
# Linux / macOS / Windows Docker:
docker compose up --build
```

Or run FastAPI directly on CPU/GPU:

```bash
pip install -r backend/requirements.txt
uvicorn backend.app.main:app --host 0.0.0.0 --port 8000
```

Then open **Model Hub (`/models`)** in the web app and enter `http://localhost:8000` to live-probe `/api/v1/health` and `/api/v1/models`.

---

## Verification & Testing

```bash
# Run pure-stdlib Python unit tests (ABRSM 150-pt math, Guitar DP, Causal Follower, Job Queue, Pitch, MusicIR)
PYTHONPATH=. python3 -m unittest discover -s tests -v

# Build & lint frontend workspace
npm run build
npm run lint
```

---

## Documentation Map

- [`CHANGELOG.md`](./CHANGELOG.md) — Version history from V0.1 through V0.4
- [`SJTU_INTEGRATION.md`](./SJTU_INTEGRATION.md) — Guide for connecting SJTU HPC GPU nodes (`Qwen2.5-Omni-7B-AWQ`, `ACE-Step 1.5`, 18 upstream repos)
- [`docs/API_CONTRACT.md`](./docs/API_CONTRACT.md) — REST API schema, idempotency, cancellation, and health probes
- [`docs/RESEARCH_ALGORITHMS.md`](./docs/RESEARCH_ALGORITHMS.md) — Original algorithms (Expressive Pitch, Guitar Viterbi DP, Causal Score Following, Undoable OMR Restoration)
- [`docs/TEST_REPORT_V04.md`](./docs/TEST_REPORT_V04.md) — Executed V0.4 test & verification evidence
- [`THIRD_PARTY_LICENSES.md`](./THIRD_PARTY_LICENSES.md) — Upstream open-source license inventory
- [`AGENTS.md`](./AGENTS.md) — Engineering conventions for AI and human contributors
