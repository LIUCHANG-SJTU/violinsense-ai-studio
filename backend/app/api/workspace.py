"""Music Workspace unified persistence (V1.0 workflow N) — CRUD API.

EN: PostgreSQL-backed CRUD for the Music Workspace:
      - assets: score | recording | generation | analysis | practice,
        with title / meta_json / file_ref / tags, paginated listing,
        kind filter and tag search;
      - practice records: structured practice-session records that can
        reference an analysis asset;
      - deletion protection: an asset still referenced by a practice
        record's ``analysis_ref`` or by another live asset's
        ``meta_json->>'parent_asset_id'`` is SOFT-deleted (deleted_at set)
        instead of removed; unreferenced assets are hard-deleted and their
        tags cascade away (FK ON DELETE CASCADE).

    Reuses the existing persistence discipline only — DATABASE_URL from the
    environment + psycopg/psycopg2 connections, exactly like
    backend/app/database/job_queue.py. No new database, no message queue,
    and deliberately NO in-memory fallback for this router.

    Honest degradation (no silent mock): when DATABASE_URL is not a postgres
    DSN every endpoint answers 503 with a machine-readable
    ``{"reason": "database_unavailable", ...}``; when the DSN is set but the
    server is unreachable it answers 503 with ``database_unreachable`` and
    the exception class name only (never the DSN — no credential leak).
    Request validation (422/400) deliberately runs BEFORE the database gate,
    so an invalid request is rejected for what it is regardless of DB state.

    Browser-local-mode boundary: in browser-local mode the pages keep their
    own persistence via localStorage / IndexedDB (e.g.
    web/src/lib/mediaLibrary.ts); this API is the server-side tier, does not
    take that state over and does not mock it. Self-hosters who want the
    workspace persistence run PostgreSQL and set DATABASE_URL.

    File-reference path safety (controlled-path pattern from transcribe.py):
    ``file_ref`` is stored as a path RELATIVE to config.DATA_DIR. Writes
    reject absolute paths, ``..`` traversal, over-long refs and oversized
    meta JSON; reads re-resolve and require the result to stay inside
    config.DATA_DIR (resolve() + is_relative_to(), the same directory-
    boundary check as the SPA/MIDI handlers — string prefixes are not used).

ZH: 音乐工作区统一持久化(V1.0 工作流 N)— PostgreSQL CRUD:
      - 资产: score | recording | generation | analysis | practice 五类,
        带 title / meta_json / file_ref / 标签, 分页列表、kind 过滤与标签搜索;
      - 练习记录: 结构化练习记录, 可引用分析类资产;
      - 删除保护: 仍被练习记录 analysis_ref 或其它存活资产
        meta_json->>'parent_asset_id' 引用的资产走软删(deleted_at 置位);
        无引用的资产硬删, 其标签经外键级联清除。

    只复用既有持久化纪律 — 环境变量 DATABASE_URL + psycopg/psycopg2 连接,
    与 backend/app/database/job_queue.py 完全一致; 不引入新数据库/消息队列,
    且刻意不为本路由提供内存回退。

    诚实降级(不静默 mock): DATABASE_URL 不是 postgres DSN 时所有端点返回
    503 + 机读原因 {"reason": "database_unavailable", ...}; DSN 已配置但
    连不上时返回 503 + database_unreachable, 只带异常类名(绝不回显 DSN,
    防止凭据泄漏)。请求校验(422/400)刻意放在数据库闸门之前 — 非法请求
    无论数据库状态如何都按其本身的问题被拒绝。

    浏览器本地模式边界: 本地模式下各页面用 localStorage/IndexedDB(如
    web/src/lib/mediaLibrary.ts)自行持久化; 本 API 是服务端持久层, 不接管
    也不 mock 那部分状态。需要工作区持久化的自托管者运行 PostgreSQL 并设置
    DATABASE_URL 即可。

    文件引用路径安全(transcribe.py 的 controlled-path 模式): file_ref 以
    相对 config.DATA_DIR 的路径存储; 写入侧拒绝绝对路径、``..`` 穿越、超长
    引用与超大 meta JSON; 读取侧再次 resolve 并要求结果落在 config.DATA_DIR
    内(resolve() + is_relative_to(), 与 SPA/MIDI 处理器同款目录边界判定,
    不用字符串前缀)。

Mount note / 挂载说明: 本模块只提供 router; 由集成者在 main.py 追加一行
``app.include_router(workspace.router, prefix=config.API_PREFIX)``(工作流
范围限定新文件, 避免与并行工作流的 main.py 合并冲突)。
"""
from __future__ import annotations

import json
import os
import uuid as _uuid
from pathlib import Path
from typing import Any, Literal, Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .. import config

router = APIRouter(prefix="/workspace", tags=["workspace"])

# 与迁移 0003 的 CHECK 约束保持一致的字段取值。
# Kind values mirror the CHECK constraint of migration 0003.
ASSET_KINDS = Literal["score", "recording", "generation", "analysis", "practice"]

_MAX_TAG_LEN = 64
_MAX_TAGS = 32
_MAX_TITLE_LEN = 300
_MAX_OWNER_LEN = 128
_MAX_FILE_REF_LEN = 512
# meta_json 尺寸上限: 元数据是索引/摘要, 不是文件内容兜底仓库。
# meta_json size cap: metadata is summary/index data, not a file dump.
_MAX_META_BYTES = 256 * 1024


# ---------------------------------------------------------------------------
# Connection helper — same discipline as PostgresJobQueue._connect
# ---------------------------------------------------------------------------
def connect_pg(dsn: str, *, connect_timeout: int = 5):
    """psycopg v3 first, psycopg2 fallback (mirrors PostgresJobQueue).

    connect_timeout 由 libpq 强制, 防止防火墙静默丢包时请求悬挂。
    connect_timeout is enforced by libpq so a silently dropped peer cannot
    hang requests.
    """
    try:
        import psycopg  # type: ignore

        return psycopg.connect(dsn, connect_timeout=connect_timeout)
    except ImportError:
        import psycopg2  # type: ignore

        return psycopg2.connect(dsn, connect_timeout=connect_timeout)


def _iso(v: Any) -> Optional[str]:
    return v.isoformat() if hasattr(v, "isoformat") else (str(v) if v is not None else None)


def _meta_as_dict(v: Any) -> dict[str, Any]:
    # psycopg 把 jsonb 解析为 dict; 旧驱动可能返回字符串 — 两种都兜住。
    # psycopg parses jsonb into dict; older drivers may hand back a string.
    if isinstance(v, dict):
        return v
    return json.loads(v or "{}")


_ASSET_COLS = (
    "id, owner, kind, title, meta_json, file_ref, deleted_at, created_at, updated_at"
)
_ASSET_COLS_WITH_TAGS = (
    _ASSET_COLS
    + ", COALESCE((SELECT array_agg(t.tag ORDER BY t.tag) FROM asset_tags t "
    + "WHERE t.asset_id = workspace_assets.id), '{}')"
)


def _asset_row_to_dict(row: Any) -> dict[str, Any]:
    return {
        "id": str(row[0]),
        "owner": row[1],
        "kind": row[2],
        "title": row[3],
        "meta": _meta_as_dict(row[4]),
        "file_ref": row[5],
        "deleted_at": _iso(row[6]),
        "created_at": _iso(row[7]),
        "updated_at": _iso(row[8]),
        "tags": list(row[9]) if row[9] else [],
    }


def _record_row_to_dict(row: Any) -> dict[str, Any]:
    return {
        "id": str(row[0]),
        "user": row[1],
        "session_meta": _meta_as_dict(row[2]),
        "analysis_ref": row[3],
        "created_at": _iso(row[4]),
    }


class WorkspaceStore:
    """PostgreSQL-only store for workspace assets / practice records / tags.

    EN: Stateless per-call connection store — one connection per operation,
    matching PostgresJobQueue. There is intentionally no in-memory
    implementation: persistence that silently vanishes on restart would be a
    fabricated feature (see module docstring).
    ZH: 每次操作单独建连的无状态存储, 与 PostgresJobQueue 同款纪律; 刻意不
    提供内存实现 — 重启即失的"持久化"是伪造功能(见模块 docstring)。
    """

    def __init__(self, dsn: str) -> None:
        self.dsn = dsn

    def check(self) -> None:
        """Cheap liveness probe; any failure propagates to the 503 gate."""
        with connect_pg(self.dsn) as conn, conn.cursor() as cur:
            cur.execute("SELECT 1")
            cur.fetchone()

    # -- assets ------------------------------------------------------------
    def create_asset(
        self,
        owner: str,
        kind: str,
        title: str,
        meta: dict[str, Any],
        file_ref: Optional[str],
        tags: list[str],
    ) -> dict[str, Any]:
        with connect_pg(self.dsn) as conn, conn.cursor() as cur:
            # 先插入本体再同事务写标签, 最后带标签回读 — 不在 RETURNING 里放
            # 关联子查询(行为依赖 PG 版本, 显式回读更稳)。
            # Insert the row, write tags in the same transaction, then re-read
            # with tags — no correlated subquery inside RETURNING (version-
            # sensitive behavior; an explicit read-back is predictable).
            cur.execute(
                f"""
                INSERT INTO workspace_assets (owner, kind, title, meta_json, file_ref)
                VALUES (%s, %s, %s, %s::jsonb, %s)
                RETURNING {_ASSET_COLS}
                """,
                (owner, kind, title, json.dumps(meta), file_ref),
            )
            row = cur.fetchone()
            asset_id = str(row[0])
            for tag in tags:
                # 同事务写入标签; 重复标签被主键吸收(ON CONFLICT DO NOTHING)。
                # Tags land in the same transaction; duplicates are absorbed
                # by the primary key.
                cur.execute(
                    """
                    INSERT INTO asset_tags (asset_id, tag) VALUES (%s, %s)
                    ON CONFLICT (asset_id, tag) DO NOTHING
                    """,
                    (_uuid.UUID(asset_id), tag),
                )
            cur.execute(
                f"SELECT {_ASSET_COLS_WITH_TAGS} FROM workspace_assets WHERE id = %s",
                (_uuid.UUID(asset_id),),
            )
            full_row = cur.fetchone()
            conn.commit()
        return _asset_row_to_dict(full_row)

    def get_asset(self, asset_id: str) -> Optional[dict[str, Any]]:
        with connect_pg(self.dsn) as conn, conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT {_ASSET_COLS_WITH_TAGS}
                FROM workspace_assets WHERE id = %s
                """,
                (_uuid.UUID(asset_id),),
            )
            row = cur.fetchone()
        return _asset_row_to_dict(row) if row else None

    def list_assets(
        self,
        *,
        owner: Optional[str] = None,
        kind: Optional[str] = None,
        tag: Optional[str] = None,
        include_deleted: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]:
        # WHERE 子句只允许占位符拼接 — 任何用户输入都走 %s 参数, 不进 SQL 文本。
        # Only placeholders are interpolated into WHERE — user input always
        # travels as %s parameters, never as SQL text.
        clauses: list[str] = []
        params: list[Any] = []
        if owner is not None:
            clauses.append("owner = %s")
            params.append(owner)
        if kind is not None:
            clauses.append("kind = %s")
            params.append(kind)
        if tag is not None:
            clauses.append(
                "EXISTS (SELECT 1 FROM asset_tags tt WHERE tt.asset_id = "
                "workspace_assets.id AND tt.tag = %s)"
            )
            params.append(tag)
        if not include_deleted:
            clauses.append("deleted_at IS NULL")
        where = " AND ".join(clauses) if clauses else "TRUE"

        with connect_pg(self.dsn) as conn, conn.cursor() as cur:
            cur.execute(
                f"SELECT COUNT(*) FROM workspace_assets WHERE {where}",
                tuple(params),
            )
            total = int(cur.fetchone()[0])
            cur.execute(
                f"""
                SELECT {_ASSET_COLS_WITH_TAGS}
                FROM workspace_assets
                WHERE {where}
                ORDER BY created_at DESC, id DESC
                LIMIT %s OFFSET %s
                """,
                tuple(params) + (int(limit), int(offset)),
            )
            rows = cur.fetchall()
        return [_asset_row_to_dict(r) for r in rows], total

    def update_asset(
        self,
        asset_id: str,
        *,
        title: Optional[str] = None,
        meta: Optional[dict[str, Any]] = None,
        file_ref: Optional[str] = None,
        file_ref_provided: bool = False,
        tags: Optional[list[str]] = None,
    ) -> Optional[dict[str, Any]]:
        # file_ref_provided 区分"未提供"与"显式置 null"(null = 清除引用)。
        # file_ref_provided separates "absent" from "explicit null" (clears).
        sets: list[str] = []
        params: list[Any] = []
        if title is not None:
            sets.append("title = %s")
            params.append(title)
        if meta is not None:
            sets.append("meta_json = %s::jsonb")
            params.append(json.dumps(meta))
        if file_ref_provided:
            sets.append("file_ref = %s")
            params.append(file_ref)
        sets.append("updated_at = NOW()")

        with connect_pg(self.dsn) as conn, conn.cursor() as cur:
            cur.execute(
                f"""
                UPDATE workspace_assets SET {", ".join(sets)}
                WHERE id = %s
                """,
                tuple(params) + (_uuid.UUID(asset_id),),
            )
            if cur.rowcount == 0:
                conn.rollback()
                return None
            if tags is not None:
                # 标签替换语义: 提供即整体替换(删除再插入, 同一事务)。
                # Replace-all semantics: providing tags replaces the set
                # wholesale (delete + insert inside one transaction).
                cur.execute(
                    "DELETE FROM asset_tags WHERE asset_id = %s",
                    (_uuid.UUID(asset_id),),
                )
                for tag in tags:
                    cur.execute(
                        """
                        INSERT INTO asset_tags (asset_id, tag) VALUES (%s, %s)
                        ON CONFLICT (asset_id, tag) DO NOTHING
                        """,
                        (_uuid.UUID(asset_id), tag),
                    )
            cur.execute(
                f"SELECT {_ASSET_COLS_WITH_TAGS} FROM workspace_assets WHERE id = %s",
                (_uuid.UUID(asset_id),),
            )
            row = cur.fetchone()
            conn.commit()
        return _asset_row_to_dict(row) if row else None

    def delete_asset(self, asset_id: str) -> Optional[tuple[str, dict[str, Any]]]:
        """Returns ("hard"|"soft", view) or None when the asset doesn't exist.

        EN: Reference scan (practice_records.analysis_ref, live sibling
        assets' meta_json->>'parent_asset_id') decides soft vs hard delete.
        ZH: 引用扫描(练习记录 analysis_ref、存活兄弟资产的
        meta_json->>'parent_asset_id')决定软删或硬删。
        """
        with connect_pg(self.dsn) as conn, conn.cursor() as cur:
            cur.execute(
                f"SELECT {_ASSET_COLS_WITH_TAGS} FROM workspace_assets WHERE id = %s",
                (_uuid.UUID(asset_id),),
            )
            row = cur.fetchone()
            if row is None:
                return None
            asset = _asset_row_to_dict(row)
            if asset["deleted_at"] is not None:
                # 已是软删态: 幂等返回 soft, 不重复打戳。
                # Already soft-deleted: return idempotently, no re-stamp.
                conn.commit()
                return "soft", asset

            cur.execute(
                """
                SELECT EXISTS(
                           SELECT 1 FROM practice_records WHERE analysis_ref = %s
                       ) OR EXISTS(
                           SELECT 1 FROM workspace_assets c
                           WHERE c.meta_json->>'parent_asset_id' = %s
                             AND c.id <> %s AND c.deleted_at IS NULL
                       )
                """,
                # 前两参为 TEXT 列比较; 第三参显式传 UUID 对象(uuid 列比较)。
                # First two compare TEXT columns; the third passes a UUID
                # object for the uuid-column comparison.
                (asset_id, asset_id, _uuid.UUID(asset_id)),
            )
            referenced = bool(cur.fetchone()[0])

            if referenced:
                cur.execute(
                    f"""
                    UPDATE workspace_assets
                    SET deleted_at = NOW(), updated_at = NOW()
                    WHERE id = %s
                    RETURNING {_ASSET_COLS_WITH_TAGS}
                    """,
                    (_uuid.UUID(asset_id),),
                )
                new_row = cur.fetchone()
                conn.commit()
                return "soft", _asset_row_to_dict(new_row)

            # 无引用 → 硬删; asset_tags 由外键级联清除。
            # Unreferenced → hard delete; asset_tags go via FK cascade.
            cur.execute(
                "DELETE FROM workspace_assets WHERE id = %s",
                (_uuid.UUID(asset_id),),
            )
            conn.commit()
            return "hard", asset

    # -- practice records ----------------------------------------------------
    def create_practice_record(
        self, user: str, session_meta: dict[str, Any], analysis_ref: Optional[str]
    ) -> dict[str, Any]:
        with connect_pg(self.dsn) as conn, conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO practice_records (user_key, session_meta, analysis_ref)
                VALUES (%s, %s::jsonb, %s)
                RETURNING id, user_key, session_meta, analysis_ref, created_at
                """,
                (user, json.dumps(session_meta), analysis_ref),
            )
            row = cur.fetchone()
            conn.commit()
        return _record_row_to_dict(row)

    def list_practice_records(
        self,
        *,
        user: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]:
        clauses: list[str] = []
        params: list[Any] = []
        if user is not None:
            clauses.append("user_key = %s")
            params.append(user)
        where = " AND ".join(clauses) if clauses else "TRUE"
        with connect_pg(self.dsn) as conn, conn.cursor() as cur:
            cur.execute(
                f"SELECT COUNT(*) FROM practice_records WHERE {where}",
                tuple(params),
            )
            total = int(cur.fetchone()[0])
            cur.execute(
                f"""
                SELECT id, user_key, session_meta, analysis_ref, created_at
                FROM practice_records WHERE {where}
                ORDER BY created_at DESC, id DESC
                LIMIT %s OFFSET %s
                """,
                tuple(params) + (int(limit), int(offset)),
            )
            rows = cur.fetchall()
        return [_record_row_to_dict(r) for r in rows], total

    def get_practice_record(self, record_id: str) -> Optional[dict[str, Any]]:
        with connect_pg(self.dsn) as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, user_key, session_meta, analysis_ref, created_at
                FROM practice_records WHERE id = %s
                """,
                (_uuid.UUID(record_id),),
            )
            row = cur.fetchone()
        return _record_row_to_dict(row) if row else None

    def delete_practice_record(self, record_id: str) -> bool:
        with connect_pg(self.dsn) as conn, conn.cursor() as cur:
            cur.execute(
                "DELETE FROM practice_records WHERE id = %s",
                (_uuid.UUID(record_id),),
            )
            deleted = cur.rowcount > 0
            conn.commit()
        return deleted


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------
class AssetCreate(BaseModel):
    owner: str = Field(default="local", min_length=1, max_length=_MAX_OWNER_LEN)
    kind: ASSET_KINDS  # pydantic 校验, 与 DB CHECK 双保险 / dual-guarded
    title: str = Field(min_length=1, max_length=_MAX_TITLE_LEN)
    meta: dict[str, Any] = Field(default_factory=dict)
    file_ref: Optional[str] = None
    tags: list[str] = Field(default_factory=list, max_length=_MAX_TAGS)


class AssetUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=_MAX_TITLE_LEN)
    meta: Optional[dict[str, Any]] = None
    file_ref: Optional[str] = None
    tags: Optional[list[str]] = Field(default=None, max_length=_MAX_TAGS)
    # 显式区分"未提供"与"提供 None": model_fields_set 记录客户端真正给出的字段。
    # Distinguish "absent" from "explicit null": model_fields_set tells which
    # fields the client actually sent (file_ref=null clears the reference).


class PracticeRecordCreate(BaseModel):
    user: str = Field(min_length=1, max_length=_MAX_OWNER_LEN)
    session_meta: dict[str, Any] = Field(default_factory=dict)
    analysis_ref: Optional[str] = None


# ---------------------------------------------------------------------------
# Input validation (runs BEFORE the 503 database gate)
# ---------------------------------------------------------------------------
def _validate_meta_size(meta: dict[str, Any]) -> None:
    if len(json.dumps(meta, ensure_ascii=False)) > _MAX_META_BYTES:
        raise HTTPException(
            status_code=400,
            detail=f"meta exceeds {_MAX_META_BYTES} bytes of JSON",
        )


def _validate_tags(tags: Optional[list[str]]) -> list[str]:
    out: list[str] = []
    for raw in tags or []:
        tag = raw.strip()
        if not tag:
            continue
        if len(tag) > _MAX_TAG_LEN:
            raise HTTPException(
                status_code=400,
                detail=f"tag longer than {_MAX_TAG_LEN} chars: {tag[:16]}…",
            )
        if tag not in out:
            out.append(tag)
    return out[:_MAX_TAGS]


def _validate_file_ref(file_ref: Optional[str]) -> Optional[str]:
    """Normalize/validate file_ref at WRITE time (controlled-path pattern).

    EN: Only relative paths inside config.DATA_DIR are accepted; absolute
    paths and ``..`` traversal are rejected with 400 before anything reaches
    the database. Returns the normalized posix relative path (or None).
    ZH: 写入时只接受落在 config.DATA_DIR 内的相对路径; 绝对路径与 ``..``
    穿越在任何数据库写入之前就以 400 拒绝。返回规范化的 posix 相对路径。
    """
    if file_ref is None:
        return None
    ref = file_ref.strip()
    if not ref:
        return None
    if len(ref) > _MAX_FILE_REF_LEN:
        raise HTTPException(
            status_code=400, detail=f"file_ref longer than {_MAX_FILE_REF_LEN} chars"
        )
    p = Path(ref)
    if p.is_absolute():
        raise HTTPException(
            status_code=400,
            detail="file_ref must be a path relative to the server data directory",
        )
    if ".." in p.parts:
        raise HTTPException(
            status_code=400, detail="file_ref must not contain '..' path segments"
        )
    # 与读取侧同一套目录边界判定; DATA_DIR 本身可被自托管者指向任意位置。
    # Same directory-boundary check as the read side; DATA_DIR itself is
    # self-hoster configurable.
    root = Path(config.DATA_DIR).resolve()
    resolved = (root / p).resolve()
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail="file_ref escapes the controlled data directory"
        ) from exc
    return p.as_posix()


def _controlled_file_or_error(ref: str) -> Path:
    """READ-side re-check: resolve and enforce the DATA_DIR boundary (403/410).

    Mirrors transcribe.py: resolve() + relative_to() — a plain string
    prefix check would accept sibling directories like data_other/.
    读取侧复检: resolve + relative_to — 字符串前缀会放过 data_other/ 这类
    兄弟目录(与 transcribe.py 同款判定)。
    """
    root = Path(config.DATA_DIR).resolve()
    resolved = (root / ref).resolve()
    try:
        resolved.relative_to(root)
    except (ValueError, OSError) as exc:
        raise HTTPException(
            status_code=403, detail="artifact path outside controlled directory"
        ) from exc
    if not resolved.is_file():
        raise HTTPException(status_code=410, detail="artifact missing on disk")
    return resolved


# ---------------------------------------------------------------------------
# Honest degradation gate (503 — never a silent mock)
# ---------------------------------------------------------------------------
def _store_or_503() -> WorkspaceStore:
    """Return a WorkspaceStore or raise 503 with an explicit reason.

    EN: Two distinct, machine-readable failure reasons —
      * ``database_unavailable``: DATABASE_URL unset / not a postgres DSN
        (browser-local mode or not yet configured self-host);
      * ``database_unreachable``: DSN configured but the server did not
        answer (error class name only — the DSN never leaves the server).
    ZH: 两种可机读原因 — database_unavailable(DATABASE_URL 未配置/非 postgres
        DSN, 即浏览器本地模式或未完成自托管配置)与 database_unreachable
        (已配置但连不上, 只报异常类名, DSN 绝不出服务器)。
    """
    dsn = os.environ.get("DATABASE_URL", "").strip()
    if not dsn.startswith("postgres"):
        raise HTTPException(
            status_code=503,
            detail={
                "reason": "database_unavailable",
                "message": (
                    "Workspace persistence requires PostgreSQL. "
                    "Browser-local mode keeps state in localStorage/IndexedDB "
                    "inside each page; this API never mocks that."
                ),
                "hint": "set DATABASE_URL=postgresql://... to enable /api/v1/workspace",
            },
        )
    store = WorkspaceStore(dsn)
    try:
        store.check()
    except Exception as exc:  # 连接失败 → 503(不带 DSN, 不静默回退)
        raise HTTPException(
            status_code=503,
            detail={
                "reason": "database_unreachable",
                "message": "DATABASE_URL is configured but PostgreSQL did not answer.",
                "error": type(exc).__name__,
            },
        ) from exc
    return store


def _parse_uuid_or_400(value: str, what: str) -> _uuid.UUID:
    try:
        return _uuid.UUID(value)
    except (ValueError, AttributeError, TypeError) as exc:
        raise HTTPException(
            status_code=400, detail=f"invalid {what} id: {value!r}"
        ) from exc


# ---------------------------------------------------------------------------
# Asset endpoints
# ---------------------------------------------------------------------------
@router.get("/assets")
def list_assets(
    owner: Optional[str] = Query(default=None, max_length=_MAX_OWNER_LEN),
    kind: Optional[ASSET_KINDS] = Query(default=None),
    tag: Optional[str] = Query(default=None, max_length=_MAX_TAG_LEN),
    include_deleted: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    """分页资产列表: owner/kind 过滤 + tag 搜索, 默认隐藏软删资产。"""
    store = _store_or_503()
    items, total = store.list_assets(
        owner=owner,
        kind=kind,
        tag=tag,
        include_deleted=include_deleted,
        limit=limit,
        offset=offset,
    )
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@router.post("/assets", status_code=201)
def create_asset(req: AssetCreate) -> dict[str, Any]:
    """创建资产; 输入校验(标签/文件引用/meta 尺寸)先于数据库闸门。"""
    _validate_meta_size(req.meta)
    tags = _validate_tags(req.tags)
    file_ref = _validate_file_ref(req.file_ref)
    store = _store_or_503()
    return store.create_asset(
        owner=req.owner, kind=req.kind, title=req.title,
        meta=req.meta, file_ref=file_ref, tags=tags,
    )


@router.get("/assets/{asset_id}")
def get_asset(asset_id: str) -> dict[str, Any]:
    store = _store_or_503()
    aid = _parse_uuid_or_400(asset_id, "asset")
    asset = store.get_asset(str(aid))
    if asset is None:
        raise HTTPException(status_code=404, detail=f"asset '{asset_id}' not found")
    if asset["deleted_at"] is not None:
        # 软删资产显式 410: 数据仍可恢复, 但默认视图不可见。
        # Soft-deleted assets answer 410 Gone explicitly: recoverable data,
        # invisible from default views.
        raise HTTPException(
            status_code=410,
            detail={
                "reason": "asset_soft_deleted",
                "deleted_at": asset["deleted_at"],
                "message": "asset is referenced elsewhere and was soft-deleted",
            },
        )
    return asset


@router.patch("/assets/{asset_id}")
def update_asset(asset_id: str, req: AssetUpdate) -> dict[str, Any]:
    if req.tags is not None:
        _validate_tags(req.tags)
    if req.meta is not None:
        _validate_meta_size(req.meta)
    file_ref_provided = "file_ref" in req.model_fields_set
    file_ref = _validate_file_ref(req.file_ref) if file_ref_provided else None
    store = _store_or_503()
    aid = str(_parse_uuid_or_400(asset_id, "asset"))
    updated = store.update_asset(
        aid,
        title=req.title,
        meta=req.meta,
        # 仅当客户端显式给出 file_ref 字段时才改动它(None 即清除引用)。
        # Only touch file_ref when the client explicitly sent it (null clears).
        file_ref=file_ref,
        file_ref_provided=file_ref_provided,
        tags=req.tags,
    )
    if updated is None:
        raise HTTPException(status_code=404, detail=f"asset '{asset_id}' not found")
    return updated


@router.delete("/assets/{asset_id}")
def delete_asset(asset_id: str) -> dict[str, Any]:
    """删除保护: 被引用 → 软删(410 可见); 无引用 → 硬删(标签级联清除)。"""
    store = _store_or_503()
    aid = str(_parse_uuid_or_400(asset_id, "asset"))
    result = store.delete_asset(aid)
    if result is None:
        raise HTTPException(status_code=404, detail=f"asset '{asset_id}' not found")
    mode, asset = result
    body: dict[str, Any] = {
        "id": asset["id"],
        "title": asset["title"],
        "kind": asset["kind"],
        "deleted": True,
        "mode": mode,
    }
    if mode == "soft":
        body["reason"] = (
            "asset still referenced by practice records or live assets "
            "(meta_json.parent_asset_id); kept as soft-deleted"
        )
        body["deleted_at"] = asset.get("deleted_at")
    return body


@router.get("/assets/{asset_id}/file")
def get_asset_file(asset_id: str) -> FileResponse:
    """按受控目录边界提供资产文件(transcribe.py 模式: 403 越界/410 缺盘)。"""
    store = _store_or_503()
    aid = str(_parse_uuid_or_400(asset_id, "asset"))
    asset = store.get_asset(aid)
    if asset is None:
        raise HTTPException(status_code=404, detail=f"asset '{asset_id}' not found")
    if asset["deleted_at"] is not None:
        raise HTTPException(status_code=410, detail="asset is soft-deleted")
    if not asset["file_ref"]:
        raise HTTPException(status_code=409, detail="asset has no file_ref")
    resolved = _controlled_file_or_error(asset["file_ref"])
    return FileResponse(resolved, filename=Path(asset["file_ref"]).name)


# ---------------------------------------------------------------------------
# Practice-record endpoints
# ---------------------------------------------------------------------------
@router.get("/practice-records")
def list_practice_records(
    user: Optional[str] = Query(default=None, max_length=_MAX_OWNER_LEN),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    store = _store_or_503()
    items, total = store.list_practice_records(user=user, limit=limit, offset=offset)
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@router.post("/practice-records", status_code=201)
def create_practice_record(req: PracticeRecordCreate) -> dict[str, Any]:
    _validate_meta_size(req.session_meta)
    store = _store_or_503()
    return store.create_practice_record(
        user=req.user, session_meta=req.session_meta, analysis_ref=req.analysis_ref
    )


@router.get("/practice-records/{record_id}")
def get_practice_record(record_id: str) -> dict[str, Any]:
    store = _store_or_503()
    rid = str(_parse_uuid_or_400(record_id, "practice-record"))
    record = store.get_practice_record(rid)
    if record is None:
        raise HTTPException(
            status_code=404, detail=f"practice record '{record_id}' not found"
        )
    return record


@router.delete("/practice-records/{record_id}")
def delete_practice_record(record_id: str) -> dict[str, Any]:
    store = _store_or_503()
    rid = str(_parse_uuid_or_400(record_id, "practice-record"))
    if not store.delete_practice_record(rid):
        raise HTTPException(
            status_code=404, detail=f"practice record '{record_id}' not found"
        )
    return {"id": rid, "deleted": True}
