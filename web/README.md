# ViolinSense AI Studio — Web Workstation

React 18 + TypeScript (strict) + Tailwind v3 SPA. This workspace is the **single
frontend** for all four product forms: it runs fully self-contained in **Browser
Local Mode** (zero env vars, zero API keys), and degrades honestly (never fakes)
whenever a self-hosted backend is absent — server-only panels state what they need
instead of pretending. Product-level docs live in the [root README](../README.md).

## Stack

- Vite 5 + React 18 + TypeScript (strict); React Router v6 (BrowserRouter + SPA
  fallback)
- Tailwind CSS v3 — CSS-variable semantic tokens (`studio-surface`, `text-on-surface`,
  …) shared by the Dark (Graphite) and Light (Warm Ivory) themes
- Fonts: Google Fonts CDN (Playfair Display, Plus Jakarta Sans, Noto Serif/Sans SC,
  JetBrains Mono) + Material Symbols icons
- npm layout note: the repo root is the npm **workspace root** (`workspaces: ["web"]`),
  so dependencies are hoisted to `<repo>/node_modules` — run scripts from `web/` via
  npm scripts (below) and they resolve correctly

## Run

```bash
npm install       # or: npm ci (lockfile-driven, what CI/Pages use)
npm run dev       # http://localhost:3000
npm run lint      # tsc --noEmit (type-check)
npm run build     # tsc --noEmit && vite build -> dist/
npm run preview   # serve dist/ (static shape = Cloudflare Pages)
npm test          # parser/scoreEditor/micCapture/workspaceClient/motion/performance suites
```

No `.env`, no keys, no database required. Recordings and scores persist to
IndexedDB/localStorage and never leave the machine in local mode.

## Structure (selected)

```
web/
  src/
    i18n/            en.ts · zh.ts · index.tsx (provider + useI18n)
    components/      Layout, GlobalPlayerBar, AdaptiveEnsemblePanel, score/,
                     shell/ (command palette, transport, panels, waveform canvas)
    pages/           20 client routes (see src/App.tsx)
    data/            api.ts — backend base resolution: localStorage override
                     → VITE_API_BASE_URL → '' (= pure Browser Local Mode)
    lib/             workspaceClient.ts (honest 503 degradation contract),
                     mediaLibrary.ts (IndexedDB), scoreEditor.ts, micCapture.ts, …
  public/
    samples/analysis/images/   static sample assets fetched by the SPA
    _redirects                 Cloudflare Pages SPA fallback (/* /index.html 200)
  scripts/           gen_mock_analysis.mjs (regenerate pre-computed analysis JSON
                     after editing samples) · fetchMotionAssets.mjs (MediaPipe
                     wasm/models, sha256-checked, git-ignored) · phase3_e2e.mjs
  tests/             node --test unit suites (wired through npm test)
```

## Honest degradation contract

`src/lib/workspaceClient.ts` mirrors the backend: any non-OK / non-JSON / network
outcome maps to a discriminated error, `503 + detail.reason ∈ {database_unavailable,
database_unreachable}` means "switch to browser-local storage and say so". Verified
in a real browser by `scripts/preview_verify.sbatch` (see `docs/ACCEPTANCE.md` §12).

## Deploy (Cloudflare Pages)

- Build command: `cd web && npm ci --no-audit --no-fund && npm run build`
- Output directory: `web/dist`
- `public/_redirects` (`/* /index.html 200`) makes client-side routes work.
- `VITE_API_BASE_URL`: **leave empty for the public build** (Browser Local Mode
  default; users point the Model Hub at their own backend at runtime).
- Full checklist: [`docs/DEPLOY.md`](../docs/DEPLOY.md).

## Internationalization (中英切换)

- Toggle **EN / 中文** in the top nav. Persists to `localStorage`, defaults to browser language.
- Brand name `ViolinSense AI` and technical units (`F0`, `Hz`, `cents`, `BPM`) are **not** translated.
- Add/adjust copy in `src/i18n/en.ts`; `zh.ts` is type-checked to match its shape.
