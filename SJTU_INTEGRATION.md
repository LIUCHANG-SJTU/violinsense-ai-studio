# SJTU HPC GPU Server Integration Guide (V0.4)

This guide explains how to deploy **ViolinSense AI Studio V0.4** on a Slurm GPU cluster (such as SJTU A100 nodes) where the two foundation models (`Qwen2.5-Omni-7B-AWQ`, `ACE-Step 1.5`) and 18 open-source repositories have already been staged locally.

> **Security & Privacy Policy**: This document intentionally uses environment variables (`$WORK_DIR`, `$MODELS_ROOT`, `$UPSTREAM_ROOT`) — never commit private cluster paths, usernames, or API secrets into Git.

---

## 1. Sync & Verify Repository

```bash
cd "$WORK_DIR"
git clone https://github.com/LIUCHANG-SJTU/violinsense-ai-studio.git
cd violinsense-ai-studio

# Run zero-dependency CPU unit tests immediately
PYTHONPATH=. python3 -m unittest discover -s tests -v
```

---

## 2. Configure Server `.env` (Never Commit)

```bash
cp .env.example .env
```

Set the local paths on the server in `.env`:

```bash
# Database (PostgreSQL)
DATABASE_URL=postgresql://violinsense:changeme@127.0.0.1:5432/violinsense

# Pre-downloaded Local Foundation Models (Zero Re-Download!)
QWEN_OMNI_MODEL_PATH=${MODELS_ROOT}/Qwen2.5-Omni-7B-AWQ
ACE_STEP_MODEL_PATH=${MODELS_ROOT}/ACE-Step-1.5

# Optional Local Upstream Repos (18 staged packages)
UPSTREAM_REPOS_ROOT=${UPSTREAM_ROOT}

# Optional: Only if you want a local vLLM / OpenAI-compatible wrapper for Qwen2.5-Omni
LOCAL_LLM_BASE_URL=http://127.0.0.1:8001/v1
```

---

## 3. Apply PostgreSQL Schema & Migrations

```bash
# Option A: Direct SQL schema bootstrap
psql "$DATABASE_URL" -f backend/app/database/schema.sql

# Option B: Alembic migration
cd backend && alembic upgrade head
```

---

## 4. Launch Backend + GPU Workers on Slurm (`debuga100` / `a100`)

1. Run the GPU smoke check first:
   ```bash
   sbatch scripts/sjtu_a100_gpu_smoke.sbatch
   ```
2. Start the FastAPI backend:
   ```bash
   uvicorn backend.app.main:app --host 0.0.0.0 --port 8000
   ```
3. Verify live health & model discovery:
   ```bash
   curl http://127.0.0.1:8000/api/v1/health
   curl http://127.0.0.1:8000/api/v1/models
   ```
4. In the ViolinSense Web UI, open **Model Hub (`/models`)** and point the Self-Hosted Backend URL to your forwarded FastAPI endpoint (e.g., `http://localhost:8000` via SSH port-forwarding).

---

## 5. Connecting the 18 Staged Upstream Packages

The `manifests/upstream_sources.json` manifest tracks all 18 verified open-source dependencies:
- **Transcription & Pitch**: `basic-pitch`, `torchcrepe`, `Transkun`
- **OMR & Symbolic Scores**: `audiveris`, `music21`, `pretty-midi`, `partitura`, `opensheetmusicdisplay`, `alphaTab`
- **Score Following & Playback**: `matchmaker`, `matchmaker-demo`, `fluidsynth`, `GeneralUser-GS`
- **Vision / Pose**: `mediapipe`
- **Generation & Multimodal**: `ACE-Step-1.5`, `ace-step-ui`, `Qwen2.5-Omni`

Each adapter in `model_gateway/gateway.py` and `engines/adapters/registry.py` checks local disk availability before reporting `ready`; missing optional packages cleanly remain `unavailable` without crashing the server.
