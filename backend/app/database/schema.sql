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
    job_type TEXT NOT NULL CHECK (job_type IN ('analysis', 'transcription', 'generation', 'arrangement', 'alignment', 'maestro', 'benchmark', 'omr', 'piano_transcription', 'musicgen', 'omni')),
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

-- 10. Music Workspace 统一资产层(V1.0 workflow N 建表 + R5 资产互通扩展;
--     R5 之前的库由迁移 0003→0005 原地补齐, 本段为引导新库的权威形态)。
-- 10. Music Workspace unified asset layer (tables from V1.0 workflow N,
--     extended for R5 asset interop; pre-R5 databases are upgraded in place
--     by migrations 0003→0005, and this section is the authoritative shape
--     bootstrapping fresh installs).
--
--     安全边界(如实标注): 单用户自托管为已验收模式 — owner 是客户端自报的
--     普通标签(默认 'local'), 本段不含任何认证/行级安全, owner 不构成隔离
--     边界。多用户模式未实现、未验收; 升级路径 = 真实认证(服务端校验身份,
--     不接受客户端自报)→ owner 升级为 users(id) 外键并由服务端强制作用域 →
--     跨用户隔离测试 → projects 表 + project_id 外键。设计上本段保留该路径,
--     但不虚构已实现。
--     SECURITY BOUNDARY (honest labeling): single-user self-hosting is the
--     accepted, verified mode — owner is a client-supplied plain label
--     (default 'local'); nothing here authenticates or isolates rows, and
--     owner is NOT an isolation boundary. Multi-user mode is NEITHER
--     implemented NOR accepted yet; the upgrade path = real authentication
--     (server-validated identity, client-asserted owner rejected) → owner
--     upgraded to an FK on users(id) with server-enforced scoping →
--     cross-user isolation tests → projects table + project_id FK. This
--     section keeps the path open by design but does not fake delivery.
CREATE TABLE IF NOT EXISTS workspace_assets (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner TEXT NOT NULL DEFAULT 'local',
    -- 七类资产: 乐谱/录音/生成音频/分析结果/练习记录/伴奏记录/动作分析。
    -- 与 backend/app/api/workspace.py ASSET_KINDS 及迁移 0003→0005 一致。
    -- Seven asset kinds: score / recording / generated audio / analysis /
    -- practice / accompaniment record / motion analysis. Mirrors ASSET_KINDS
    -- in workspace.py and the 0003→0005 migration chain.
    kind TEXT NOT NULL CONSTRAINT workspace_assets_kind_check CHECK (kind IN ('score', 'recording', 'generation', 'analysis', 'practice', 'accompaniment', 'motion')),
    title TEXT NOT NULL,
    meta_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    file_ref TEXT,
    -- 来源模块 slug(产生该资产的平台模块; 刻意开放集合不加 CHECK — 新模块
    -- 接入不应需要一次迁移; 已知取值: workspace | score_studio | academy |
    -- maestro | motion | exam | ensemble | performance)。
    -- Source-module slug (the platform module that produced the asset; an
    -- open set ON PURPOSE, no CHECK — onboarding a new module must not
    -- require a migration; known values: workspace | score_studio | academy
    -- | maestro | motion | exam | ensemble | performance).
    source_module TEXT NOT NULL DEFAULT 'workspace',
    -- 版本链: 指向前一版本的指针(根版本为 NULL)。FK 用 ON DELETE SET NULL:
    -- 父版本即使被裸 SQL 物理删除, 子版本也断链可查而非级联消失; API 层
    -- 仍对被引用父版本做软删保护。
    -- Version chain: pointer to the previous version (NULL = root). The FK
    -- uses ON DELETE SET NULL: if a parent is ever removed by raw SQL its
    -- children stay queryable with a severed link instead of cascading out
    -- of existence; the API layer additionally soft-delete-protects
    -- referenced parents.
    parent_asset_id UUID CONSTRAINT workspace_assets_parent_asset_id_fk REFERENCES workspace_assets(id) ON DELETE SET NULL,
    -- 项目归属(可选): 不透明标识符 ≤128 字符; 多用户模式将绑定 projects 表
    -- 外键(当前单用户 schema 无 projects 表, 不虚构)。
    -- Optional project attribution: opaque identifier ≤128 chars; multi-user
    -- mode will bind it to a projects-table FK (no projects table exists in
    -- the single-user schema — stated, not faked).
    project_id TEXT,
    -- 软删戳: 仍被引用的资产在此置位而非物理删除(删除保护)。
    -- Soft-delete stamp: referenced assets are marked, not removed.
    deleted_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
-- 常用过滤轴: owner + kind + 时间倒序分页。
-- Common filter axes: owner + kind + time-descending pagination.
CREATE INDEX IF NOT EXISTS idx_workspace_assets_owner_kind
    ON workspace_assets (owner, kind, created_at DESC);
-- 存活资产(未软删)的偏重索引 — 列表页默认只看未删除资产。
-- Partial index over live (non-soft-deleted) assets — list views exclude
-- deleted rows by default.
CREATE INDEX IF NOT EXISTS idx_workspace_assets_live
    ON workspace_assets (owner, updated_at DESC)
    WHERE deleted_at IS NULL;
-- 版本链子查指针(parent_asset_id 非空的行远少于全表 → 偏重索引)。
-- Child-pointer lookup for version chains (rows with a parent are a small
-- fraction of the table → partial index).
CREATE INDEX IF NOT EXISTS idx_workspace_assets_parent
    ON workspace_assets (parent_asset_id)
    WHERE parent_asset_id IS NOT NULL;
-- 来源模块过滤 / source-module filter axis.
CREATE INDEX IF NOT EXISTS idx_workspace_assets_source_module
    ON workspace_assets (source_module);
-- 项目归属过滤 / project-attribution filter axis.
CREATE INDEX IF NOT EXISTS idx_workspace_assets_project
    ON workspace_assets (project_id)
    WHERE project_id IS NOT NULL;

-- 练习记录: 结构化练习记录, 可引用分析类资产(user 是 PG 保留字 → 列名
-- user_key, 契约字段仍叫 user)。
-- Practice records: structured practice-session records, may reference an
-- analysis asset (USER is a PG reserved word → column user_key; the API
-- contract field stays "user").
CREATE TABLE IF NOT EXISTS practice_records (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_key TEXT NOT NULL,
    session_meta JSONB NOT NULL DEFAULT '{}'::jsonb,
    analysis_ref TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_practice_records_user_time
    ON practice_records (user_key, created_at DESC);

-- 标签随资产硬删级联清理; 软删保留标签以便恢复。
-- Tags cascade on hard delete; soft-deleted assets keep theirs for recovery.
CREATE TABLE IF NOT EXISTS asset_tags (
    asset_id UUID NOT NULL REFERENCES workspace_assets(id) ON DELETE CASCADE,
    tag TEXT NOT NULL,
    PRIMARY KEY (asset_id, tag)
);
-- 反向索引: 按标签搜资产(tag 搜索端点的主路径)。
-- Reverse index: find assets by tag (primary path of tag search).
CREATE INDEX IF NOT EXISTS idx_asset_tags_tag
    ON asset_tags (tag, asset_id);
