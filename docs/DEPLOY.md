# Cloudflare Pages 部署配置 / Cloudflare Pages Deployment (ViolinSense Web)

> 范围 / Scope: V1.0-R6 Agent D 新增。覆盖**公开体验版**(纯静态 SPA, Browser Local
> Mode)在 Cloudflare Pages 的构建配置与 SPA 路由约定。自托管(backend + PostgreSQL
> + GPU)的部署见 [`DEPLOYMENT.md`](./DEPLOYMENT.md) — 两份文档不互相替代。
>
> **部署状态如实标注 / Deployment status (honest):** `PENDING_PI(重部署)`.
> 生产站点 <https://violinsense-ai-studio.pages.dev> **在线**(2026-12-18 实测:
> `/` 与 `/ensemble` 均 200 text/html, `_redirects` SPA 回退生效), 但其服务的是
> **旧 V0 构建**(首页 title `ViolinSense AI — Precision Acoustic Analysis`,
> 资产 `assets/index-zuUgfDkf.js`, 字体含 Geist — 均为 V0 时代特征, 与本仓
> `web/index.html` 的现版 title `ViolinSense AI Studio — Precision Music
> Intelligence` 不符)。即: Pages 项目已存在且可用, 但**需要按本文档从当前树
> 重新部署**才能呈现 v1.0.0-rc1。本仓库内**没有** Cloudflare API 凭证、
> wrangler 配置或部署流水线; 由 PI 在 Cloudflare 侧操作。
> The production Pages project is live but serves a stale V0-era build (verified
> 2026-12-18); it must be redeployed from the current tree per this document.
> No Cloudflare credentials ship in this repo — no fabricated "deployment
> succeeded" claim.

---

## 1. Pages 构建配置 / Build configuration

Git 集成模式(Git integration, 推荐): Pages 项目 `violinsense-ai-studio` 连接
GitHub 仓库 `LIUCHANG-SJTU/violinsense-ai-studio`,分支 `main`(或集成分支)。

| 配置项 / Setting | 值 / Value |
| --- | --- |
| Framework preset | None(Vite 自定义) |
| Build command | `cd web && npm ci --no-audit --no-fund && npm run build` |
| Build output directory | `web/dist` |
| Root directory | 仓库根(默认, 留空)/ repo root (default) |
| NODE_VERSION(环境变量) | `22`(集群实证版本 v22.23.2 — job 51496843 构建链;Vite 5 要求 ≥ 18, 显式 pin 防止构建镜像漂移) |
| 必需环境变量 / Required env vars | **无 / none** — 零强制环境变量(AGENTS.md #1) |

### 环境变量语义 / Environment variable semantics

| 变量 | 是否必填 | 语义 |
| --- | --- | --- |
| `NODE_VERSION` | 建议 / recommended | `22`(见 §1 配置表;仅控制 Pages 构建镜像的 Node 版本) |
| `VITE_API_BASE_URL` | **公开版留空 / leave empty for the public build** | 编译期烘焙进 bundle 的后端地址。**公开体验版必须留空**:空值 = 前端从不探测后端,直接进 Browser Local Mode;用户日后可在 Model Hub(`/models`)用 localStorage 运行时覆盖指向自己的自托管后端。设置了它等于把你的后端地址写死进公开 bundle。 |

`npm run build` = `tsc --noEmit && vite build` — 类型检查失败即构建失败,Pages 会
如实显示构建失败而不是部署坏产物。

## 2. SPA 路由 / SPA routing (`_redirects`)

仓库文件 `web/public/_redirects`(Vite 构建时原样复制进 `web/dist/_redirects`):

```
/*    /index.html   200
```

- 作用:深链(`/ensemble`、`/workspace`、`/scores` 等 20 条客户端路由,见
  `web/src/App.tsx`)在直接访问或刷新时回退到 SPA 入口;静态资源(`/assets/*`
  哈希文件名)优先按真实文件命中,不受影响。
- `/api/*` 语义(如实):纯静态托管上不存在 API。`_redirects` 会把
  `/api/v1/health` 等路径也回成 `index.html`(200, HTML)。前端的契约是
  **任何非健康响应一律降级**(非 JSON 体解析失败 → `probeBackendHealth` 返回
  `null` → Browser Local Mode),因此不会白屏、不会伪造后端在线。已在真实
  chromium 验证(§4)。这正是"公开体验版无后端"的预期形态。
- 不要在 Pages 上配反向代理指向别人的后端;需要后端的用户应走自托管(见
  `DEPLOYMENT.md`),并把 Model Hub 指向自己的实例。

## 3. 直接上传替代方案 / Direct-upload alternative (wrangler, 可选)

不走 Git 集成时,可在有 Cloudflare 凭证的机器上(凭证不进本仓库):

```bash
cd web && npm ci && npm run build
npx wrangler pages deploy dist --project-name=violinsense-ai-studio
```

## 4. 本仓库侧已验证内容 / What is verified from the repo (honest ladder)

验收分层,与 `DEPLOYMENT.md` 的分层纪律一致 — 下层通过不冒充上层:

1. **产物完整性 / dist integrity**(已验证,Slurm job **51496843**, @ `3213567`):
   `npm run build` rc=0;`web/dist/index.html` 存在;`assets/*` 哈希资源非空且
   与 index.html 引用一一对应;`_redirects` 进入 dist;产物内零
   集群路径/凭证样式串(见 Release Notes §Evidence)。
2. **SPA 行为等价验证 / SPA behavior**(已验证, 同作业):`vite preview`(与
   Pages 同为纯静态托管形态)下:首页 200 并如实进入 Browser Local Mode;9 条
   深链全部 200 + `text/html` 且真实渲染非空 DOM、零 `pageerror`;服务端专属页
   (Maestro / AI Music Studio / Upload / Score Studio 转录区)显示自托管要求
   文案而非假数据。
3. **503 诚实降级 / 503 degradation**(已验证, 同作业):loopback uvicorn(零
   环境变量, 无 PostgreSQL)挂同一 dist:`/api/v1/workspace/assets` 返回
   `503` + 机读 `detail.reason=database_unavailable`;浏览器端 Workspace 页
   如实显示"降级为浏览器本地存储"且不白屏。
4. **Pages 实机部署 / Real Pages deployment** — `PENDING_PI(重部署)`:
   站点在线但服务旧 V0 构建(见文档头部实测), 需 PI 在 Cloudflare 侧按本配置
   重新部署(Git 集成或 wrangler)。验收清单:
   - [ ] Pages 构建日志 rc=0,输出目录 `web/dist`
   - [ ] 首页 HTML title = `ViolinSense AI Studio — Precision Music Intelligence`
         (当前构建特征; 旧构建为 `ViolinSense AI — Precision Acoustic Analysis`)
   - [ ] `https://violinsense-ai-studio.pages.dev/` 200 且进入 Browser Local Mode
   - [ ] 深链抽样(至少 `/ensemble`、`/workspace`、`/scores`)刷新后正常渲染
   - [ ] `/_redirects` 生效(`curl -I https://violinsense-ai-studio.pages.dev/ensemble` 返回 200 HTML — 2026-12-18 已实测生效, 旧构建同样命中此约定)
   - [ ] Model Hub 未配置后端时显示本地模式(无报错弹窗)

以上 4 层不得互相冒充;第 4 层完成前,发布物状态 = **可部署产物 + 配置就绪 +
线上旧构建待重部署**。
