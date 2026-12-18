# Screenshots — provenance / 截图来源

All images in this directory are **real pages** of ViolinSense AI Studio, captured
during the Round 6 visual acceptance runs (not mockups, not edited renders):

- Source jobs: Slurm **51482472** (2026-12-17, `release_visual.sbatch`,
  76/76 viewports) and the R6.4 per-page acceptance harness (job **51542920**,
  12/12 suites green) — same tree family, `integration/v04-verified` @ `3213567`
- Rendering: headless chromium, **1280×800**, dark (Graphite) theme
- Backend state: **self-hosted FastAPI on loopback attached**
- Selection rule (仓库治理): only images referenced by README / docs are kept,
  total < 5 MB, at most 2 images per product page. The Workspace capture of this
  batch shows an HTTP-500 degradation banner (job-private PG incident in that
  run) and is therefore **not** included; the honest-degradation behavior itself
  is documented in `docs/DEPLOYMENT.md` and `docs/RELEASE_NOTES_v1.0.md`.
- Full capture set (4 viewports × 19 routes) is archived outside the repo
  (GPFS `r6/screenshots/`, not distributed with the open-source repo).

本目录图片均为 Round 6 视觉验收作业(**51482472** / R6.4 逐页验收 **51542920**,
12/12 全绿)的真实页面截图 — chromium 1280×800, 深色主题, loopback 自托管后端
在线。收录规则: 只留 README/docs 实际引用的图片, 总量 <5MB, 每页至多 2 张;
该批次的 Workspace 截图带作业私有 PG 事故的 HTTP-500 降级横幅, 不予收录
(降级行为本身在 DEPLOYMENT.md / RELEASE_NOTES_v1.0.md 如实入档)。
完整 76 张留档集群 GPFS, 不随开源仓库分发。

| File | Page | Slurm job |
| --- | --- | --- |
| `home.png` | `/` Home Studio | 51482472 |
| `practice.png` | `/practice` Practice Room | 51482472 |
| `scores.png` | `/scores` Score Studio | 51482472 |
| `ensemble.png` | `/ensemble` Adaptive Ensemble | 51482472 |
| `models.png` | `/models` Model Hub | 51482472 |
| `studio-music.png` | `/studio-music` AI Music Studio (DAW) | 51482472 |
| `maestro.png` | `/maestro` AI Maestro | 51542920 |
| `exams.png` | `/exams` Exam Academy | 51542920 |
