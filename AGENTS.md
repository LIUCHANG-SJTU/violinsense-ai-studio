# AGENTS.md — Engineering & Architecture Conventions

This repository is **ViolinSense AI Studio** (single product, single repository, unified architecture).

## Non-Negotiable Engineering Rules

1. **Zero Mandatory Env Vars**: The web app and Python pure-stdlib engines MUST start and pass tests with no `.env` file, no API keys, and no cloud services.
2. **No Fabricated Data or Scores**:
   - Never seed fake user practice history, fake exam totals, or fake GPU generation outputs.
   - Always label synthetic vs. real-world benchmarks, Browser Procedural Synth vs. ACE-Step GPU, and Platform Self-Checks vs. Official ABRSM Grades.
3. **Security & Secrets**:
   - API keys (optional BYOK) live strictly in server-side `.env` variables. Never expose secrets in `VITE_*`, browser storage, or Git.
   - Never hardcode private filesystem paths or server hostnames in tracked files.
4. **Database & Migrations**:
   - PostgreSQL is the primary self-hosted database (`backend/app/database/schema.sql`, `backend/alembic/`).
   - Browser Local Mode uses IndexedDB (`web/src/lib/mediaLibrary.ts`) for offline persistence.
5. **Exact Domain Math**:
   - ABRSM exam total MUST equal `piece_a (0..30) + piece_b (0..30) + piece_c (0..30) + scales_arpeggios (0..21) + sight_reading (0..21) + aural (0..18) = 150`.
   - Keep `engines/accompaniment/exam_scoring.py` and `web/src/lib/examScoring.ts` strictly synchronized.
6. **Styling & Themes**:
   - Use CSS-variable semantic tokens (`studio-surface`, `studio-inset`, `studio-input`, `text-on-surface`, `text-silver-meta`) so both Dark (Graphite) and Light (Warm Ivory) themes maintain high contrast.
7. **Verification Before Pushing**:
   - `PYTHONPATH=. python3 -m unittest discover -s tests -v`
   - `npm run build && npm run lint`
