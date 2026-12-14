"""Persistent inference job queue with PostgreSQL FOR UPDATE SKIP LOCKED semantics.

EN: Provides lease-based claiming, worker heartbeats, bounded retries, dead-letter
handling, and an identical pure-Python in-memory implementation for local CPU / unit tests.
ZH: 基于 PostgreSQL FOR UPDATE SKIP LOCKED 的持久化推理任务队列（支持租约、心跳、重试与死信），
同时提供零依赖内存实现用于本地 CPU 模式和单元测试。
"""
from __future__ import annotations

import json
import os
import threading
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Optional


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class JobRecord:
    id: str
    job_type: str
    status: str = "queued"  # queued | running | succeeded | failed | cancelled | dead_letter
    priority: int = 100
    payload: dict[str, Any] = field(default_factory=dict)
    result: Optional[dict[str, Any]] = None
    error_message: Optional[str] = None
    worker_id: Optional[str] = None
    attempts: int = 0
    max_attempts: int = 3
    lease_expires_at: Optional[str] = None
    heartbeat_at: Optional[str] = None
    created_at: str = field(default_factory=lambda: _utc_now().isoformat())
    updated_at: str = field(default_factory=lambda: _utc_now().isoformat())

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class InMemoryJobQueue:
    """Thread-safe local fallback queue with full lease/heartbeat/retry semantics."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: dict[str, JobRecord] = {}
        self._idempotency: dict[str, str] = {}

    def enqueue(
        self,
        job_type: str,
        payload: dict[str, Any],
        *,
        priority: int = 100,
        max_attempts: int = 3,
        idempotency_key: Optional[str] = None,
    ) -> JobRecord:
        with self._lock:
            if idempotency_key and idempotency_key in self._idempotency:
                existing = self._jobs.get(self._idempotency[idempotency_key])
                if existing and existing.status not in ("cancelled", "failed", "dead_letter"):
                    return existing
            now = _utc_now().isoformat()
            job = JobRecord(
                id=str(uuid.uuid4()),
                job_type=job_type,
                status="queued",
                priority=priority,
                payload=dict(payload),
                max_attempts=max_attempts,
                created_at=now,
                updated_at=now,
            )
            self._jobs[job.id] = job
            if idempotency_key:
                self._idempotency[idempotency_key] = job.id
            return job

    def cancel(self, job_id: str) -> Optional[JobRecord]:
        now = _utc_now().isoformat()
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return None
            if job.status in ("queued", "running"):
                job.status = "cancelled"
                job.lease_expires_at = None
                job.updated_at = now
            return job

    def get(self, job_id: str) -> Optional[JobRecord]:
        with self._lock:
            return self._jobs.get(job_id)

    def list_jobs(self, limit: int = 50) -> list[JobRecord]:
        with self._lock:
            ordered = sorted(
                self._jobs.values(),
                key=lambda j: j.created_at,
                reverse=True,
            )
            return ordered[:limit]

    def claim_next(
        self,
        worker_id: str,
        *,
        job_types: Optional[list[str]] = None,
        lease_seconds: int = 120,
    ) -> Optional[JobRecord]:
        now = _utc_now()
        with self._lock:
            # Reclaim expired leases first
            for job in self._jobs.values():
                if job.status == "running" and job.lease_expires_at:
                    exp = datetime.fromisoformat(job.lease_expires_at)
                    if exp <= now:
                        if job.attempts >= job.max_attempts:
                            job.status = "dead_letter"
                            job.error_message = "Lease expired after max attempts."
                        else:
                            job.status = "queued"
                            job.worker_id = None
                            job.lease_expires_at = None
                        job.updated_at = now.isoformat()

            candidates = [
                j
                for j in self._jobs.values()
                if j.status == "queued"
                and (job_types is None or j.job_type in job_types)
            ]
            if not candidates:
                return None

            candidates.sort(key=lambda j: (j.priority, j.created_at))
            chosen = candidates[0]
            chosen.status = "running"
            chosen.worker_id = worker_id
            chosen.attempts += 1
            chosen.heartbeat_at = now.isoformat()
            chosen.lease_expires_at = (now + timedelta(seconds=lease_seconds)).isoformat()
            chosen.updated_at = now.isoformat()
            return chosen

    def heartbeat(self, job_id: str, worker_id: str, lease_seconds: int = 120) -> bool:
        now = _utc_now()
        with self._lock:
            job = self._jobs.get(job_id)
            if not job or job.status != "running" or job.worker_id != worker_id:
                return False
            job.heartbeat_at = now.isoformat()
            job.lease_expires_at = (now + timedelta(seconds=lease_seconds)).isoformat()
            job.updated_at = now.isoformat()
            return True

    def complete(self, job_id: str, result: dict[str, Any]) -> Optional[JobRecord]:
        now = _utc_now().isoformat()
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return None
            job.status = "succeeded"
            job.result = result
            job.error_message = None
            job.lease_expires_at = None
            job.updated_at = now
            return job

    def fail(self, job_id: str, error_message: str, *, retryable: bool = True) -> Optional[JobRecord]:
        now = _utc_now().isoformat()
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return None
            job.error_message = error_message
            if retryable and job.attempts < job.max_attempts:
                job.status = "queued"
                job.worker_id = None
                job.lease_expires_at = None
            else:
                job.status = "dead_letter" if retryable else "failed"
                job.lease_expires_at = None
            job.updated_at = now
            return job


class PostgresJobQueue:
    """PostgreSQL queue executing FOR UPDATE SKIP LOCKED via psycopg (v3) or psycopg2."""

    CLAIM_SQL = """
    WITH next_job AS (
        SELECT id
        FROM inference_jobs
        WHERE (status = 'queued' OR (status = 'running' AND lease_expires_at < NOW()))
          AND attempts < max_attempts
          AND (%s::text[] IS NULL OR job_type = ANY(%s::text[]))
        ORDER BY priority ASC, created_at ASC
        FOR UPDATE SKIP LOCKED
        LIMIT 1
    )
    UPDATE inference_jobs j
    SET status = 'running',
        worker_id = %s,
        attempts = j.attempts + 1,
        heartbeat_at = NOW(),
        lease_expires_at = NOW() + (%s || ' seconds')::interval,
        updated_at = NOW()
    FROM next_job
    WHERE j.id = next_job.id
    RETURNING j.id, j.job_type, j.status, j.priority, j.payload_json, j.result_json,
              j.error_message, j.worker_id, j.attempts, j.max_attempts,
              j.lease_expires_at, j.heartbeat_at, j.created_at, j.updated_at;
    """

    def __init__(self, dsn: str) -> None:
        self.dsn = dsn

    def _connect(self):
        try:
            import psycopg  # type: ignore

            return psycopg.connect(self.dsn)
        except ImportError:
            import psycopg2  # type: ignore

            return psycopg2.connect(self.dsn)

    def enqueue(
        self,
        job_type: str,
        payload: dict[str, Any],
        *,
        priority: int = 100,
        max_attempts: int = 3,
        idempotency_key: Optional[str] = None,
    ) -> JobRecord:
        job_id = str(uuid.uuid4())
        with self._connect() as conn:
            with conn.cursor() as cur:
                # 幂等去重: 同键存在未完结任务时直接返回既有任务(与内存实现和
                # API 契约 docs/API_CONTRACT.md §4 对齐), 不重复消耗 GPU。
                # Idempotency: return the existing non-terminal job for the same
                # key instead of enqueueing duplicate GPU work.
                if idempotency_key:
                    cur.execute(
                        """
                        SELECT id, job_type, status, priority, payload_json, result_json,
                              error_message, worker_id, attempts, max_attempts,
                              lease_expires_at, heartbeat_at, created_at, updated_at
                        FROM inference_jobs
                        WHERE idempotency_key = %s AND status IN ('queued', 'running')
                        ORDER BY created_at DESC
                        LIMIT 1
                        """,
                        (idempotency_key,),
                    )
                    row = cur.fetchone()
                    if row is not None:
                        conn.commit()
                        return self._row_to_record(row)
                cur.execute(
                    """
                    INSERT INTO inference_jobs (id, job_type, priority, payload_json, max_attempts, idempotency_key)
                    VALUES (%s, %s, %s, %s::jsonb, %s, %s)
                    RETURNING id, job_type, status, priority, payload_json, result_json,
                              error_message, worker_id, attempts, max_attempts,
                              lease_expires_at, heartbeat_at, created_at, updated_at
                    """,
                    (job_id, job_type, priority, json.dumps(payload), max_attempts, idempotency_key),
                )
                row = cur.fetchone()
            conn.commit()
        return self._row_to_record(row)

    def get(self, job_id: str) -> Optional[JobRecord]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, job_type, status, priority, payload_json, result_json,
                           error_message, worker_id, attempts, max_attempts,
                           lease_expires_at, heartbeat_at, created_at, updated_at
                    FROM inference_jobs WHERE id = %s
                    """,
                    (job_id,),
                )
                row = cur.fetchone()
        return self._row_to_record(row) if row else None

    def claim_next(
        self,
        worker_id: str,
        *,
        job_types: Optional[list[str]] = None,
        lease_seconds: int = 120,
    ) -> Optional[JobRecord]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    self.CLAIM_SQL,
                    (job_types, job_types, worker_id, str(lease_seconds)),
                )
                row = cur.fetchone()
            conn.commit()
        return self._row_to_record(row) if row else None

    # 补齐与 InMemoryJobQueue 及 API 契约对齐的其余生命周期方法:
    # 心跳续租 / 完成 / 失败重试→死信 / 取消。
    # Fill the remaining lifecycle methods to match InMemoryJobQueue semantics
    # and the API contract (heartbeat, complete, fail->retry/dead_letter, cancel).

    _RETURNING_COLS = (
        "id, job_type, status, priority, payload_json, result_json, "
        "error_message, worker_id, attempts, max_attempts, "
        "lease_expires_at, heartbeat_at, created_at, updated_at"
    )

    def heartbeat(self, job_id: str, worker_id: str, lease_seconds: int = 120) -> bool:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE inference_jobs
                    SET heartbeat_at = NOW(),
                        lease_expires_at = NOW() + (%s || ' seconds')::interval,
                        updated_at = NOW()
                    WHERE id = %s AND worker_id = %s AND status = 'running'
                    """,
                    (str(int(lease_seconds)), uuid.UUID(job_id), worker_id),
                )
                updated = cur.rowcount > 0
            conn.commit()
        return updated

    def list_jobs(self, limit: int = 50) -> list[JobRecord]:
        # 与内存实现语义一致: 按 created_at 倒序分页列出(GET /api/v1/jobs 依赖)。
        # Mirrors the in-memory ordering; GET /api/v1/jobs depends on this.
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT {self._RETURNING_COLS}
                    FROM inference_jobs
                    ORDER BY created_at DESC
                    LIMIT %s
                    """,
                    (int(limit),),
                )
                rows = cur.fetchall()
            conn.commit()
        return [self._row_to_record(row) for row in rows]

    def complete(self, job_id: str, result: dict[str, Any]) -> Optional[JobRecord]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    UPDATE inference_jobs
                    SET status = 'succeeded', result_json = %s::jsonb,
                        error_message = NULL, lease_expires_at = NULL, updated_at = NOW()
                    WHERE id = %s AND status IN ('queued', 'running')
                    RETURNING {self._RETURNING_COLS}
                    """,
                    (json.dumps(result), uuid.UUID(job_id)),
                )
                row = cur.fetchone()
            conn.commit()
        return self._row_to_record(row) if row else None

    def fail(self, job_id: str, error_message: str, *, retryable: bool = True) -> Optional[JobRecord]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                # 与内存实现一致: 可重试且未达上限 → 重新排队; 否则进入死信/失败。
                # Mirror the in-memory policy: requeue while retryable attempts
                # remain, otherwise dead-letter (retryable) or failed.
                cur.execute(
                    f"""
                    UPDATE inference_jobs
                    SET status = CASE
                            WHEN %s AND attempts < max_attempts THEN 'queued'
                            WHEN %s THEN 'dead_letter'
                            ELSE 'failed'
                        END,
                        error_message = %s,
                        worker_id = NULL,
                        lease_expires_at = NULL,
                        updated_at = NOW()
                    WHERE id = %s AND status IN ('queued', 'running')
                    RETURNING {self._RETURNING_COLS}
                    """,
                    (retryable, retryable, error_message, uuid.UUID(job_id)),
                )
                row = cur.fetchone()
            conn.commit()
        return self._row_to_record(row) if row else None

    def cancel(self, job_id: str) -> Optional[JobRecord]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    UPDATE inference_jobs
                    SET status = 'cancelled', lease_expires_at = NULL, updated_at = NOW()
                    WHERE id = %s AND status IN ('queued', 'running')
                    RETURNING {self._RETURNING_COLS}
                    """,
                    (uuid.UUID(job_id),),
                )
                row = cur.fetchone()
            conn.commit()
        return self._row_to_record(row) if row else None

    @staticmethod
    def _row_to_record(row: Any) -> JobRecord:
        def _iso(v: Any) -> Optional[str]:
            return v.isoformat() if hasattr(v, "isoformat") else (str(v) if v else None)

        return JobRecord(
            id=str(row[0]),
            job_type=row[1],
            status=row[2],
            priority=row[3],
            payload=row[4] if isinstance(row[4], dict) else json.loads(row[4] or "{}"),
            result=row[5] if isinstance(row[5], (dict, type(None))) else json.loads(row[5]),
            error_message=row[6],
            worker_id=row[7],
            attempts=row[8],
            max_attempts=row[9],
            lease_expires_at=_iso(row[10]),
            heartbeat_at=_iso(row[11]),
            created_at=_iso(row[12]) or _utc_now().isoformat(),
            updated_at=_iso(row[13]) or _utc_now().isoformat(),
        )


_GLOBAL_MEMORY_QUEUE = InMemoryJobQueue()


def get_job_queue() -> InMemoryJobQueue | PostgresJobQueue:
    """Return PostgreSQL queue when DATABASE_URL is configured and driver is installed,
    otherwise return the thread-safe in-memory queue."""
    dsn = os.environ.get("DATABASE_URL", "").strip()
    if dsn.startswith("postgres"):
        try:
            import psycopg  # noqa: F401
            return PostgresJobQueue(dsn)
        except ImportError:
            try:
                import psycopg2  # noqa: F401
                return PostgresJobQueue(dsn)
            except ImportError:
                pass
    return _GLOBAL_MEMORY_QUEUE
