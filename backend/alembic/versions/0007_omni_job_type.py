"""0007: inference_jobs.job_type 扩充 omni。

R6.6 P0 把 Qwen2.5-Omni Thinker 音频理解接进 AI Maestro 前端:
POST /api/v1/omni/analyze 以 job_type="omni" 入队, 由常驻 CPU worker
(backend/workers/omni_worker.py)消费。与 0004/0006 同型: 只扩约束值域,
不动任何 API 语义。不加本值域则入队即触发 CheckViolation — 与
0006 记录的 51541858 同一失败模式, 预先阻断。
EN: extend inference_jobs.job_type check with 'omni'. Same shape as
0004/0006: widen the constraint only; without it the first enqueue dies
with CheckViolation before any honest queue state can render.

Revision ID: 0007_omni_job_type
Revises: 0006_musicgen_job_type
Create Date: 2026-12-18
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0007_omni_job_type"
down_revision = "0006_musicgen_job_type"
branch_labels = None
depends_on = None

# 0006 之后的完整值域 + 本轮新增 'omni'。
OLD_TYPES = ("analysis", "transcription", "generation", "arrangement",
             "alignment", "maestro", "benchmark", "omr", "piano_transcription",
             "musicgen")
NEW_TYPES = OLD_TYPES + ("omni",)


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
