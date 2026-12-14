"""Initial ViolinSense V0.4 PostgreSQL + pgvector migration.

Revision ID: 0001_initial_v04
Revises: None
Create Date: 2026-12-14
"""
from __future__ import annotations

from pathlib import Path

revision = "0001_initial_v04"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    from alembic import op  # type: ignore

    schema_sql = (Path(__file__).resolve().parents[2] / "app" / "database" / "schema.sql").read_text(
        encoding="utf-8"
    )
    op.execute(schema_sql)


def downgrade() -> None:
    from alembic import op  # type: ignore

    for table in [
        "asset_provenance",
        "evaluation_runs",
        "training_runs",
        "inference_jobs",
        "model_registry",
        "music_embeddings",
        "exam_attempts",
        "exam_syllabuses",
        "motion_features",
        "acoustic_features",
        "performance_events",
        "practice_sessions",
        "audio_assets",
        "score_events",
        "score_versions",
        "scores",
        "instruments",
        "users",
    ]:
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE;")
