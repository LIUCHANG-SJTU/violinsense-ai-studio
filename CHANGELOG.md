# Changelog — ViolinSense AI Studio

## [1.0.0-rc1] — 2026-12-17 · Public Release Candidate

Full notes: [`docs/RELEASE_NOTES_v1.0.0-rc1.md`](./docs/RELEASE_NOTES_v1.0.0-rc1.md).

- **Four product forms**: ViolinSense Web (public static build on Cloudflare Pages,
  Browser Local Mode) / Studio (self-hosted FastAPI + PostgreSQL + optional GPU) /
  Research (engines + benchmarks) / Academy (evidence-gated practice).
- **R5-R6 workflows shipped**: Smart Score Studio (real Transkun/OMR/FluidSynth
  chains), Workspace asset interop (7 kinds, version chains, dual persistence with
  honest 503 degradation), Adaptive Ensemble (9-note closed-loop E2E), Design III
  shell, Academy service, AI Maestro (evidence-grounded, zero fabricated metrics),
  multi-objective Arranger, VS-Align V3 / VAGI / VS-Expression research line with
  **negative results preserved**.
- **Release engineering**: Cloudflare Pages config + SPA `_redirects`; dual-form
  release verification (`scripts/preview_verify.sbatch`: vite preview + loopback
  uvicorn); security boundary audit (cluster paths redacted from `benchmarks/`
  evidence); 25-skip test ledger (`docs/TESTING.md §6`); alembic chain 0001→0005.

## [0.4.0] — Final Engineering & Commercial Workstation Upgrade

### Critical Fixes
- **ABRSM 150-Point Arithmetic Fix (`engines/accompaniment/exam_scoring.py`, `web/src/lib/examScoring.ts`, `web/src/pages/Exams.tsx`)**: Replaced arbitrary weighted formula with exact 6-component sum (`30 + 30 + 30 + 21 + 21 + 18 = 150`), strict bounds enforcement, and `Incomplete` guard when any component is unentered. Removed pre-seeded fake `latestEvidence` so fresh launches never show fabricated scores.
- **Zero-Env Startup Guarantee**: Removed all mandatory environment variable checks so Browser Local Mode launches cleanly with zero `.env` or API keys.

### Premium UI & Architecture Upgrades
- **Unified Design Tokens & Themes**: Full **Dark (Graphite Deep)**, **Light (Warm Ivory)**, and **System** theme switching with Classical Amber (`#B87333`) and Low-Saturation Acoustic Teal (`#2EA89C`) accents.
- **Collapsible Desktop Rail & Persistent Global Bottom Player**: Cross-page audio player (`GlobalPlayerBar.tsx`) with seekable waveform, speed, loop, volume, lyrics/queue drawers, favorite toggle, and WAV download.
- **Real IndexedDB Persistence (`web/src/lib/mediaLibrary.ts`)**: Persistent browser storage (`violinsense_v04_db`) for tracks, scores, practice history, and exam attempts with zero fabricated history.

### Workspace Upgrades
- **Practice Room**: Violin live vibrato readout, built-in metronome, long-tone stability score, and direct PCM WAV recording to IndexedDB; Piano Web MIDI CC64 sustain pedal, Piano Roll stream, chord recognizer, and L/R hand split; Guitar alternate tunings (`Standard`, `Drop D`, `DADGAD`, `Open G`), Capo slider, SVG chord diagrams, and Viterbi DP infeasible-note detection.
- **Score Studio**: Interactive note/rest editing, Undo + Redo, measure loop playback, bidirectional `.musicxml` & binary `.mid` import/export, IndexedDB score saving, and cross-instrument conversion-loss report.
- **AI Music DAW Studio**: 3-column workstation with Song Structure blocks, explicitly labeled Browser Procedural WAV Synth, browser DSP (90Hz HPF Denoise, -1 dBFS Normalize, Trim), real `.wav`/`.txt`/`.lrc`/`.srt`/`.webm` visualizer video export, and ACE-Step 1.5 GPU job queue.
- **Ensemble**: Explicit 3-mode separation (Manual Trigger / Synthetic Test / Real Microphone), `beat_phase`, `uncertainty`, and `safety_pause` state.
- **Backend & Database**: Added `idempotency_key` deduplication and `POST /api/v1/jobs/{job_id}/cancel`, plus Alembic initial migration scaffold (`backend/alembic/`).

---

## [0.3.0] — Multi-Instrument Platform & Research Engines
- Introduced MusicIR unified representation, Expressive Violin Pitch/Vibrato separation, Guitar Viterbi DP fingering, Causal Online Score Follower, Undoable OMR Restoration Auditor, ModelGateway, and 18-repo upstream manifest.

## [0.2.0] — Local Acoustic Backend & Browser YIN Engine
- Added FastAPI acoustic analysis API, browser Web Audio YIN pitch analyzer, bilingual EN/ZH UI, and sample gallery.

## [0.1.0] — Initial ViolinSense MVP
- Initial acoustic pitch curve viewer and static studio shell.
