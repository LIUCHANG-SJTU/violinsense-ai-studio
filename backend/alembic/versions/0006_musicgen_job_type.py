"""0006: inference_jobs.job_type 扩充 musicgen。

R6.4 P0(415ce40)把 ACE-Step 真实推理接进 musicgen worker 与
POST /api/v1/musicgen/generate, 但迁移链与 schema.sql 的 job_type CHECK
没有跟上 — 验收作业 51541858 实证: 提交生成任务必触发
psycopg.errors.CheckViolation(inference_jobs_job_type_check), 整条
"浏览器 → 队列 → worker" 链路在入队即 500, 页面永远到不了诚实排队态。
本迁移与 0004 同型: 只扩约束值域, 不动任何 API 语义。
EN: extend inference_jobs.job_type check with 'musicgen'. The R6.4 P0
wiring (415ce40) enqueues job_type='musicgen' but the check constraint
(latest 0004) does not include it — acceptance job 51541858 proved every
submit fails with CheckViolation before any honest queue state can render.
Same shape as 0004: widen the constraint only; no API semantics touched.

Revision ID: 0006_musicgen_job_type
Revises: 0005_workspace_asset_interop
Create Date: 2026-12-18
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0006_musicgen_job_type"
down_revision = "0005_workspace_asset_interop"
branch_labels = None
depends_on = None

OLD_TYPES = ("analysis", "transcription", "generation", "arrangement",
             "alignment", "maestro", "benchmark", "omr", "piano_transcription")
NEW_TYPES = OLD_TYPES + ("musicgen",)


def _constraint_sql(types: tuple[str, ...]) -> str:
    joined = ", ".join(f"'{t}'" for t in types)
    return f"CHECK (job_type IN ({joined}))"


def upgrade() -> None:
    # 找到实际约束名(默认命名约定 inference_jobs_job_type_check), 幂等替换。
    # Find the actual constraint name and replace it idempotently.
    conn = op.get_bind()
    row = conn.execute(sa.text(
        "SELECT conname FROM pg_constraint WHERE conrelid = 'inference_jobs'::regclass "
        "AND contype = 'c' AND pg_get_constraintdef(oid) LIKE '%job_type%'")).fetchone()
    if row is None:
        return
    name = row[0]
    conn.execute(sa.text(
        f"ALTER TABLE inference_jobs DROP CONSTRAINT IF EXISTS {name}"))
    conn.execute(sa.text(
        f"ALTER TABLE inference_jobs ADD CONSTRAINT {name} "
        f"{_constraint_sql(NEW_TYPES)}"))


def downgrade() -> None:
    conn = op.get_bind()
    row = conn.execute(sa.text(
        "SELECT conname FROM pg_constraint WHERE conrelid = 'inference_jobs'::regclass "
        "AND contype = 'c' AND pg_get_constraintdef(oid) LIKE '%job_type%'")).fetchone()
    if row is None:
        return
    name = row[0]
    conn.execute(sa.text(
        f"ALTER TABLE inference_jobs DROP CONSTRAINT IF EXISTS {name}"))
    conn.execute(sa.text(
        f"ALTER TABLE inference_jobs ADD CONSTRAINT {name} "
        f"{_constraint_sql(OLD_TYPES)}"))
