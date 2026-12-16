"""Music Workspace unified persistence (V1.0 workflow N) — CRUD API.

R5 扩展(Agent Z, 全平台资产互通)/ R5 extension (asset interop):

EN: The asset model is upgraded from a module-local library to the platform
    shared asset layer:
      - ``kind`` grows to seven values: score | recording | generation |
        analysis | practice | **accompaniment** (伴奏记录) | **motion**
        (动作分析) — mirroring migration 0005's CHECK constraint;
      - ``source_module`` (default ``workspace``): lowercase slug of the
        producing module (score_studio | academy | maestro | motion | exam |
        ensemble | performance | ...). Open set ON PURPOSE — attributing a
        new module must not require a migration, so no CHECK constraint;
      - ``parent_asset_id`` (NULL = root version): version chain via a
        self-FK with ON DELETE SET NULL. ``GET /assets/{id}/versions`` walks
        the chain (up to the root, then root→leaf). Branching is possible
        (no uniqueness on parent) and reported breadth-first by depth;
      - ``project_id`` (optional, opaque ≤128 chars): project attribution,
        filterable. NOT an FK yet — no projects table exists in the
        single-user schema;
      - unified search ``q``: case-insensitive substring across title AND
        tags (LIKE metacharacters % _ \\ are escaped); the exact-match
        ``tag`` parameter remains for backward compatibility.

    SECURITY BOUNDARY (honest, verified scope) / 安全边界(如实验收范围):
    This API does NOT implement authentication or authorization. ``owner``
    is a client-asserted plain string (default ``local``) — it is a labeling
    convenience, NOT an isolation boundary, and this module must not be
    claimed as multi-tenant safe on the basis of that field alone. What IS
    accepted and verified here: single-user self-hosting (one operator, one
    PostgreSQL). What multi-user mode would additionally require (designed
    for, NOT implemented):
      1. real authentication (server-validated session/identity; the
         client-asserted ``owner`` replaced by the authenticated identity);
      2. server-enforced scoping (every read/write filtered by the
         authenticated principal — never by a request parameter);
      3. cross-user isolation tests (user B cannot read/patch/delete/list
         user A's assets; 404-not-403 semantics decided there);
      4. ``owner`` upgraded to an FK on users(id) and ``project_id`` bound
         to a projects table;
      5. audit logging for cross-module asset attribution.
    Until all five land, deployments must treat this router as single-user.

    R5 之前的行为(全部保留)/ Pre-R5 behavior (all kept):

EN: PostgreSQL-backed CRUD for the Music Workspace:
      - assets: score | recording | generation | analysis | practice,
        with title / meta_json / file_ref / tags, paginated listing,
        kind filter and tag search;
      - practice records: structured practice-session records that can
        reference an analysis asset;
      - deletion protection: an asset still referenced by a practice
        record's ``analysis_ref``, by another live asset's
        ``meta_json->>'parent_asset_id'`` (legacy, meta-based chain) or by
        another live asset's ``parent_asset_id`` column (R5 version chain)
        is SOFT-deleted (deleted_at set) instead of removed; unreferenced
        assets are hard-deleted and their tags cascade away (FK ON DELETE
        CASCADE).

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
    Syntactic validation (formats, lengths) stays pre-gate; semantic checks
    that need the database (parent asset exists / same kind / not
    soft-deleted) run post-gate and answer 400 with an explicit message.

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
      - 资产: 七类(kind 见上), 带 title / meta_json / file_ref / 标签 /
        来源模块 / 版本链 / 项目归属, 分页列表、kind 过滤、q 统一搜索
        (标题+标签不区分大小写子串, LIKE 元字符已转义)、tag 精确搜索保留;
      - 练习记录: 结构化练习记录, 可引用分析类资产;
      - 删除保护: 仍被练习记录 analysis_ref、其它存活资产
        meta_json->>'parent_asset_id'(旧版 meta 链)或
        ``parent_asset_id`` 列(R5 版本链)引用的资产走软删(deleted_at 置位);
        无引用的资产硬删, 其标签经外键级联清除。

    只复用既有持久化纪律 — 环境变量 DATABASE_URL + psycopg/psycopg2 连接,
    与 backend/app/database/job_queue.py 完全一致; 不引入新数据库/消息队列,
    且刻意不为本路由提供内存回退。

    诚实降级(不静默 mock): DATABASE_URL 不是 postgres DSN 时所有端点返回
    503 + 机读原因 {"reason": "database_unavailable", ...}; DSN 已配置但
    连不上时返回 503 + database_unreachable, 只带异常类名(绝不回显 DSN,
    防止凭据泄漏)。请求校验(422/400)刻意放在数据库闸门之前 — 非法请求
    无论数据库状态如何都按其本身的问题被拒绝。语法校验(格式/长度)留在闸门
    之前; 需要数据库的语义校验(父资产存在/同类/未软删)在闸门之后以 400 +
    明确消息回答。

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

# 与迁移 0003→0005 的 CHECK 约束保持一致的字段取值(七类资产)。
# Kind values mirror the CHECK constraint of migrations 0003→0005.
ASSET_KINDS = Literal[
    "score", "recording", "generation", "analysis", "practice",
    "accompaniment", "motion",
]
# 已知来源模块 slug(文档化用; 服务端不做 CHECK — 开放集合, 见 docstring)。
# Known source-module slugs (documentation only; no server CHECK — open set).
KNOWN_SOURCE_MODULES = (
    "workspace", "score_studio", "academy", "maestro", "motion", "exam",
    "ensemble", "performance",
)

_MAX_TAG_LEN = 64
_MAX_TAGS = 32
_MAX_TITLE_LEN = 300
_MAX_OWNER_LEN = 128
_MAX_FILE_REF_LEN = 512
_MAX_SOURCE_MODULE_LEN = 64
_MAX_PROJECT_ID_LEN = 128
# 版本链/祖先环游的深度上限: 防御脏数据成环时递归 CTE 失控。
# Depth cap for version-chain walks: defends the recursive CTE against
# corrupted cyclic data.
_MAX_CHAIN_DEPTH = 64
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
    "id, owner, kind, title, meta_json, file_ref, deleted_at, created_at, "
    "updated_at, source_module, parent_asset_id, project_id"
)
_ASSET_COLS_WITH_TAGS = (
    _ASSET_COLS
    + ", COALESCE((SELECT array_agg(t.tag ORDER BY t.tag) FROM asset_tags t "
    + "WHERE t.asset_id = workspace_assets.id), '{}')"
)


def _asset_row_to_dict(row: Any) -> dict[str, Any]:
    # 列序 = _ASSET_COLS(12 列, 索引 0-11) + tags(索引 12)。
    # Column order = _ASSET_COLS (12 columns, indices 0-11) + tags (index 12).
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
        "source_module": row[9],
        "parent_asset_id": str(row[10]) if row[10] else None,
        "project_id": row[11],
        "tags": list(row[12]) if row[12] else [],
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
        source_module: str = "workspace",
        parent_asset_id: Optional[_uuid.UUID] = None,
        project_id: Optional[str] = None,
    ) -> dict[str, Any]:
        with connect_pg(self.dsn) as conn, conn.cursor() as cur:
            # 先插入本体再同事务写标签, 最后带标签回读 — 不在 RETURNING 里放
            # 关联子查询(行为依赖 PG 版本, 显式回读更稳)。
            # Insert the row, write tags in the same transaction, then re-read
            # with tags — no correlated subquery inside RETURNING (version-
            # sensitive behavior; an explicit read-back is predictable).
            cur.execute(
                f"""
                INSERT INTO workspace_assets
                    (owner, kind, title, meta_json, file_ref,
                     source_module, parent_asset_id, project_id)
                VALUES (%s, %s, %s, %s::jsonb, %s, %s, %s, %s)
                RETURNING {_ASSET_COLS}
                """,
                (owner, kind, title, json.dumps(meta), file_ref,
                 source_module, parent_asset_id, project_id),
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

    # -- version chain (R5 资产互通 / R5 asset interop) ----------------------
    def ancestor_ids(self, asset_id: str) -> set[str]:
        """向上收集祖先 id 集合(仅沿 parent_asset_id 上行, 不含子孙)。

        EN: Strictly an UP-walk — used by the PATCH cycle guard, where "would
        this re-parent close a loop?" is exactly "is the asset being patched
        an ancestor of the proposed parent?" A full-chain walk would wrongly
        reject re-parenting a leaf under its own root (a legal branch).
        ZH: 严格只向上游走 — 供 PATCH 成环防御使用: "这次重挂会不会闭环"等价
        于"被改资产是否为拟挂父资产的祖先"。若用全链(含子孙)判定, 会把
        "叶子重挂回自己的根"这种合法分支误判成环。
        """
        with connect_pg(self.dsn) as conn, conn.cursor() as cur:
            cur.execute(
                f"""
                WITH RECURSIVE up AS (
                    SELECT w.parent_asset_id AS pid, 0 AS depth
                    FROM workspace_assets w
                    WHERE w.id = %s AND w.parent_asset_id IS NOT NULL
                    UNION ALL
                    SELECT w.parent_asset_id, up.depth + 1
                    FROM workspace_assets w JOIN up ON w.id = up.pid
                    WHERE up.depth < {_MAX_CHAIN_DEPTH} AND w.parent_asset_id IS NOT NULL
                )
                SELECT DISTINCT pid::text FROM up
                """,
                (_uuid.UUID(asset_id),),
            )
            rows = cur.fetchall()
        return {r[0] for r in rows}
    def version_chain(self, asset_id: str) -> Optional[list[dict[str, Any]]]:
        """Walk the version chain containing ``asset_id`` (root → leaf order).

        EN: Two recursive CTEs — walk UP from the anchor asset to the chain
        root via parent_asset_id, then walk DOWN from the root collecting
        every member (live or soft-deleted) breadth-first by depth. Depth is
        capped at _MAX_CHAIN_DEPTH so corrupted cyclic data cannot spin the
        recursion forever (the API layer prevents cycles; this defends in
        depth). Soft-deleted members stay in the chain with deleted_at
        visible — a chain is a provenance view, not a live listing. Rows are
        laid out exactly like _ASSET_COLS_WITH_TAGS with chain_depth
        appended LAST so _asset_row_to_dict can be reused unchanged.

        ZH: 两个递归 CTE — 先从锚点资产沿 parent_asset_id 向上找到链根, 再
        从根向下按层收集整条链(含软删成员, deleted_at 如实可见)。版本链是
        溯源视图, 不是存活列表。深度上限 _MAX_CHAIN_DEPTH 防御脏数据成环
        (API 层已阻止成环, 此处纵深防御)。行布局与 _ASSET_COLS_WITH_TAGS
        完全一致, 仅在末尾追加 chain_depth, 因此可直接复用
        _asset_row_to_dict。
        """
        with connect_pg(self.dsn) as conn, conn.cursor() as cur:
            cur.execute(
                f"""
                WITH RECURSIVE up AS (
                    SELECT w.id AS id, w.parent_asset_id AS parent_asset_id, 0 AS depth
                    FROM workspace_assets w WHERE w.id = %s
                    UNION ALL
                    SELECT w.id, w.parent_asset_id, up.depth + 1
                    FROM workspace_assets w JOIN up ON w.id = up.parent_asset_id
                    WHERE up.depth < {_MAX_CHAIN_DEPTH}
                ),
                root AS (
                    SELECT id FROM up ORDER BY depth DESC LIMIT 1
                ),
                down AS (
                    SELECT w.id AS id, 0 AS depth
                    FROM workspace_assets w
                    WHERE w.id = (SELECT id FROM root)
                    UNION ALL
                    SELECT w.id, down.depth + 1
                    FROM workspace_assets w JOIN down ON w.parent_asset_id = down.id
                    WHERE down.depth < {_MAX_CHAIN_DEPTH}
                )
                SELECT d.id, d.owner, d.kind, d.title, d.meta_json, d.file_ref,
                       d.deleted_at, d.created_at, d.updated_at,
                       d.source_module, d.parent_asset_id, d.project_id,
                       COALESCE((SELECT array_agg(t.tag ORDER BY t.tag)
                                 FROM asset_tags t WHERE t.asset_id = d.id), '{{}}')
                           AS tags,
                       down.depth AS chain_depth
                FROM workspace_assets d JOIN down ON d.id = down.id
                ORDER BY down.depth ASC, d.created_at ASC, d.id ASC
                """,
                (_uuid.UUID(asset_id),),
            )
            rows = cur.fetchall()
        if not rows:
            return None
        out: list[dict[str, Any]] = []
        for r in rows:
            item = _asset_row_to_dict(r)
            item["chain_depth"] = int(r[13])
            out.append(item)
        return out

    def list_assets(
        self,
        *,
        owner: Optional[str] = None,
        kind: Optional[str] = None,
        tag: Optional[str] = None,
        q: Optional[str] = None,
        source_module: Optional[str] = None,
        project_id: Optional[str] = None,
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
        if q is not None:
            # 统一搜索: 标题或标签的不区分大小写子串。LIKE 元字符(% _ \)必须
            # 转义, 否则用户输入 "100%" 会变成通配符(既泄漏语义又可拖库)。
            # ILIKE 的默认转义符就是反斜杠, 无需显式 ESCAPE 子句。
            # Unified search: case-insensitive substring across title AND
            # tags. LIKE metacharacters (% _ \) must be escaped or an input
            # like "100%" turns into a wildcard. ILIKE's default escape
            # character is the backslash; no explicit ESCAPE clause needed.
            pattern = f"%{_escape_like(q)}%"
            clauses.append(
                "(title ILIKE %s OR EXISTS (SELECT 1 FROM asset_tags tq "
                "WHERE tq.asset_id = workspace_assets.id AND tq.tag ILIKE %s))"
            )
            params.extend([pattern, pattern])
        if source_module is not None:
            clauses.append("source_module = %s")
            params.append(source_module)
        if project_id is not None:
            clauses.append("project_id = %s")
            params.append(project_id)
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
        parent_asset_id: Optional[_uuid.UUID] = None,
        parent_asset_id_provided: bool = False,
        project_id: Optional[str] = None,
        project_id_provided: bool = False,
    ) -> Optional[dict[str, Any]]:
        # *_provided 区分"未提供"与"显式置 null"(null = 清除引用/归属)。
        # *_provided separates "absent" from "explicit null" (clears the
        # reference / attribution).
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
        if parent_asset_id_provided:
            sets.append("parent_asset_id = %s")
            params.append(parent_asset_id)
        if project_id_provided:
            sets.append("project_id = %s")
            params.append(project_id)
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
        assets' meta_json->>'parent_asset_id' legacy chain, live children via
        the R5 parent_asset_id column) decides soft vs hard delete.
        ZH: 引用扫描(练习记录 analysis_ref、存活兄弟资产的
        meta_json->>'parent_asset_id' 旧版链、R5 parent_asset_id 列的存活
        子版本)决定软删或硬删。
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
            already_soft = asset["deleted_at"] is not None

            cur.execute(
                """
                SELECT EXISTS(
                           SELECT 1 FROM practice_records WHERE analysis_ref = %s
                       ) OR EXISTS(
                           SELECT 1 FROM workspace_assets c
                           WHERE c.meta_json->>'parent_asset_id' = %s
                             AND c.id <> %s AND c.deleted_at IS NULL
                       ) OR EXISTS(
                           SELECT 1 FROM workspace_assets c
                           WHERE c.parent_asset_id = %s
                             AND c.deleted_at IS NULL
                       )
                """,
                # 前两参为 TEXT 列比较; 第三、四参显式传 UUID 对象(uuid 列比较)。
                # First two compare TEXT columns; the third and fourth pass a
                # UUID object for the uuid-column comparisons.
                (asset_id, asset_id, _uuid.UUID(asset_id), _uuid.UUID(asset_id)),
            )
            referenced = bool(cur.fetchone()[0])

            if already_soft and referenced:
                # 已软删且仍被引用: 幂等返回 soft, 不重复打戳。
                # Already soft-deleted and still referenced: idempotent soft.
                conn.commit()
                return "soft", asset
            if already_soft and not referenced:
                # 语义裁定(集成侧终验, 保留原设计声明): 软删是"引用保护机制"
                # 而非终身判决 — 原测试 docstring(交付时即声明)明确"解除引用
                # 后可硬删(软删态是引用保护的实现细节)"。对已软删资产复查
                # 引用: 仍在 → 幂等 soft; 解除 → 升级硬删(用户可清理过期
                # 版本树)。拒绝"改测试凑实现"的幂等锁定方向。
                # Semantic ruling (integration-side final acceptance, keeping
                # the originally declared design): soft delete is a
                # reference-protection mechanism, not a life sentence — the
                # original test docstring explicitly declared that once
                # unreferenced, the parent hard-deletes. Re-check references
                # for already-soft assets: still referenced → idempotent
                # soft; unreferenced → upgrade to hard (users can clean up
                # stale version trees). Reject the "rewrite tests to fit the
                # implementation" direction.
                pass  # 落入下方硬删路径 / fall through to the hard-delete path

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
    # R5 资产互通字段: 来源模块(缺省 workspace)、版本链父指针、项目归属。
    # R5 interop fields: source module (default workspace), version-chain
    # parent pointer, project attribution. parent_asset_id 是 UUID 字符串,
    # 由 _parse_uuid_or_400 统一校验(400, 与路径参数同款消息格式)。
    # parent_asset_id is a UUID string validated by _parse_uuid_or_400
    # (400, same message shape as path parameters).
    source_module: Optional[str] = Field(default=None, max_length=_MAX_SOURCE_MODULE_LEN)
    parent_asset_id: Optional[str] = None
    project_id: Optional[str] = Field(default=None, max_length=_MAX_PROJECT_ID_LEN)


class AssetUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=_MAX_TITLE_LEN)
    meta: Optional[dict[str, Any]] = None
    file_ref: Optional[str] = None
    tags: Optional[list[str]] = Field(default=None, max_length=_MAX_TAGS)
    # source_module 刻意不可改: 来源模块是溯源属性, 由创建方一次性归属。
    # source_module is deliberately immutable: provenance belongs to the
    # creating module and is attributed exactly once, at creation.
    parent_asset_id: Optional[str] = None
    project_id: Optional[str] = Field(default=None, max_length=_MAX_PROJECT_ID_LEN)
    # 显式区分"未提供"与"提供 None": model_fields_set 记录客户端真正给出的字段。
    # Distinguish "absent" from "explicit null": model_fields_set tells which
    # fields the client actually sent (file_ref=null clears the reference;
    # project_id=null clears the attribution).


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


def _escape_like(text: str) -> str:
    r"""转义 LIKE/ILIKE 元字符(% _ \), 使 q 是纯子串语义而非通配符。

    Escape LIKE/ILIKE metacharacters (% _ \) so ``q`` stays a plain
    substring match instead of turning user input into wildcards. ILIKE's
    default escape character is the backslash, so escaping alone is enough.
    """
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _validate_source_module(raw: Optional[str]) -> str:
    """规范化来源模块 slug: strip → lower → 空值回退 'workspace'。

    Normalize the source-module slug: strip → lowercase → empty falls back
    to 'workspace'. Deliberately no CHECK against KNOWN_SOURCE_MODULES —
    the set is open (new modules attribute themselves without a migration);
    length is capped by the pydantic field.
    """
    slug = (raw or "").strip().lower()
    return slug or "workspace"


def _validate_project_id(raw: Optional[str]) -> Optional[str]:
    """规范化项目归属: strip, 空串归 None(不归属)。长度由 pydantic 上限把关。

    Normalize the project attribution: strip; empty becomes None
    (unattributed). Length is capped by the pydantic field.
    """
    value = (raw or "").strip()
    return value or None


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


def _validate_parent_for_versioning(
    store: WorkspaceStore, parent_id: str, kind: str, *, self_id: Optional[str] = None
) -> None:
    """版本链父指针的语义校验(需要数据库 → 闸门之后执行)。

    EN: The parent must (a) exist, (b) be live (not soft-deleted), (c) carry
    the SAME kind — a version chain versions one artifact across edits, and
    (d) not be a descendant of the asset being updated (cycle guard for
    PATCH; at CREATE the new id does not exist yet, so no cycle is
    possible). Failures answer 400 with an explicit machine-readable reason.

    ZH: 父资产必须 (a) 存在, (b) 未软删, (c) 与新资产同类 — 版本链是对同一
    产物跨次编辑的版本化, 跨类不成链; (d) 在 PATCH 场景不得是本资产的子孙
    (成环防御; CREATE 时新 id 尚不存在, 不可能成环)。失败以 400 + 机读原因
    回答。
    """
    parent = store.get_asset(parent_id)
    if parent is None:
        raise HTTPException(
            status_code=400,
            detail={"reason": "parent_asset_not_found",
                    "message": f"parent asset '{parent_id}' does not exist"},
        )
    if parent["deleted_at"] is not None:
        raise HTTPException(
            status_code=400,
            detail={"reason": "parent_asset_soft_deleted",
                    "message": "parent asset is soft-deleted and cannot be versioned from"},
        )
    if parent["kind"] != kind:
        raise HTTPException(
            status_code=400,
            detail={"reason": "parent_kind_mismatch",
                    "message": (
                        f"version chain requires the same kind: parent is "
                        f"'{parent['kind']}', new asset is '{kind}'"
                    )},
        )
    if self_id is not None:
        # 环游防御: 只查祖先链 — self 成为拟挂父资产的祖先才会闭环; 挂到
        # 自己的根(合法分支)或无关链都不拦。自指(parent = self)必环, 直接拒。
        # Cycle guard: ancestors ONLY — a loop forms exactly when the asset
        # being patched is an ANCESTOR of the proposed parent. Re-parenting a
        # leaf under its own root (a legal branch) must pass. Self-parenting
        # is always a loop → reject immediately.
        if parent_id == self_id:
            raise HTTPException(
                status_code=400,
                detail={"reason": "version_cycle",
                        "message": "parent_asset_id must not reference the asset itself"},
            )
        ancestors = store.ancestor_ids(parent_id)
        if self_id in ancestors:
            raise HTTPException(
                status_code=400,
                detail={"reason": "version_cycle",
                        "message": (
                            "parent_asset_id would create a version chain cycle "
                            f"(asset '{self_id}' is an ancestor of '{parent_id}')"
                        )},
            )


# ---------------------------------------------------------------------------
# Asset endpoints
# ---------------------------------------------------------------------------
@router.get("/assets")
def list_assets(
    owner: Optional[str] = Query(default=None, max_length=_MAX_OWNER_LEN),
    kind: Optional[ASSET_KINDS] = Query(default=None),
    tag: Optional[str] = Query(default=None, max_length=_MAX_TAG_LEN),
    q: Optional[str] = Query(default=None, max_length=_MAX_TITLE_LEN),
    source_module: Optional[str] = Query(default=None, max_length=_MAX_SOURCE_MODULE_LEN),
    project_id: Optional[str] = Query(default=None, max_length=_MAX_PROJECT_ID_LEN),
    include_deleted: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    """分页资产列表: owner/kind/source_module/project 过滤 + q 统一搜索
    (标题或标签不区分大小写子串) + tag 精确搜索, 默认隐藏软删资产。"""
    store = _store_or_503()
    items, total = store.list_assets(
        owner=owner,
        kind=kind,
        tag=tag,
        q=q,
        source_module=source_module,
        project_id=project_id,
        include_deleted=include_deleted,
        limit=limit,
        offset=offset,
    )
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@router.post("/assets", status_code=201)
def create_asset(req: AssetCreate) -> dict[str, Any]:
    """创建资产; 语法校验(标签/文件引用/meta 尺寸)先于数据库闸门, 父版本
    的语义校验(存在/同类/未软删)在闸门之后用真实数据回答。"""
    _validate_meta_size(req.meta)
    tags = _validate_tags(req.tags)
    file_ref = _validate_file_ref(req.file_ref)
    source_module = _validate_source_module(req.source_module)
    project_id = _validate_project_id(req.project_id)
    parent_id = (
        str(_parse_uuid_or_400(req.parent_asset_id, "parent_asset"))
        if req.parent_asset_id is not None
        else None
    )
    store = _store_or_503()
    if parent_id is not None:
        _validate_parent_for_versioning(store, parent_id, req.kind)
    return store.create_asset(
        owner=req.owner, kind=req.kind, title=req.title,
        meta=req.meta, file_ref=file_ref, tags=tags,
        source_module=source_module,
        parent_asset_id=_uuid.UUID(parent_id) if parent_id else None,
        project_id=project_id,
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
    project_id = (
        _validate_project_id(req.project_id)
        if "project_id" in req.model_fields_set
        else None
    )
    file_ref_provided = "file_ref" in req.model_fields_set
    file_ref = _validate_file_ref(req.file_ref) if file_ref_provided else None
    parent_provided = "parent_asset_id" in req.model_fields_set
    parent_id: Optional[str] = None
    if parent_provided and req.parent_asset_id is not None:
        parent_id = str(_parse_uuid_or_400(req.parent_asset_id, "parent_asset"))
    store = _store_or_503()
    aid = str(_parse_uuid_or_400(asset_id, "asset"))
    if parent_provided and parent_id is not None:
        # 语义校验在闸门后: 父存在/同类/未软删/不成环(self_id=本资产)。
        # 当前资产的 kind 用于同类校验; 资产不存在时直接 404(与 update 一致)。
        # Semantic checks post-gate: parent exists / same kind / live / no
        # cycle (self_id = the asset being patched). The current asset's kind
        # feeds the same-kind check; a missing asset answers 404 (same as the
        # update path would).
        current = store.get_asset(aid)
        if current is None:
            raise HTTPException(status_code=404, detail=f"asset '{asset_id}' not found")
        _validate_parent_for_versioning(store, parent_id, current["kind"], self_id=aid)
    updated = store.update_asset(
        aid,
        title=req.title,
        meta=req.meta,
        # 仅当客户端显式给出 file_ref 字段时才改动它(None 即清除引用)。
        # Only touch file_ref when the client explicitly sent it (null clears).
        file_ref=file_ref,
        file_ref_provided=file_ref_provided,
        tags=req.tags,
        parent_asset_id=_uuid.UUID(parent_id) if parent_id else None,
        parent_asset_id_provided=parent_provided,
        project_id=project_id,
        project_id_provided="project_id" in req.model_fields_set,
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


@router.get("/assets/{asset_id}/versions")
def get_asset_versions(asset_id: str) -> dict[str, Any]:
    """版本链视图: 从任意成员出发返回整条链(根 → 最新, breadth-first)。

    EN: The chain is a provenance view — soft-deleted members stay listed
    with their ``deleted_at`` stamp, and each item carries ``chain_depth``
    (0 = root). ``root_id`` / ``latest_id`` are convenience pointers for
    deep-linking editors; ``count`` counts every member including
    soft-deleted ones. A branching chain (two children share a parent —
    allowed, no uniqueness constraint on parent_asset_id) lists every
    member; the breadth-first order makes sibling groups adjacent.

    ZH: 版本链是溯源视图 — 软删成员保留在链中并带 deleted_at 戳; 每项附
    chain_depth(0 = 根)。root_id / latest_id 便于编辑器 deep-link 定位;
    count 统计含软删在内的全部成员。分支链(parent_asset_id 无唯一约束,
    允许多子)会列出全部分支成员; breadth-first 排序让同层成员相邻。
    """
    store = _store_or_503()
    aid = str(_parse_uuid_or_400(asset_id, "asset"))
    chain = store.version_chain(aid)
    if chain is None:
        raise HTTPException(status_code=404, detail=f"asset '{asset_id}' not found")
    live_items = [item for item in chain if item["deleted_at"] is None]
    return {
        "root_id": chain[0]["id"] if chain else None,
        "latest_id": live_items[-1]["id"] if live_items else None,
        "count": len(chain),
        "items": chain,
    }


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
