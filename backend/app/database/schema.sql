-- ViolinSense AI Studio — PostgreSQL 16 + pgvector Core Schema (V0.3)
-- Supports: MusicIR versioning, acoustic & motion analysis, ABRSM exam records,
-- semantic music embeddings (pgvector), persistent SKIP LOCKED GPU job queue,
-- training/evaluation provenance, and upstream license audit records.

CREATE EXTENSION IF NOT EXISTS "pgcrypto";
-- pgvector 按需启用: 部分自托管环境未安装该扩展, 缺失时 music_embeddings
-- 降级为 JSONB 存储向量(功能受限但不阻断整库初始化)。见下方 DO 块。
-- pgvector is enabled on demand; without it the embeddings table degrades
-- to JSONB storage so the core schema still applies cleanly.
DO $$
BEGIN
    CREATE EXTENSION IF NOT EXISTS "vector";
EXCEPTION
    WHEN OTHERS THEN
        RAISE NOTICE 'pgvector unavailable; music_embeddings falls back to JSONB storage';
END
$$;

-- 1. Users & Roles (Local-first, privacy-by-default for minors)
CREATE TABLE IF NOT EXISTS users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email TEXT UNIQUE,
    display_name TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'learner' CHECK (role IN ('learner', 'teacher', 'researcher', 'admin')),
    locale TEXT NOT NULL DEFAULT 'en' CHECK (locale IN ('en', 'zh')),
    is_minor BOOLEAN NOT NULL DEFAULT FALSE,
    local_only_media BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. Instruments Registry
CREATE TABLE IF NOT EXISTS instruments (
    id TEXT PRIMARY KEY, -- e.g. 'violin', 'piano', 'guitar'
    display_name_en TEXT NOT NULL,
    display_name_zh TEXT NOT NULL,
    tuning_midi INT[] NOT NULL DEFAULT '{}',
    midi_low INT NOT NULL,
    midi_high INT NOT NULL,
    polyphony_max INT NOT NULL DEFAULT 1,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb
);

-- 3. Scores & Versioned MusicIR Storage
CREATE TABLE IF NOT EXISTS scores (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id UUID REFERENCES users(id) ON DELETE SET NULL,
    slug TEXT UNIQUE,
    title TEXT NOT NULL,
    composer TEXT NOT NULL DEFAULT 'Unknown',
    primary_instrument TEXT REFERENCES instruments(id),
    source_format TEXT NOT NULL DEFAULT 'musicir',
    license TEXT NOT NULL DEFAULT 'CC-BY-4.0',
    is_public BOOLEAN NOT NULL DEFAULT FALSE,
    active_version_id UUID,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS score_versions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    score_id UUID NOT NULL REFERENCES scores(id) ON DELETE CASCADE,
    version_number INT NOT NULL,
    parent_version_id UUID REFERENCES score_versions(id) ON DELETE SET NULL,
    change_summary TEXT NOT NULL DEFAULT '',
    musicir_json JSONB NOT NULL,
    musicxml_sha256 TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (score_id, version_number)
);

CREATE TABLE IF NOT EXISTS score_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    score_version_id UUID NOT NULL REFERENCES score_versions(id) ON DELETE CASCADE,
    part_id TEXT NOT NULL,
    measure_number INT NOT NULL,
    onset_beats DOUBLE PRECISION NOT NULL,
    duration_beats DOUBLE PRECISION NOT NULL,
    midi_pitch INT,
    fingering_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    articulation_json JSONB NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS idx_score_events_ver_onset ON score_events (score_version_id, onset_beats);

-- 4. Audio Assets & Practice Sessions
CREATE TABLE IF NOT EXISTS audio_assets (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id UUID REFERENCES users(id) ON DELETE SET NULL,
    storage_uri TEXT NOT NULL,
    mime_type TEXT NOT NULL DEFAULT 'audio/wav',
    duration_sec DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    sample_rate INT NOT NULL DEFAULT 22050,
    sha256 TEXT NOT NULL,
    source_meta JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS practice_sessions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID REFERENCES users(id) ON DELETE SET NULL,
    instrument_id TEXT REFERENCES instruments(id),
    score_version_id UUID REFERENCES score_versions(id) ON DELETE SET NULL,
    audio_asset_id UUID REFERENCES audio_assets(id) ON DELETE SET NULL,
    recording_type TEXT NOT NULL DEFAULT 'phrase',
    target_note TEXT,
    target_a4_hz DOUBLE PRECISION NOT NULL DEFAULT 440.0,
    summary_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    feedback_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS performance_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id UUID NOT NULL REFERENCES practice_sessions(id) ON DELETE CASCADE,
    score_event_id UUID REFERENCES score_events(id) ON DELETE SET NULL,
    time_sec DOUBLE PRECISION NOT NULL,
    detected_midi DOUBLE PRECISION,
    cents_error DOUBLE PRECISION,
    alignment_state TEXT NOT NULL DEFAULT 'tracking',
    confidence DOUBLE PRECISION NOT NULL DEFAULT 0.0
);
CREATE INDEX IF NOT EXISTS idx_perf_events_session_time ON performance_events (session_id, time_sec);

-- 5. Acoustic & Motion Features (Motion kept local-only unless explicitly opted in)
CREATE TABLE IF NOT EXISTS acoustic_features (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id UUID NOT NULL REFERENCES practice_sessions(id) ON DELETE CASCADE,
    engine_name TEXT NOT NULL,
    pitch_curve_json JSONB NOT NULL,
    vibrato_segments_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    glissando_segments_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS motion_features (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id UUID NOT NULL REFERENCES practice_sessions(id) ON DELETE CASCADE,
    capture_mode TEXT NOT NULL DEFAULT 'local_pose_summary',
    bow_straightness_score DOUBLE PRECISION,
    wrist_tension_flag BOOLEAN NOT NULL DEFAULT FALSE,
    summary_metrics_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 6. Versioned Exam Syllabuses (ABRSM / Graded Training)
CREATE TABLE IF NOT EXISTS exam_syllabuses (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    board TEXT NOT NULL DEFAULT 'ABRSM',
    instrument_id TEXT NOT NULL REFERENCES instruments(id),
    grade INT NOT NULL CHECK (grade BETWEEN 1 AND 8),
    syllabus_year TEXT NOT NULL,
    official_url TEXT NOT NULL,
    requirements_json JSONB NOT NULL,
    verified_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (board, instrument_id, grade, syllabus_year)
);

CREATE TABLE IF NOT EXISTS exam_attempts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID REFERENCES users(id) ON DELETE SET NULL,
    syllabus_id UUID REFERENCES exam_syllabuses(id) ON DELETE SET NULL,
    session_id UUID REFERENCES practice_sessions(id) ON DELETE SET NULL,
    rubric_scores_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    total_score INT,
    band TEXT,
    drill_recommendations_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 7. Semantic Music Embeddings (pgvector; JSONB fallback without the extension)
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector') THEN
        CREATE TABLE IF NOT EXISTS music_embeddings (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            entity_type TEXT NOT NULL CHECK (entity_type IN ('score', 'score_segment', 'session', 'drill')),
            entity_id UUID NOT NULL,
            model_name TEXT NOT NULL,
            embedding vector(384) NOT NULL,
            metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
    ELSE
        CREATE TABLE IF NOT EXISTS music_embeddings (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            entity_type TEXT NOT NULL CHECK (entity_type IN ('score', 'score_segment', 'session', 'drill')),
            entity_id UUID NOT NULL,
            model_name TEXT NOT NULL,
            embedding JSONB NOT NULL,  -- degraded storage: array of floats; add pgvector to enable ANN search
            metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
    END IF;
END
$$;
CREATE INDEX IF NOT EXISTS idx_music_embeddings_entity ON music_embeddings (entity_type, entity_id);

-- 8. Model Registry & Persistent SKIP LOCKED Inference Job Queue
CREATE TABLE IF NOT EXISTS model_registry (
    id TEXT PRIMARY KEY,
    family TEXT NOT NULL, -- 'acoustic', 'generation', 'multimodal', 'transcription', 'alignment', 'motion'
    version TEXT NOT NULL,
    license TEXT NOT NULL,
    requires_gpu BOOLEAN NOT NULL DEFAULT FALSE,
    local_path_env TEXT,
    status TEXT NOT NULL DEFAULT 'unavailable' CHECK (status IN ('ready', 'unavailable', 'planned', 'external_api')),
    capabilities JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS inference_jobs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    job_type TEXT NOT NULL CHECK (job_type IN ('analysis', 'transcription', 'generation', 'arrangement', 'alignment', 'maestro', 'benchmark', 'omr', 'piano_transcription')),
    status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled', 'dead_letter')),
    priority INT NOT NULL DEFAULT 100,
    payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    result_json JSONB,
    error_message TEXT,
    worker_id TEXT,
    attempts INT NOT NULL DEFAULT 0,
    max_attempts INT NOT NULL DEFAULT 3,
    idempotency_key TEXT,
    lease_token UUID,
    lease_expires_at TIMESTAMPTZ,
    heartbeat_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_inference_jobs_claim ON inference_jobs (status, priority, created_at);
-- 幂等键: 同键且未完结的任务唯一, 重复提交返回既有任务而非重复消耗 GPU
-- Idempotency: one non-terminal job per key; duplicate submits reuse it.
CREATE UNIQUE INDEX IF NOT EXISTS uq_inference_jobs_idempotency_active
    ON inference_jobs (idempotency_key)
    WHERE idempotency_key IS NOT NULL AND status IN ('queued', 'running');

-- 9. Research Provenance: Training, Evaluation & Upstream Asset Audit
CREATE TABLE IF NOT EXISTS training_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    experiment_name TEXT NOT NULL,
    track TEXT NOT NULL, -- 'expressive_pitch', 'playability_arrangement', 'online_alignment'
    git_commit TEXT,
    slurm_job_id TEXT,
    config_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    metrics_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    checkpoint_uri TEXT,
    status TEXT NOT NULL DEFAULT 'planned',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS evaluation_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    benchmark_suite TEXT NOT NULL DEFAULT 'ViolinSense-Bench',
    engine_name TEXT NOT NULL,
    git_commit TEXT,
    metrics_json JSONB NOT NULL,
    fixtures_sha256 TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS asset_provenance (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    asset_name TEXT NOT NULL UNIQUE,
    source_url TEXT NOT NULL,
    pinned_version TEXT NOT NULL,
    spdx_license TEXT NOT NULL,
    redistribution_tier TEXT NOT NULL CHECK (redistribution_tier IN ('product_ok', 'research_only', 'link_only', 'isolated_cli')),
    sha256 TEXT,
    size_bytes BIGINT NOT NULL DEFAULT 0,
    audited_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
