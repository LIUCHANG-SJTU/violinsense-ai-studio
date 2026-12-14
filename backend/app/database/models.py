"""SQLAlchemy 2.0 ORM definitions matching backend/app/database/schema.sql.

EN: Imports SQLAlchemy lazily or gracefully so pure-Python test environments
without SQLAlchemy installed can still inspect schema metadata safely.
ZH: 与 schema.sql 对齐的 SQLAlchemy 2.0 ORM 定义，支持无数据库依赖的轻量测试环境。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

try:
    from sqlalchemy import (
        BigInteger,
        Boolean,
        DateTime,
        Float,
        ForeignKey,
        Integer,
        String,
        Text,
        func,
    )
    from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
    from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

    SQLALCHEMY_AVAILABLE = True
except ImportError:  # pragma: no cover - container without SQLAlchemy
    SQLALCHEMY_AVAILABLE = False


if SQLALCHEMY_AVAILABLE:

    class Base(DeclarativeBase):
        pass

    class ScoreORM(Base):
        __tablename__ = "scores"

        id: Mapped[str] = mapped_column(PG_UUID(as_uuid=False), primary_key=True)
        slug: Mapped[Optional[str]] = mapped_column(String(128), unique=True, nullable=True)
        title: Mapped[str] = mapped_column(Text, nullable=False)
        composer: Mapped[str] = mapped_column(Text, default="Unknown")
        primary_instrument: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
        license: Mapped[str] = mapped_column(String(64), default="CC-BY-4.0")
        is_public: Mapped[bool] = mapped_column(Boolean, default=False)
        created_at: Mapped[datetime] = mapped_column(
            DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
        )

    class ScoreVersionORM(Base):
        __tablename__ = "score_versions"

        id: Mapped[str] = mapped_column(PG_UUID(as_uuid=False), primary_key=True)
        score_id: Mapped[str] = mapped_column(
            PG_UUID(as_uuid=False), ForeignKey("scores.id", ondelete="CASCADE")
        )
        version_number: Mapped[int] = mapped_column(Integer, nullable=False)
        change_summary: Mapped[str] = mapped_column(Text, default="")
        musicir_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
        created_at: Mapped[datetime] = mapped_column(
            DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
        )

    class PracticeSessionORM(Base):
        __tablename__ = "practice_sessions"

        id: Mapped[str] = mapped_column(PG_UUID(as_uuid=False), primary_key=True)
        instrument_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
        recording_type: Mapped[str] = mapped_column(String(32), default="phrase")
        target_note: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
        target_a4_hz: Mapped[float] = mapped_column(Float, default=440.0)
        summary_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
        feedback_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
        created_at: Mapped[datetime] = mapped_column(
            DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
        )

    class InferenceJobORM(Base):
        __tablename__ = "inference_jobs"

        id: Mapped[str] = mapped_column(PG_UUID(as_uuid=False), primary_key=True)
        job_type: Mapped[str] = mapped_column(String(32), nullable=False)
        status: Mapped[str] = mapped_column(String(32), default="queued")
        priority: Mapped[int] = mapped_column(Integer, default=100)
        payload_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
        result_json: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB, nullable=True)
        error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
        worker_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
        attempts: Mapped[int] = mapped_column(Integer, default=0)
        max_attempts: Mapped[int] = mapped_column(Integer, default=3)
        lease_expires_at: Mapped[Optional[datetime]] = mapped_column(
            DateTime(timezone=True), nullable=True
        )
        heartbeat_at: Mapped[Optional[datetime]] = mapped_column(
            DateTime(timezone=True), nullable=True
        )
        created_at: Mapped[datetime] = mapped_column(
            DateTime(timezone=True), server_default=func.now()
        )
        updated_at: Mapped[datetime] = mapped_column(
            DateTime(timezone=True), server_default=func.now()
        )

    class AssetProvenanceORM(Base):
        __tablename__ = "asset_provenance"

        id: Mapped[str] = mapped_column(PG_UUID(as_uuid=False), primary_key=True)
        asset_name: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
        source_url: Mapped[str] = mapped_column(Text, nullable=False)
        pinned_version: Mapped[str] = mapped_column(String(128), nullable=False)
        spdx_license: Mapped[str] = mapped_column(String(128), nullable=False)
        redistribution_tier: Mapped[str] = mapped_column(String(32), nullable=False)
        sha256: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
        size_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
