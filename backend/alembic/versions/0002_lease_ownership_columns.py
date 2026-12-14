"""0002: add idempotency_key + lease_token to existing inference_jobs.

增量迁移(P0-1.4): 已有部署的库是用旧 schema.sql 建的, 缺两列与唯一索引。
全部语句幂等(IF NOT EXISTS / IF NOT NULL 检查), 可在任意旧版本库上重复执行。
NOT NULL 不强加(旧行允许 NULL), 新行由应用层写入。

Incremental migration for databases created from an older schema snapshot:
adds the idempotency column, the lease ownership token and the partial
unique index. Every statement is idempotent so it can run repeatedly on any
pre-V0.5 database; existing rows keep NULL (app layer fills new rows).
"""
from __future__ import annotations

from pathlib import Path

revision = "0002_lease_ownership"
down_revision = "0001_initial_v04"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from alembic import op  # type: ignore

    statements = [
        # 列存在性用 DO 块守卫 — ALTER TABLE ADD COLUMN IF NOT EXISTS 是 PG9.6+ 语法,
        # 用 DO 块保证在所有受支持版本上幂等。/ DO-block guards keep this idempotent.
        """
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                           WHERE table_name = 'inference_jobs'
                             AND column_name = 'idempotency_key') THEN
                ALTER TABLE inference_jobs ADD COLUMN idempotency_key TEXT;
            END IF;
            IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                           WHERE table_name = 'inference_jobs'
                             AND column_name = 'lease_token') THEN
                ALTER TABLE inference_jobs ADD COLUMN lease_token UUID;
            END IF;
        END
        $$;
        """,
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_inference_jobs_idempotency_active
            ON inference_jobs (idempotency_key)
            WHERE idempotency_key IS NOT NULL AND status IN ('queued', 'running');
        """,
    ]
    for sql in statements:
        op.execute(sql)


def downgrade() -> None:
    from alembic import op  # type: ignore

    op.execute("DROP INDEX IF EXISTS uq_inference_jobs_idempotency_active;")
    # 保守降级: 保留列数据, 仅删除索引 — 不做破坏性 DROP COLUMN。
    # Conservative downgrade: keep columns, drop only the index.
