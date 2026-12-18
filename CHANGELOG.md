# Changelog — ViolinSense AI Studio

## [1.0.0] — 2026-12-18 · 功能面定版(R5 基线 + R6.1–R6.6 + R7.0-C 交付工程)

Full notes: [`docs/RELEASE_NOTES_v1.0.md`](./docs/RELEASE_NOTES_v1.0.md)
(取代 v1.0.0-rc1 notes;rc1 基线以下历史保留于下节)。

### R6.1–R6.3(GPU 工程 / Omni CPU 路径)
- GPU smoke 验收加固(退出码传播/报告 schema/三层互斥自检)+ 工具链入库
  (`scripts/r6_gpu/`)。
- Qwen2.5-Omni **GPU AWQ 加载 Blocked = 已知限制**;手动反量化 BF16 副本
  (~21GB, SHA256 在案)打通 CPU Thinker 音频理解;Talker 暂禁,如实标注。

### R6.4(真实生成接线)
- musicgen worker 接**真实 ACE-Step 推理**:PG 队列 → GPU/CPU → WAV 全链接;
  生成验收 = 有限值 + 非静音;缺环境诚实 RuntimeError。
- 双模型能力矩阵如实入档(ACE GPU 验收进行中(R7.0 起以排队作业终态为准)/ CPU async 3.15–5.30;
  Omni CPU Functional / GPU Blocked);alembic 0006(musicgen)。

### R6.5(队列稳定性 / E2E)
- musicgen E2E GPU/CPU 双变体;CPU 异步如实计时(420s→900s);
  `MUSICGEN_DEVICE=cpu` 设备感知闸门。
- **DB 连接泄漏根因修复**(psycopg3 `with conn` 不关闭)+ 队列
  `statement_timeout=30s`。

### R6.6(Omni 产品闭环)
- Qwen2.5-Omni 接入 AI Maestro 前端(真实音频理解闭环, alembic 0007);
  Omni E2E 判据标定修正(简短事实型回答是正当形态)。

### R7.0-C(交付工程)
- README 双语(中文 + `README_EN.md`);截图入 `docs/assets/`(8 张,
  来源/收录规则入档);`docs/POSTGRES.md`(迁移链 0001→0007/备份恢复);
  `docs/api.md`(openapi 生成, 68 端点);`docs/THIRD_PARTY.md`(许可证
  审计, 核验状态列);`.env.example` 逐变量注释;DEPLOYMENT.md UNVERIFIED
  显式标注 + 模型获取方式 + worker 表;四算法复现入口。

### 已知限制(如实, 全文见 RELEASE_NOTES_v1.0 §5)
docker compose 实机 UNVERIFIED;Omni GPU AWQ Blocked(走 CPU 反量化);
MIDI 硬件/真实麦克风在环未验证;生产 PG 长运行未验证;pages.dev 待重部署。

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
