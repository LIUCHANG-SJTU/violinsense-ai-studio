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
from contextlib import contextmanager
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
    lease_token: Optional[str] = None  # 任务所有权凭证 — ownership token minted at claim time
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
        # 幂等冲突策略(P0-1.4): 同键不同 payload 视为调用方错误, 显式拒绝而非
        # 静默返回不匹配的任务 — 否则 A 请求会拿到 B 的任务。
        # Idempotency conflict policy (P0-1.4): same key + different payload is a
        # caller bug — reject explicitly instead of silently returning a mismatch.
        incoming_canonical = json.dumps(payload, sort_keys=True)
        with self._lock:
            if idempotency_key and idempotency_key in self._idempotency:
                existing = self._jobs.get(self._idempotency[idempotency_key])
                if existing and existing.status not in ("cancelled", "failed", "dead_letter"):
                    existing_canonical = json.dumps(existing.payload, sort_keys=True)
                    if existing_canonical != incoming_canonical:
                        raise ValueError(
                            f"idempotency_key conflict: key {idempotency_key!r} is bound to a "
                            "different active payload"
                        )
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
            chosen.lease_token = uuid.uuid4().hex  # 领取时铸造所有权凭证 / minted at claim
            chosen.heartbeat_at = now.isoformat()
            chosen.lease_expires_at = (now + timedelta(seconds=lease_seconds)).isoformat()
            chosen.updated_at = now.isoformat()
            return chosen

    def _owned(self, job: JobRecord, lease_token: Optional[str]) -> bool:
        """所有权校验(严格): 出示的凭证必须与当前租约完全一致。
        Strict ownership check: the presented token must match the current
        lease exactly — absent/mismatched tokens are rejected."""
        return job.lease_token is not None and lease_token == job.lease_token

    def heartbeat(
        self, job_id: str, worker_id: str, lease_seconds: int = 120,
        *, lease_token: Optional[str] = None,
    ) -> bool:
        now = _utc_now()
        with self._lock:
            job = self._jobs.get(job_id)
            if (
                not job
                or job.status != "running"
                or job.worker_id != worker_id
                or not self._owned(job, lease_token)
            ):
                return False
            job.heartbeat_at = now.isoformat()
            job.lease_expires_at = (now + timedelta(seconds=lease_seconds)).isoformat()
            job.updated_at = now.isoformat()
            return True

    def complete(
        self, job_id: str, result: dict[str, Any], *, lease_token: Optional[str] = None,
    ) -> Optional[JobRecord]:
        now = _utc_now().isoformat()
        with self._lock:
            job = self._jobs.get(job_id)
            # 状态守卫 + 所有权守卫: 只有 queued/running 且凭证匹配才能提交结果;
            # 已取消/已成功的任务不可被覆盖 — stale worker 的旧结果在这里被拒绝。
            # Status + ownership guards: only queued/running with a valid token may
            # commit; cancelled/succeeded jobs can never be overwritten by a stale
            # worker's late result.
            if (
                not job
                or job.status not in ("queued", "running")
                or not self._owned(job, lease_token)
            ):
                return None
            job.status = "succeeded"
            job.result = result
            job.error_message = None
            job.lease_expires_at = None
            job.lease_token = None
            job.updated_at = now
            return job

    def fail(
        self, job_id: str, error_message: str, *, retryable: bool = True,
        lease_token: Optional[str] = None,
    ) -> Optional[JobRecord]:
        now = _utc_now().isoformat()
        with self._lock:
            job = self._jobs.get(job_id)
            if (
                not job
                or job.status not in ("queued", "running")
                or not self._owned(job, lease_token)
            ):
                return None
            job.error_message = error_message
            job.lease_token = None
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
        lease_token = %s::uuid,
        heartbeat_at = NOW(),
        lease_expires_at = NOW() + (%s || ' seconds')::interval,
        updated_at = NOW()
    FROM next_job
    WHERE j.id = next_job.id
    RETURNING j.id, j.job_type, j.status, j.priority, j.payload_json, j.result_json,
              j.error_message, j.worker_id, j.attempts, j.max_attempts, j.lease_token,
              j.lease_expires_at, j.heartbeat_at, j.created_at, j.updated_at;
    """

    def __init__(self, dsn: str) -> None:
        self.dsn = dsn

    @contextmanager
    def _connect(self):
        """R6.5 根因修复: psycopg3 的 `with conn` 只提交不关闭 — 每次 DB
        操作泄漏一条连接(E2E 51550180 实证: 浏览器 2s 轮询 + worker 10s
        轮询 → 数分钟耗尽 max_connections → 后续 connect 挂死)。改为
        contextmanager: 提交/回滚 + 确定性关闭。statement_timeout 保留
        (挂死语句 30s 转异常)。
        EN: psycopg3 `with conn` commits but does NOT close — every DB op
        leaked a connection until max_connections froze new connects.
        Now a contextmanager: commit + deterministic close."""
        try:
            import psycopg  # type: ignore

            # connect_timeout=10: libpq 默认无限等待 — 连接层挂死时
            # statement_timeout 永不触发(R6.6 诊断: worker poll#2 阻塞
            # 而 60s 栈转储未及触发)。10s 转异常, 语义与 statement_timeout 对齐。
            conn = psycopg.connect(
                self.dsn, connect_timeout=10,
                options="-c statement_timeout=30000")
        except ImportError:
            import psycopg2  # type: ignore

            conn = psycopg2.connect(self.dsn, connect_timeout=10)
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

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
        incoming_canonical = json.dumps(payload, sort_keys=True)
        with self._connect() as conn:
            with conn.cursor() as cur:
                # 幂等去重 + 冲突拒绝: 同键未完结任务直接返回(契约 §4);
                # 同键不同 payload 是调用方错误 → ValueError(路由层转 409)。
                # Idempotent dedup + conflict rejection: return the existing active
                # job for the same key; a different payload under the same key is a
                # caller bug → ValueError (mapped to 409 by the router).
                if idempotency_key:
                    cur.execute(
                        f"""
                        SELECT {self._RETURNING_COLS}
                        FROM inference_jobs
                        WHERE idempotency_key = %s AND status IN ('queued', 'running')
                        ORDER BY created_at DESC
                        LIMIT 1
                        """,
                        (idempotency_key,),
                    )
                    row = cur.fetchone()
                    if row is not None:
                        existing = self._row_to_record(row)
                        existing_canonical = json.dumps(existing.payload, sort_keys=True)
                        if existing_canonical != incoming_canonical:
                            raise ValueError(
                                f"idempotency_key conflict: key {idempotency_key!r} is "
                                "bound to a different active payload"
                            )
                        conn.commit()
                        return existing
                cur.execute(
                    f"""
                    INSERT INTO inference_jobs (id, job_type, priority, payload_json, max_attempts, idempotency_key)
                    VALUES (%s, %s, %s, %s::jsonb, %s, %s)
                    RETURNING {self._RETURNING_COLS}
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
                    f"""
                    SELECT {self._RETURNING_COLS}
                    FROM inference_jobs WHERE id = %s
                    """,
                    (uuid.UUID(job_id),),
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
                # 每次领取铸造新的 lease_token — 旧 Worker 手中的过期凭证随之失效。
                # A fresh lease_token is minted per claim — invalidating any token
                # held by a stale worker whose lease has expired.
                mint = uuid.uuid4()
                cur.execute(
                    self.CLAIM_SQL,
                    (job_types, job_types, worker_id, mint, str(lease_seconds)),
                )
                row = cur.fetchone()
            conn.commit()
        return self._row_to_record(row) if row else None

    # 补齐与 InMemoryJobQueue 及 API 契约对齐的其余生命周期方法:
    # 心跳续租 / 完成 / 失败重试→死信 / 取消 — 全部带 lease_token 所有权校验。
    # Fill the remaining lifecycle methods to match InMemoryJobQueue semantics
    # and the API contract — all guarded by lease_token ownership checks so a
    # stale worker can never mutate state now owned by another worker.

    _RETURNING_COLS = (
        "id, job_type, status, priority, payload_json, result_json, "
        "error_message, worker_id, attempts, max_attempts, lease_token, "
        "lease_expires_at, heartbeat_at, created_at, updated_at"
    )

    def heartbeat(
        self, job_id: str, worker_id: str, lease_seconds: int = 120,
        *, lease_token: str,
    ) -> bool:
        # 严格校验: 出示的 lease_token 必须与当前租约一致 — 严格校验:
        # the presented token must match the current lease exactly.
        if not lease_token:
            return False
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE inference_jobs
                    SET heartbeat_at = NOW(),
                        lease_expires_at = NOW() + (%s || ' seconds')::interval,
                        updated_at = NOW()
                    WHERE id = %s AND worker_id = %s AND status = 'running'
                      AND lease_token = %s::uuid
                    """,
                    (str(int(lease_seconds)), uuid.UUID(job_id), worker_id, lease_token),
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

    def complete(
        self, job_id: str, result: dict[str, Any], *, lease_token: str,
    ) -> Optional[JobRecord]:
        # 状态 + 所有权双守卫: 取消/已成功的任务不可被覆盖为 succeeded,
        # 租约过期且已被他人接管后, 旧 Worker 的过期凭证不匹配 → 提交被拒绝。
        # Status + ownership guards: cancelled/succeeded jobs can never be
        # overwritten, and after a takeover the stale worker's old token no
        # longer matches the lease minted for the new owner — late submits are
        # rejected here.
        if not lease_token:
            return None
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    UPDATE inference_jobs
                    SET status = 'succeeded', result_json = %s::jsonb,
                        error_message = NULL, lease_expires_at = NULL,
                        lease_token = NULL, updated_at = NOW()
                    WHERE id = %s AND status IN ('queued', 'running')
                      AND lease_token = %s::uuid
                    RETURNING {self._RETURNING_COLS}
                    """,
                    (json.dumps(result), uuid.UUID(job_id), lease_token),
                )
                row = cur.fetchone()
            conn.commit()
        return self._row_to_record(row) if row else None

    def fail(
        self, job_id: str, error_message: str, *, retryable: bool = True,
        lease_token: str,
    ) -> Optional[JobRecord]:
        # 与内存实现一致: 可重试且未达上限 → 重新排队; 否则进入死信/失败。
        # Mirror the in-memory policy: requeue while retryable attempts remain,
        # otherwise dead-letter (retryable) or failed. Token must match current
        # lease; stale workers cannot fail jobs they no longer own.
        if not lease_token:
            return None
        with self._connect() as conn:
            with conn.cursor() as cur:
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
                        lease_token = NULL,
                        updated_at = NOW()
                    WHERE id = %s AND status IN ('queued', 'running')
                      AND lease_token = %s::uuid
                    RETURNING {self._RETURNING_COLS}
                    """,
                    (retryable, retryable, error_message, uuid.UUID(job_id), lease_token),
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
            lease_token=_iso(row[10]),
            lease_expires_at=_iso(row[11]),
            heartbeat_at=_iso(row[12]),
            created_at=_iso(row[13]) or _utc_now().isoformat(),
            updated_at=_iso(row[14]) or _utc_now().isoformat(),
        )


_GLOBAL_MEMORY_QUEUE = InMemoryJobQueue()


def get_job_queue() -> InMemoryJobQueue | PostgresJobQueue:
    """Return PostgreSQL queue when DATABASE_URL is configured and driver is installed,
    otherwise return the thread-safe in-memory queue.

    禁止静默降级(P0-1.4): DATABASE_URL 指向 postgres 但驱动缺失时必须抛错,
    而不是悄悄切换到内存队列 — 那会把"持久化"变成"重启即失"而不被察觉。
    No silent downgrade (P0-1.4): a configured postgres DSN with a missing
    driver must fail loudly — silently falling back to the in-memory queue
    would turn persistence into volatile storage without anyone noticing.
    """
    dsn = os.environ.get("DATABASE_URL", "").strip()
    if dsn.startswith("postgres"):
        try:
            import psycopg  # noqa: F401
            return PostgresJobQueue(dsn)
        except ImportError:
            try:
                import psycopg2  # noqa: F401
                return PostgresJobQueue(dsn)
            except ImportError as exc:
                raise RuntimeError(
                    "DATABASE_URL is a postgres DSN but neither psycopg nor "
                    "psycopg2 is installed; refusing to silently degrade to the "
                    "in-memory queue. Install psycopg[binary] to proceed."
                ) from exc
    return _GLOBAL_MEMORY_QUEUE
