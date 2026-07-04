# ViolinSense AI — Web (V0)

Violin acoustic analysis & AI music studio shell, engineered from the Google Stitch
"Scientific Music Studio" design into **React + TypeScript + Tailwind v3**.

> V0 uses **public sample mock data** and **pre-computed analysis JSON**. No student
> recordings, no ACE-Step, no backend, no GPU generation. AI generation is a shell only.

## Stack

- Vite 5 + React 18 + TypeScript (strict)
- Tailwind CSS v3 — tokens ported verbatim from the Stitch design system (`tailwind.config.js`)
- React Router v6 (BrowserRouter + a Cloudflare `_redirects` for SPA deep links)
- Fonts: Playfair Display (headlines) + Geist (body / data) + Material Symbols (icons)

## Run

```bash
npm install
npm run dev      # http://localhost:5173
npm run lint     # tsc --noEmit (type-check)
npm run build    # tsc --noEmit && vite build -> dist/
npm run preview  # serve dist/
```

## Structure

```
web/
  src/
    i18n/         en.ts · zh.ts · index.tsx (provider + useI18n)
    components/   TopNav, Footer, Layout, Waveform, PitchCurve, LanguageToggle, Icon, ScrollToTop
    pages/        Home, Gallery, Analysis, Studio, Upload, Story
    data/         types.ts · api.ts (fetch manifest / analysis)
    lib/wave.ts   deterministic waveform helper
  public/
    samples/manifest.json      5 curated public samples
    analysis/<id>.json         pre-computed analysis per sample
    _redirects                 Cloudflare Pages SPA fallback
  scripts/gen_mock_analysis.mjs   regenerates the mock JSON (run after editing samples)
```

## Internationalization (中英切换)

- Toggle **EN / 中文** in the top nav. Persists to `localStorage`, defaults to browser language.
- Brand name `ViolinSense AI` and technical units (`F0`, `Hz`, `cents`, `BPM`) are **not** translated.
- MIR code-tags (`PITCH_TRACKING`, `F0_TRACKING`, …) stay identical in both languages.
- Add/adjust copy in `src/i18n/en.ts`; `zh.ts` is type-checked to match its shape.

## Mock data

`scripts/gen_mock_analysis.mjs` hand-authors a cents curve per sample, then **computes**
`mean/median/std F0`, `mean/median cents error`, and `stable-frames ratio` from that curve —
so every metric card is internally consistent with the pitch curve shown.

Re-generate after editing samples:

```bash
node scripts/gen_mock_analysis.mjs
```

## Deploy (Cloudflare Pages)

- Build command: `npm run build`
- Output directory: `dist`
- `public/_redirects` (`/* /index.html 200`) makes client-side routes work.
