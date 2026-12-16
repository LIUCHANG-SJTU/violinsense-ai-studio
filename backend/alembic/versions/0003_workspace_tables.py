"""0003: Music Workspace unified persistence tables (V1.0 workflow N).

EN: Adds the three workspace tables on top of the existing schema —
    workspace_assets (unified assets across score / recording / generation /
    analysis / practice), practice_records (structured practice-session
    records) and asset_tags (many-to-many labels with FK cascade).
    Idempotent (CREATE ... IF NOT EXISTS) so it can run on any database that
    already applied 0001/0002; new installs get the same objects through
    this migration only — schema.sql is intentionally untouched by this
    workflow (scope: new files), so self-hosters who bootstrap via
    docker-entrypoint initdb must run `alembic upgrade head` once afterwards
    (or apply this file) to get the workspace tables.

    Deletion model: hard delete cascades asset_tags via FK; an asset that is
    still referenced (practice_records.analysis_ref or another asset's
    meta_json->>'parent_asset_id') must be soft-deleted by the API layer
    (deleted_at set), which is why deleted_at lives on workspace_assets.

ZH: 在既有 schema 之上新增三张工作区表 — workspace_assets(乐谱/录音/生成/
    分析/练习五类资产的统一持久化)、practice_records(结构化练习记录)、
    asset_tags(带外键级联的多对多标签)。全部语句幂等(CREATE ... IF NOT
    EXISTS), 可在任意已应用 0001/0002 的库上重复执行; 新装库仅通过本迁移
    获得这些对象 — 本工作流刻意不改 schema.sql(范围限定新文件), 因此通过
    docker-entrypoint initdb 引导的自托管环境需随后执行一次
    `alembic upgrade head`(或单独应用本文件)以获得工作区表。

    删除模型: 硬删经外键级联清掉 asset_tags; 仍被引用(练习记录
    analysis_ref 或其它资产 meta_json->>'parent_asset_id')的资产由 API 层
    软删(deleted_at 置位), 因此 deleted_at 建在 workspace_assets 上。

Column-name note / 列名说明: PostgreSQL 保留字 USER 不能作裸列名, 故
practice_records 的用户列命名为 user_key(语义即契约中的 user, API 层仍
暴露 "user" 字段)。
"""
from __future__ import annotations

revision = "0003_workspace_tables"
down_revision = "0002_lease_ownership"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from alembic import op  # type: ignore

    statements = [
        """
        CREATE TABLE IF NOT EXISTS workspace_assets (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            owner TEXT NOT NULL DEFAULT 'local',
            kind TEXT NOT NULL CHECK (kind IN ('score', 'recording', 'generation', 'analysis', 'practice')),
            title TEXT NOT NULL,
            meta_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            file_ref TEXT,
            -- 软删戳: 仍被引用的资产在此置位而非物理删除(删除保护)。
            -- Soft-delete stamp: referenced assets are marked, not removed.
            deleted_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        """,
        # 常用过滤轴: owner + kind + 时间倒序分页。
        # Common filter axes: owner + kind + time-descending pagination.
        """
        CREATE INDEX IF NOT EXISTS idx_workspace_assets_owner_kind
            ON workspace_assets (owner, kind, created_at DESC);
        """,
        # 存活资产(未软删)的偏重索引 — 列表页默认只看未删除资产。
        # Partial index over live (non-soft-deleted) assets — list views
        # exclude deleted rows by default.
        """
        CREATE INDEX IF NOT EXISTS idx_workspace_assets_live
            ON workspace_assets (owner, updated_at DESC)
            WHERE deleted_at IS NULL;
        """,
        """
        CREATE TABLE IF NOT EXISTS practice_records (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            -- user 是 PostgreSQL 保留字 → 列名 user_key(契约字段仍叫 user)。
            -- USER is a PG reserved word → column user_key (API field: user).
            user_key TEXT NOT NULL,
            session_meta JSONB NOT NULL DEFAULT '{}'::jsonb,
            analysis_ref TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_practice_records_user_time
            ON practice_records (user_key, created_at DESC);
        """,
        # 标签随资产硬删级联清理; 软删保留标签以便恢复。
        # Tags cascade on hard delete; soft-deleted assets keep theirs.
        """
        CREATE TABLE IF NOT EXISTS asset_tags (
            asset_id UUID NOT NULL REFERENCES workspace_assets(id) ON DELETE CASCADE,
            tag TEXT NOT NULL,
            PRIMARY KEY (asset_id, tag)
        );
        """,
        # 反向索引: 按标签搜资产(tag 搜索端点的主路径)。
        # Reverse index: find assets by tag (primary path of tag search).
        """
        CREATE INDEX IF NOT EXISTS idx_asset_tags_tag
            ON asset_tags (tag, asset_id);
        """,
    ]
    for sql in statements:
        op.execute(sql)


def downgrade() -> None:
    from alembic import op  # type: ignore

    # 本迁移只回滚自己创建的三张表(级联清掉依赖索引), 不触碰 0001/0002 对象。
    # This downgrade removes only the three tables created here (indexes go
    # with them via cascade); 0001/0002 objects are untouched.
    for table in ["asset_tags", "practice_records", "workspace_assets"]:
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE;")
