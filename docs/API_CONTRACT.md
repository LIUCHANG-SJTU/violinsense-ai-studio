# ViolinSense AI Studio — REST API Contract (V0.4)

Base URL: configurable via `VITE_API_BASE_URL` or Runtime Model Hub (`/models`). Defaults to empty (Browser Local Mode).

## 1. Health & Model Discovery

### `GET /api/v1/health`
Returns service version (`0.4.0`), database backend status, and CUDA GPU availability.

### `GET /api/v1/models`
Returns live availability of self-hosted models (`Qwen2.5-Omni-7B-AWQ`, `ACE-Step 1.5`, `Basic Pitch`, `torchcrepe`, `Transkun`) and server-side BYOK providers (`configured_server_side` vs `not_configured`). Never leaks secret key values.

---

## 2. Acoustic Analysis

### `POST /api/v1/analysis` (multipart/form-data)
- Fields: `file` (audio), `title`, `target_note`, `recording_type`, `a4_hz`
- Returns: `{ analysis_id, analysis }` containing `pitch_curve`, `summary`, `feedback`, and `meta.vibrato`.

---

## 3. MusicIR Scores, Arrangement & Restoration

### `POST /api/v1/scores/arrange`
- Body: `{ score: MusicIRDocument, target_instrument: "violin"|"piano"|"guitar", mode: "faithful"|"beginner"|"performance"|"ensemble" }`
- Returns: arranged `MusicIRDocument` + playability conversion report.

### `POST /api/v1/scores/restore/audit`
- Body: `{ score: MusicIRDocument }`
- Returns: list of undoable `RepairCandidate` items (measure underflow, out-of-range octave errors).

---

## 4. Async Generation & Job Queue

### `POST /api/v1/generation`
- Body: `{ prompt, bpm, duration_sec, seed, style, lyrics?, idempotency_key? }`
- Idempotency: Supplying an identical `idempotency_key` while an active job exists returns the existing `JobRecord` rather than duplicating GPU work.
- Returns: `{ job_id, status, ... }`

### `GET /api/v1/jobs` & `GET /api/v1/jobs/{job_id}`
- Lists or fetches job status (`queued | running | succeeded | failed | cancelled | dead_letter`).

### `POST /api/v1/jobs/{job_id}/cancel`
- Cancels a `queued` or `running` job and clears its worker lease.

---

## 5. Evidence-Grounded AI Maestro

### `POST /api/v1/maestro/chat`
- Body: `{ message, language: "en"|"zh", evidence: { instrument?, target_note?, mean_cents_error?, ... } }`
- Returns: `{ reply, provider, grounded: true }`
