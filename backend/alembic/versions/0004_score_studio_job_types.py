"""0004: inference_jobs.job_type 扩充 omr + piano_transcription。

R5 Agent X 的 score-studio-ext(OMR 识别 / Transkun 钢琴转录)引入两个新
任务类型; schema.sql 的 CHECK 约束与既有库都要跟上 — E2E 作业 51478382
实证: 约束缺类型时入队 CheckViolation, A/B/C 三段全败。
EN: extend inference_jobs.job_type check with the two score-studio job
types; the E2E job 51478382 proved the missing types break enqueueing.

Revision ID: 0004_score_studio_job_types
Revises: 0003_workspace_tables
Create Date: 2026-12-16
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004_score_studio_job_types"
down_revision = "0003_workspace_tables"
branch_labels = None
depends_on = None

OLD_TYPES = ("analysis", "transcription", "generation", "arrangement",
             "alignment", "maestro", "benchmark")
NEW_TYPES = OLD_TYPES + ("omr", "piano_transcription")


def _constraint_sql(types: tuple[str, ...]) -> str:
    joined = ", ".join(f"'{t}'" for t in types)
    return f"CHECK (job_type IN ({joined}))"


def upgrade() -> None:
    # 找到实际约束名(默认命名约定 inference_jobs_job_type_check), 幂等替换。
    # Find the actual constraint name (default: inference_jobs_job_type_check)
    # and replace it idempotently.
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
