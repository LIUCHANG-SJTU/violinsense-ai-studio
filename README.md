# ViolinSense AI

Open-source, local-first music intelligence platform. V0.1 was a frontend
prototype with mock analysis data; **V0.2 adds a real acoustic analysis backend**.

## What's real in V0.2

| Component | Status |
| --- | --- |
| `web/` | React + TypeScript frontend (unchanged; still renders static sample analyses) |
| `engines/acoustic/pitch.py` | Real pitch engine: librosa.pyin → librosa.yin → pure-numpy YIN fallback (works on CPU-only machines) |
| `engines/acoustic/feedback.py` | Vibrato-aware bilingual (EN/ZH) teaching verdicts |
| `engines/acoustic/notes.py` | Note-name parsing (A4/F#3/Bb3) and note lookup |
| `backend/app` | FastAPI service: `/api/v1/health`, `/api/v1/models`, `POST /api/v1/analysis`, `GET /api/v1/analysis/{id}` |
| `backend/tests` | Ground-truth tests on synthetic audio: 440 Hz center, +12-cent sharp detection, vibrato-not-an-error, octave error, API contract |

The `POST /api/v1/analysis` response mirrors `web/src/data/types.ts`, so the
existing frontend can consume backend output without changes.

## Run locally (CPU is enough)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements.txt

# from the repo root
PYTHONPATH=. uvicorn backend.app.main:app --port 8000
# docs: http://localhost:8000/docs
```

No librosa? The engine still works — it falls back to pure-numpy YIN.

## Tests

```bash
PYTHONPATH=. pytest backend/tests -q
```

## Data & privacy (local-first)

Uploads and results stay under `VIOLINSENSE_DATA_DIR` (default `./data`,
git-ignored). Nothing leaves the machine. `source.license` for uploads is
marked `private` / `can_show_publicly=false`.

## Roadmap

- V0.3: MusicIR intermediate representation, audio→MIDI transcription (Basic Pitch), PDF score recognition (Audiveris)
- V0.4: Violin/Piano/Guitar labs (real-time practice over WebSocket)
- V0.5: AI teacher (local Qwen-Omni / pluggable API providers)
- V0.6: Score following + adaptive accompaniment
- See `docs/` for the full product positioning.

## Cluster users (SJTU HPC)

All compute runs via Slurm, never on login nodes:

```bash
sbatch scripts/smoke_backend.sbatch   # engine check + pytest + uvicorn boot probe
```
