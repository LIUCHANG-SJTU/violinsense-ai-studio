# ViolinSense AI Studio

> **Open-source Music Intelligence Workstation**
> violin · piano · guitar · MusicIR smart scores · causal live accompaniment ·
> exact 150-pt ABRSM self-checks · AI DAW & audio DSP · reproducible research.
>
> v1.0 · Release notes: [`docs/RELEASE_NOTES_v1.0.md`](./docs/RELEASE_NOTES_v1.0.md) ·
> 中文: [`README.md`](./README.md)

**Zero mandatory env vars. Zero API keys. Zero telemetry.** With nothing
configured the studio boots in **Browser Local Mode** and every note you record
stays on your machine.

---

## One repo, one product, three run modes

| | ① Browser Local | ② Self-hosted CPU | ③ Self-hosted GPU |
| :--- | :--- | :--- | :--- |
| **Requires** | a modern browser, zero install | Docker Compose (or manual FastAPI + PostgreSQL) | ② + NVIDIA driver + nvidia-container-toolkit + self-downloaded weights |
| **Database** | IndexedDB (browser) | PostgreSQL 16 | PostgreSQL 16 |
| **Pitch analysis / practice** | ✓ browser-side YIN DSP | ✓ librosa→pyin + numpy fallback chain | ✓ |
| **Transcription / OMR** | ✗ (panels honestly say self-hosting required) | ✓ Basic Pitch ONNX · Transkun · Audiveris external CLI | ✓ (faster) |
| **Offline ensemble rendering** | procedural synth (strictly labeled as such) | ✓ FluidSynth + GeneralUser GS | ✓ |
| **AI generation (ACE-Step 1.5)** | ✗ | ✓ CPU async queue (RTF ≈ 3–5, not realtime, honestly timed) | ✓ RTF 0.35–0.43 (verified on A100) |
| **Multimodal coaching (Qwen2.5-Omni)** | ✗ | ✓ CPU Thinker path (dequantized BF16 copy; GPU AWQ loading blocked = known limitation) | same CPU path (GPU AWQ pending upstream fix) |
| **Where data lives** | your browser, never uploaded | your own server | your own server |

GPU-only capabilities are **never faked in the browser** — without a self-hosted
backend the relevant panels honestly say so while everything else keeps working
(zero-env rule; degradation contract in `web/src/lib/workspaceClient.ts`).

## 12 product modules

| # | Module | Route | What it does |
| :-- | :--- | :--- | :--- |
| 1 | Home Studio | `/` | Overview workstation + global player |
| 2 | Practice Room | `/practice` | Violin live YIN pitch + vibrato readout + long-tone stability + PCM recording; piano Web MIDI + CC64 sustain + piano roll; guitar tunings / capo / chord diagrams + Viterbi DP infeasible-note detection |
| 3 | Score Studio | `/scores` | Transcribe/OMR → edit (undo/redo, piano roll) → MusicXML/MIDI export → real FluidSynth offline rendering |
| 4 | Design Studio | `/studio` | Design III shell: command palette, transport bar, adjustable panels, waveform canvas |
| 5 | Adaptive Ensemble | `/ensemble` | Causal score following + `beat_phase`/`uncertainty`/`safety_pause`; three modes explicitly separated (manual / synthetic test / real microphone) |
| 6 | Performance | `/performance` | Sectioned stage rehearsal flow |
| 7 | Exam Academy | `/exam` · `/exams` | ABRSM self-check = exact 6-component sum (30+30+30+21+21+18 = 150); **platform self-check, not an official grade** |
| 8 | AI Maestro | `/maestro` | Prescriptions strictly grounded in measured acoustics — no fabricated numbers; optional Qwen2.5-Omni multimodal upgrade |
| 9 | AI Music Studio | `/studio-music` | DAW: song-structure blocks, browser DSP (denoise/normalize/trim), WAV/LRC/SRT/WebM export, ACE-Step generation queue |
| 10 | Music Workspace | `/workspace` | 7 asset kinds, version chains, source modules, unified search; PostgreSQL / browser-local dual persistence honestly labeled |
| 11 | Instrument Doctor | `/instrument-doctor` | Acoustic hints from recordings (SNR/decay/tuning offset); **not a physical instrument diagnosis** (disclaimer field included) |
| 12 | Motion Studio | `/motion` | MediaPipe pose/hand landmarks (assets fetched locally via `npm run fetch:motion`) |

Auxiliary routes: Model Hub `/models` (engine registry; unconfigured providers
honestly show `unavailable`), `/research`, `/diagnostics`, `/gallery`,
`/upload`, `/story`.

## Screenshots

All captures are real pages from the Round 6 visual acceptance runs
(chromium 1280×800, loopback self-hosted backend attached; provenance and
selection rules in [`docs/assets/README.md`](./docs/assets/README.md)):

| | |
| :--- | :--- |
| ![Home Studio](docs/assets/home.png) | ![Practice Room](docs/assets/practice.png) |
| ![Score Studio](docs/assets/scores.png) | ![Live Ensemble](docs/assets/ensemble.png) |
| ![Exam Academy](docs/assets/exams.png) | ![AI Maestro](docs/assets/maestro.png) |

More: Model Hub [`docs/assets/models.png`](docs/assets/models.png) ·
AI Music Studio [`docs/assets/studio-music.png`](docs/assets/studio-music.png).

## Three-layer architecture

```mermaid
flowchart TB
    subgraph L1["Layer 1 · MusicIR kernel (musicir/)"]
        IR["MusicIRDocument unified score representation<br/>MusicXML/MIDI converters · undoable restoration audit"]
    end
    subgraph L2["Layer 2 · Four algorithm layers (engines/, pure Python stdlib + TS mirrors)"]
        EX["VS-Expression<br/>expression analysis: vibrato/glissando separation"]
        AL["VS-Align<br/>causal online score following"]
        VA["VAGI<br/>note inference under harmonic competition"]
        AR["VS-Arrange<br/>multi-objective playable arrangement"]
    end
    subgraph L3["Layer 3 · Open models & engines (self-acquired, weights never in Git)"]
        ACE["ACE-Step 1.5<br/>music generation"]
        QWEN["Qwen2.5-Omni<br/>multimodal coaching"]
        BP["Basic Pitch<br/>piano transcription ONNX"]
        TK["Transkun<br/>piano transcription"]
        AU["Audiveris<br/>OMR external CLI (AGPL-isolated)"]
        FS["FluidSynth +<br/>GeneralUser GS"]
        MP["MediaPipe<br/>pose/hand landmarks"]
    end
    IR --> EX
    IR --> AL
    IR --> VA
    IR --> AR
    AL -. "ensemble/accompaniment (causal follower)" .-> FS
    AR -. "arranged export" .-> TK
    EX -. "Maestro evidence" .-> QWEN
    VA -. "transcription candidate explanations" .-> BP
    AU -. "OMR entry point" .-> IR
```

- **Layer 1** MusicIR: the repo-wide unified score document model every module
  reads and writes.
- **Layer 2** Four algorithm layers: original, deterministic, reproducible
  algorithms; benchmarks report positive **and** negative results
  ([`docs/RESEARCH_ALGORITHMS.md`](./docs/RESEARCH_ALGORITHMS.md)).
- **Layer 3** Open models & engines: honestly `unavailable` when not configured,
  never fabricated; licenses and isolation boundaries in
  [`docs/THIRD_PARTY.md`](./docs/THIRD_PARTY.md).

## Quick start

### Mode ① — Browser only (zero install)

Use <https://violinsense-ai-studio.pages.dev>, or run the SPA locally:

```bash
cd web
npm ci          # or: npm install
npm run dev     # http://localhost:3000
```

No `.env`, no keys, no database. Audio never leaves the machine. (Motion Studio
needs MediaPipe assets: `npm run fetch:motion` on demand.)

### Mode ② — Self-hosted CPU (full studio)

```bash
cp deploy/.env.example deploy/.env    # deploy/.env is git-ignored; set POSTGRES_PASSWORD
docker compose -f deploy/docker-compose.yml --profile cpu up -d --build
curl http://localhost:8000/api/v1/health
```

> **UNVERIFIED (labeled honestly)**: the development cluster has no docker, so
> verification for this stack stops at "YAML structure + bidirectional
> `.env`↔code AST cross-check (L6, 14/14)". **A real docker build/run has not
> been verified**; first real builds may need one-off Debian package-name fixes,
> see [`docs/DEPLOYMENT.md`](./docs/DEPLOYMENT.md) §2.

Without Docker: `pip install -r backend/requirements.txt`, then
`uvicorn backend.app.main:app --host 0.0.0.0 --port 8000` plus a PostgreSQL DSN
in `DATABASE_URL` (empty = in-memory queue, honestly labeled). CPU generation
runs as an async queue job with `MUSICGEN_DEVICE=cpu` (RTF ≈ 3–5, not
realtime). Build the SPA with `cd web && npm run build`; the backend mounts
`web/dist` directly. Resident transcribe / musicgen / omni workers:
[`docs/DEPLOYMENT.md`](./docs/DEPLOYMENT.md) §2–§3.

### Mode ③ — Self-hosted GPU (generation + multimodal)

Mode ② **plus** an NVIDIA host with `nvidia-container-toolkit`, and model weight
directories you download yourself (weights are never redistributed from this
repo):

```bash
docker compose -f deploy/docker-compose.yml -f deploy/docker-compose.gpu.yml \
               --profile gpu up -d --build
# point VIOLINSENSE_QWEN_OMNI_PATH / VIOLINSENSE_ACE_STEP_PATH at your weight dirs
```

How to obtain models & the SoundFont (ACE-Step 1.5, Qwen2.5-Omni-7B-AWQ + CPU
dequantized copy, GeneralUser-GS.sf2, SHA256 lock procedure):
[`docs/DEPLOYMENT.md`](./docs/DEPLOYMENT.md) §5. Verified status: ACE-Step GPU
RTF 0.35–0.43 / 10.5 GiB peak (A100); Qwen2.5-Omni currently runs the CPU
dequantized Thinker path — **GPU AWQ loading is blocked = known limitation**,
reported honestly, never faked.

## Verification & testing

```bash
PYTHONPATH=. pytest backend/tests -q                     # backend engine/API/contract tests
PYTHONPATH=. python3 -m unittest discover -s tests -v    # pure-stdlib engine regressions
cd web && npm test                                       # frontend unit suites
cd web && npm run build && npm run lint                  # tsc + production build
```

Current status and the honest 25-skip ledger (each skip classified, zero
failures disguised as skips): [`docs/TESTING.md`](./docs/TESTING.md).

## Documentation map

| Document | Contents |
| :--- | :--- |
| [`docs/RELEASE_NOTES_v1.0.md`](./docs/RELEASE_NOTES_v1.0.md) | v1.0 capabilities, known limitations (honest), research results incl. negatives, evidence index |
| [`docs/DEPLOYMENT.md`](./docs/DEPLOYMENT.md) | Self-hosted CPU/GPU/Slurm deployment, model asset SHA256 locks, env cross-reference |
| [`docs/DEPLOY.md`](./docs/DEPLOY.md) | Cloudflare Pages static deployment (public experience build) |
| [`docs/POSTGRES.md`](./docs/POSTGRES.md) | PostgreSQL init, alembic migration chain 0001→0007, backup & restore |
| [`docs/api.md`](./docs/api.md) | REST API endpoint table (generated from openapi.json) |
| [`docs/API_CONTRACT.md`](./docs/API_CONTRACT.md) | API semantics: idempotency, cancellation, health probes, honest degradation |
| [`docs/RESEARCH_ALGORITHMS.md`](./docs/RESEARCH_ALGORITHMS.md) | The four original algorithms & reproduction entry points |
| [`docs/TESTING.md`](./docs/TESTING.md) | Test entry points, exit-code discipline, skip ledger |
| [`docs/THIRD_PARTY.md`](./docs/THIRD_PARTY.md) | Third-party license inventory & isolation boundaries |
| [`CHANGELOG.md`](./CHANGELOG.md) | Version history |
| [`SJTU_INTEGRATION.md`](./SJTU_INTEGRATION.md) | Research-cluster (Slurm/HPC) integration memo — not needed for open-source self-hosting |
| [`AGENTS.md`](./AGENTS.md) | Engineering conventions for contributors (human and AI) |

## License

Repository code: MIT (see `LICENSE`). Third-party components and their isolation
boundaries (AGPL Audiveris as external CLI, LGPL FluidSynth as a system library,
Apache-2.0/Qwen model families, MediaPipe) are inventoried per component in
[`docs/THIRD_PARTY.md`](./docs/THIRD_PARTY.md). Model weights and the
GeneralUser GS soundfont are downloaded at deploy time, SHA256-locked, and never
committed.
