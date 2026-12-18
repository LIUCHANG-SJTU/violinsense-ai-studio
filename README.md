# ViolinSense AI Studio

> **Open-source, local-first music intelligence studio** — violin · piano · guitar ·
> MusicIR smart scores · causal live accompaniment · exact 150-pt ABRSM self-checks ·
> AI DAW & audio DSP · reproducible research.
>
> v1.0.0-rc1 · Release notes: [`docs/RELEASE_NOTES_v1.0.0-rc1.md`](./docs/RELEASE_NOTES_v1.0.0-rc1.md)

**Zero mandatory env vars. Zero API keys. Zero telemetry.** With nothing configured the
studio boots in **Browser Local Mode** and every note you record stays on your machine.

---

## Four forms, one codebase

| Form | What it is | Where |
| :--- | :--- | :--- |
| **ViolinSense Web** (public experience) | Static SPA served from Cloudflare Pages. Full Browser Local Mode: tuner, vibrato, metronome, Web MIDI piano, guitar DP, Score Studio, exam self-checks, procedural synth, browser DSP, IndexedDB persistence. Server-only panels honestly show what they need instead of pretending. | <https://violinsense-ai-studio.pages.dev> — zero install (live deployment currently serves a pre-v1.0 build; redeploy per [`docs/DEPLOY.md`](./docs/DEPLOY.md) is pending with the site owner) |
| **ViolinSense Studio** (self-hosted, complete) | The same SPA + your own **FastAPI + PostgreSQL** backend: persistent workspace asset library, async transcription job queue (Basic Pitch ONNX / Transkun), FluidSynth ensemble rendering, OMR (Audiveris CLI), multi-objective arrangement, Academy service. | This repo, [Quick Start](#quick-start) |
| **ViolinSense Research** (科研线) | Reproducible algorithm line: score following (VS-Align V3), expression analysis, multi-objective arrangement, VAGI harmonic inference — with honest benchmark archives incl. negative results. | `engines/` + `benchmarks/` + `scripts/*.sbatch`, see [`docs/RESEARCH_ALGORITHMS.md`](./docs/RESEARCH_ALGORITHMS.md) |
| **ViolinSense Academy** (教学线) | Evidence-gated practice academy: tasks exist only after real measurements; ABRSM self-checks are explicitly *not* official grades. | `/exam` + `/exams` routes, `backend/app/api/academy.py` |

GPU-only capabilities (Qwen2.5-Omni multimodal coaching, ACE-Step 1.5 music generation,
neural piano transcription at scale) are **never faked in the browser** — they activate
only when you attach your own self-hosted GPU backend (form 2 with GPUs).

## Screenshots

All captures are real pages rendered from this tree during the Round 6 visual
acceptance run (Slurm job **51482472**, self-hosted loopback backend attached,
chromium 1280×800 — see `docs/RELEASE_NOTES_v1.0.0-rc1.md` §Evidence).

| | |
| :--- | :--- |
| ![Home Studio](docs/screenshots/home.png) | ![Practice Room](docs/screenshots/practice.png) |
| ![Score Studio](docs/screenshots/scores.png) | ![Live Ensemble](docs/screenshots/ensemble.png) |
| ![Model Hub](docs/screenshots/models.png) | ![AI Music Studio](docs/screenshots/studio-music.png) |

## Architecture

```mermaid
flowchart TB
    subgraph web["Static SPA (Cloudflare Pages / nginx / vite preview)"]
        UI["React + Vite SPA (web/)"]
        LOCAL["Browser Local Mode<br/>Web Audio YIN DSP · Web MIDI · IndexedDB<br/>procedural synth · TS scoring & DP engines"]
    end
    subgraph api["Self-hosted backend (optional)"]
        FASTAPI["FastAPI /api/v1<br/>analysis · transcribe · scores · workspace<br/>arrange · ensemble · academy · maestro · audiotools"]
        PG[("PostgreSQL<br/>jobs + workspace assets")]
        FS["FluidSynth + GeneralUser GS<br/>(offline WAV rendering)"]
        WORKER["Transcribe worker<br/>(Basic Pitch ONNX)"]
    end
    subgraph gpu["GPU host (optional, weights never in Git)"]
        QWEN["Qwen2.5-Omni-7B-AWQ<br/>multimodal coaching"]
        ACE["ACE-Step 1.5<br/>music generation"]
    end
    UI --> LOCAL
    UI -- "API base: empty → local mode;<br/>configured → /api/v1" --> FASTAPI
    FASTAPI --> PG
    FASTAPI --> FS
    FASTAPI --> WORKER
    FASTAPI -. "model gateway, unavailable if not configured" .-> QWEN
    FASTAPI -.-> ACE
```

Degradation contract (enforced in `web/src/lib/workspaceClient.ts` and mirrored by the
server): when the backend is absent, unreachable, or returns
`503 database_unavailable / database_unreachable`, every panel switches to the browser
local store **and says so** — no white screens, no fabricated server responses.

## Quick Start

### Tier 1 — Browser only (zero install)

Use <https://violinsense-ai-studio.pages.dev>, or run the SPA locally:

```bash
cd web
npm ci          # or: npm install
npm run dev     # http://localhost:3000
```

No `.env`, no keys, no database. Audio never leaves the machine.

### Tier 2 — Self-hosted CPU (full studio)

```bash
cp deploy/.env.example deploy/.env    # deploy/.env is git-ignored; set POSTGRES_PASSWORD
docker compose -f deploy/docker-compose.yml --profile cpu up -d --build
curl http://localhost:8000/api/v1/health
```

Or without Docker: `pip install -r backend/requirements.txt`, then
`uvicorn backend.app.main:app --host 0.0.0.0 --port 8000` plus a PostgreSQL DSN in
`DATABASE_URL` (empty DSN = in-memory queue, honestly labeled). Build the SPA with
`cd web && npm run build` and serve `web/dist` (the backend also mounts it directly).

### Tier 3 — Self-hosted GPU (generation + multimodal coaching)

Tier 2 **plus** an NVIDIA host with `nvidia-container-toolkit`, and model weight
directories you download yourself (weights are never redistributed from this repo):

```bash
docker compose -f deploy/docker-compose.yml -f deploy/docker-compose.gpu.yml \
               --profile gpu up -d --build
# point VIOLINSENSE_QWEN_OMNI_PATH / VIOLINSENSE_ACE_STEP_PATH at your weight dirs
```

Unconfigured providers show `unavailable` in `/api/v1/models` and in the Model Hub —
the rest of the stack keeps working (zero-env rule). Verified generation status
(v1.0.0-rc1): **ACE-Step 1.5 works for real on GPU** (A100, RTF 0.35–0.43, 10.5 GiB
peak) and on CPU as an async queue job (RTF ≈ 3–5); **Qwen2.5-Omni** currently runs
its Thinker (audio-understanding) path on CPU with the Talker path disabled — GPU
(AWQ) loading is blocked upstream and reported honestly. Details, env-var table,
backups: [`docs/DEPLOYMENT.md`](./docs/DEPLOYMENT.md); Cloudflare Pages static
deployment: [`docs/DEPLOY.md`](./docs/DEPLOY.md).

## Verification & testing

```bash
PYTHONPATH=. pytest backend/tests -q                 # backend engine/API/contract tests
PYTHONPATH=. python3 -m unittest discover -s tests -v   # pure-stdlib engine regressions (24)
cd web && npm test                                   # frontend unit suites (93 checks)
cd web && npm run build && npm run lint              # tsc + production build
sbatch scripts/qa_matrix.sbatch                      # full 8-layer acceptance matrix (HPC)
```

Current status and the honest skip ledger (25 skips, each classified): 
[`docs/TESTING.md`](./docs/TESTING.md).

## Documentation map

| Document | Contents |
| :--- | :--- |
| [`docs/RELEASE_NOTES_v1.0.0-rc1.md`](./docs/RELEASE_NOTES_v1.0.0-rc1.md) | v1.0.0-rc1 capabilities, limits, research results (incl. negative results), evidence |
| [`docs/DEPLOY.md`](./docs/DEPLOY.md) | Cloudflare Pages static deployment (build cmd, output dir, `_redirects`, env vars) |
| [`docs/DEPLOYMENT.md`](./docs/DEPLOYMENT.md) | Self-hosted CPU/GPU/HPC deployment, model asset SHA256 locks, env cross-reference |
| [`SJTU_INTEGRATION.md`](./SJTU_INTEGRATION.md) | Slurm/HPC research-cluster integration (GPU venvs, staged upstream repos) |
| [`docs/API_CONTRACT.md`](./docs/API_CONTRACT.md) | REST API schema, idempotency, cancellation, health probes |
| [`docs/TESTING.md`](./docs/TESTING.md) | Test entry points, exit-code discipline, skip ledger |
| [`docs/RESEARCH_ALGORITHMS.md`](./docs/RESEARCH_ALGORITHMS.md) | Original algorithms & benchmark protocol |
| [`CHANGELOG.md`](./CHANGELOG.md) | Version history |
| [`THIRD_PARTY_LICENSES.md`](./THIRD_PARTY_LICENSES.md) | Upstream license inventory & isolation boundaries |
| [`AGENTS.md`](./AGENTS.md) | Engineering conventions for contributors (human and AI) |

## License

Repository code: MIT (see `LICENSE`). Third-party components and their isolation
boundaries (AGPL Audiveris as external CLI, LGPL FluidSynth as system library,
Apache-2.0/Qwen model families) are inventoried in
[`THIRD_PARTY_LICENSES.md`](./THIRD_PARTY_LICENSES.md). Model weights and the
GeneralUser GS soundfont are downloaded at deploy time, SHA256-locked, and never
committed.
