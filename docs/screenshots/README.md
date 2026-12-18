# Screenshots — provenance / 截图来源

All images in this directory are **real pages** of ViolinSense AI Studio, captured
during the Round 6 visual acceptance run:

- Source job: Slurm **51482472** (2026-12-17, `release_visual.sbatch`, 64c512g partition)
- Tree: `integration/v04-verified` @ `3213567` (build stage ran in that job; visual
  acceptance `VISUAL_SHOTS=76/76`, `VISUAL_FAILURES=0`, interaction assertions PASS)
- Rendering: headless chromium, **1280×800**, dark (Graphite) theme
- Backend state: **self-hosted FastAPI on loopback attached** (job-private
  PostgreSQL migration in that run was broken → Workspace page honestly shows the
  HTTP 500 degradation banner in some captures; the six images selected here show
  pages whose content is representative regardless of that incident)
- Full capture set (4 viewports × 19 routes, GPFS, outside the repo):
  `~/violinsense/r6/screenshots/`

本目录图片均为 Round 6 视觉终验作业 **51482472** 的真实页面截图(chromium,
1280×800, 深色主题, loopback 自托管后端在线), 完整 76 张留档 GPFS 仓库外;
本目录仅收录 README 引用的 6 张。
