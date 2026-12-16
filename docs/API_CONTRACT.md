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
- Fields: `file` (audio), `title`, `target_note`, `recording_type`, `a4_hz`(可选, 380–500 Hz; 音名换算按请求者音乐会音高) — 后端已实际接收
- Returns: `{ analysis_id, analysis }` containing `pitch_curve`, `summary`, `feedback`, and `meta.vibrato`.

---

## 3. MusicIR Scores, Arrangement & Restoration

实现路由前缀为 `/score`(单数) — 实现与本文档已对齐; 历史草案中的 `/scores` 已废弃。
Actual router prefix is `/score` (singular) — doc now matches the implementation;
the earlier `/scores` draft is deprecated.

### `POST /api/v1/score/arrange`
- Body: `{ score: MusicIRDocument, target_instrument: "violin"|"piano"|"guitar", mode: "faithful"|"beginner"|"performance"|"ensemble" }`
- Returns: arranged `MusicIRDocument` + playability conversion report.

### `POST /api/v1/score/restore/audit`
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

### `POST /api/v1/maestro/feedback`
实现路由 — 历史草案中的 `/maestro/chat` 已废弃。
Actual route; the earlier `/maestro/chat` draft is deprecated.
- Body: `{ question, instrument: "violin"|"piano"|"guitar", language: "en"|"zh", preferred_provider, evidence: { target_note?, mean_cents_error?, ... } }`
- Returns: `{ reply: { en, zh }, provider, provider_used, grounded, citations... }` — 无 API key 时 `provider_used = "deterministic-maestro"`(诚实回退, 不伪造在线模型)。

---

## 6. Score Studio (B1): Transcription MusicIR Edit & Export (V0.6)

All four endpoints require a **succeeded** `transcription` job; otherwise `409`.
Unknown job id → `404`. OMR / Transkun 光学识谱引擎当前 unavailable — 无成功转录任务时
这些端点不会合成任何乐谱(no synthetic fallback)。

### `GET /api/v1/score-studio/transcriptions/{job_id}`
- Returns: `{ job_id, status, edited, musicir (MusicIRDocument, schema-validated), exports: { midi_url, musicxml_url } }`
- 编辑覆盖层(`edited: true`)优先于原始 Worker 产物; 原始 attempt 产物保持不可变。

### `PUT /api/v1/score-studio/transcriptions/{job_id}/notes`
- Body: `{ ops: [{ op: "set_pitch"|"delete"|"add", event_id?, pitch?, onset_beats?, duration_beats? }], part_id? }`
  - `set_pitch`: 必填 `event_id` + `pitch`(0–127); `delete`: 必填 `event_id`;
    `add`: 必填 `pitch`(onset 缺省接续尾部, duration 缺省 1 拍)。
- Returns: `{ job_id, edited: true, applied_ops, was_edited_before, musicir }`
- 持久化: 编辑写入 `DATA_DIR/score_studio/transcriptions/{job_id}.edited.json`(原子写)。
  编辑后经 `MusicIRDocument.validate()` 校验, 非法编辑 → `422`; 事件不存在 → `404`。

### `GET /api/v1/score-studio/transcriptions/{job_id}/export/midi`
- Returns `audio/midi` bytes (SMF, `MThd` header) — pretty_midi 编码, 精确音符时间(不量化),
  tempo 取文档值。

### `GET /api/v1/score-studio/transcriptions/{job_id}/export/musicxml`
- Returns `application/vnd.recordare.musicxml+xml` — 仓库统一 `musicir.converters.musicxml`
  writer(`score-partwise` 4.0, 纯 stdlib; 与 `/api/v1/scores` 导出端点同一实现,
  不引入 partitura — 其包导入期会尝试 ftp 下载音色库, 离线不可用)。
  记谱说明: `<note>` 按 measure 分组、组内 onset 排序(divisions=4, 16th 分辨率);
  小节内空拍不插显式 rest — 绝对 onset 由 MIDI 导出保留(不量化)。
