"""Workspace API tests (V1.0 workflow N) — contract tier + real-PG integration tier.

EN: Two honestly separated tiers:
  A. Contract tier (no PostgreSQL): independent FastAPI app with the
     workspace router mounted (test_arrange.py pattern — main.py mounting is
     the integrator's one-liner, out of this workflow's file scope). With
     DATABASE_URL unset every endpoint must answer 503
     ``database_unavailable``; request validation (422/400) must run BEFORE
     the database gate. No mock store is injected anywhere — asserting the
     absence of a silent fallback is itself part of the contract.
  B. Real-PostgreSQL integration tier: requires a genuine PG server whose
     DSN arrives via WORKSPACE_TEST_DATABASE_URL (scripts/
     workspace_pg_test.sbatch boots a job-private instance and injects it,
     mirroring scripts/pg_verify.sbatch). Without that DSN these tests
     pytest.skip with the exact reason — they never substitute SQLite or an
     in-memory fake for PostgreSQL.

    Migration evidence-is-source: the store-tier session fixture applies the
    REAL backend/alembic/versions/0003_workspace_tables.py AND
    0005_workspace_asset_interop.py sources through a stub ``op`` (same
    pattern as scripts/verify_postgres.py), so tests exercise the shipped
    migration code rather than a copied DDL. Separate tests drive the full
    ``alembic upgrade head`` chain (0001→…→0005) on a scratch database, the
    schema.sql bootstrap path (0001 executes schema.sql; 0002…0005 must be
    no-ops there), and 0005's downgrade/upgrade round-trip.

    R5 (Agent Z) additions / R5 新增: kind 扩充(accompaniment/motion)、
    source_module、parent_asset_id 版本链、project_id、q 统一搜索
    (标题+标签, LIKE 元字符转义)、版本链端点、R5 列路径的软删保护、
    裸 SQL 删除父版本时 FK SET NULL 语义、0005 迁移幂等与降级往返、
    schema.sql 引导等价。

ZH: 两层严格分开:
  A. 契约层(无 PG): 独立 FastAPI app 挂载 workspace 路由(test_arrange.py
     模式 — main.py 挂载是集成者的一行改动, 不在本工作流文件范围内)。
     DATABASE_URL 未设置时所有端点必须 503 database_unavailable; 请求校验
     (422/400)必须先于数据库闸门。全程不注入任何 mock store — 断言"不存在
     静默回退"本身就是契约的一部分。
  B. 真实 PostgreSQL 集成层: 需要真 PG, DSN 由
     WORKSPACE_TEST_DATABASE_URL 注入(scripts/workspace_pg_test.sbatch 起
     作业私有的 PG 实例, 模式与 scripts/pg_verify.sbatch 一致)。没有该
     DSN 时这些测试 pytest.skip 并如实标注原因 — 绝不用 SQLite/内存实现
     冒充 PostgreSQL。

    迁移证据即源码: store 层的 session fixture 通过 stub ``op`` 执行真实的
    backend/alembic/versions/0003_workspace_tables.py 源码(与
    scripts/verify_postgres.py 同款模式), 测的是随仓库交付的迁移代码而非
    抄写副本。另有测试在临时库上跑完整 ``alembic upgrade head`` 链
    (0001→0002→0003)及 downgrade/upgrade 往返。
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import types
import uuid
from pathlib import Path
from typing import Optional

import pytest

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend.app.api import workspace as ws  # noqa: E402
from backend.app.api.workspace import connect_pg  # noqa: E402

ASSET_URL = "/api/v1/workspace/assets"
RECORD_URL = "/api/v1/workspace/practice-records"

# ---------------------------------------------------------------------------
# Tier A — contract tests (no PostgreSQL, no mock store)
# ---------------------------------------------------------------------------


@pytest.fixture()
def contract_client(monkeypatch):
    """无 PG 契约客户端: 清掉 DSN, 独立 app 挂载真实 router(零 mock)。"""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("WORKSPACE_TEST_DATABASE_URL", raising=False)
    app = FastAPI()
    app.include_router(ws.router, prefix="/api/v1")
    return TestClient(app)


def test_no_pg_every_endpoint_503_with_explicit_reason(contract_client):
    """无 DATABASE_URL → 全部端点 503 + 机读原因, 绝不静默回退。"""
    # GET 不带 body(httpx TestClient 的 get() 不收 json); POST 带合法 body —
    # 证明 503 是数据库闸门而非校验失败。
    # GET carries no body (httpx TestClient.get() takes no json); POST sends
    # valid bodies — proving the 503 comes from the DB gate, not validation.
    probes = [
        ("GET", ASSET_URL, None),
        ("POST", ASSET_URL, {"kind": "score", "title": "t"}),
        ("GET", RECORD_URL, None),
        ("POST", RECORD_URL, {"user": "u"}),
    ]
    for method, url, body in probes:
        if method == "GET":
            res = contract_client.get(url)
        else:
            res = contract_client.post(url, json=body)
        assert res.status_code == 503, f"{method} {url} -> {res.status_code}"
        detail = res.json()["detail"]
        assert detail["reason"] == "database_unavailable"
        assert "DATABASE_URL" in detail["hint"]
        # 503 响应里绝不能出现伪造的列表/对象结构(无 items 无 id)。
        # The 503 body must never contain a fabricated list/object payload.
        assert "items" not in json.dumps(res.json())


def test_invalid_kind_422_even_without_pg(contract_client):
    """kind 校验(pydantic)先于数据库闸门 — 无 PG 也必须 422 而非 503。"""
    res = contract_client.post(ASSET_URL, json={"kind": "bogus", "title": "t"})
    assert res.status_code == 422


def test_file_ref_absolute_and_traversal_400_before_db(contract_client):
    """写入侧路径安全先于 503 闸门: 绝对路径与 .. 穿越一律 400。"""
    for bad in ["/etc/passwd", "../../etc/passwd", "audio/../../escape.wav"]:
        res = contract_client.post(
            ASSET_URL, json={"kind": "score", "title": "t", "file_ref": bad}
        )
        assert res.status_code == 400, f"{bad} -> {res.status_code}"
        assert res.json()["detail"]


def test_relative_file_ref_passes_validation_then_503(contract_client):
    """合法相对引用应通过校验、只被数据库闸门拦下(400/422 都不算)。"""
    res = contract_client.post(
        ASSET_URL, json={"kind": "score", "title": "t", "file_ref": "audio/demo.wav"}
    )
    assert res.status_code == 503
    assert res.json()["detail"]["reason"] == "database_unavailable"


def test_tag_and_meta_validation(contract_client):
    """标签超长 → 400; meta 超过 256KB JSON → 400; 均不触库。"""
    res = contract_client.post(
        ASSET_URL,
        json={"kind": "score", "title": "t", "tags": ["x" * 65]},
    )
    assert res.status_code == 400
    res = contract_client.post(
        ASSET_URL,
        json={"kind": "score", "title": "t", "meta": {"blob": "y" * (256 * 1024 + 1)}},
    )
    assert res.status_code == 400


def test_update_null_file_ref_semantics_are_declared(contract_client):
    """PATCH 契约: model_fields_set 语义在模块文档中声明(此处锁定端点存在)。"""
    # 无 PG 下 PATCH 也必须 503(而不是 404/500)——端点在闸门后不提前崩。
    res = contract_client.patch(f"{ASSET_URL}/{uuid.uuid4()}", json={"title": "n"})
    assert res.status_code == 503


# ---------------------------------------------------------------------------
# R5 contract additions — 资产互通字段(pydantic/手写校验先于数据库闸门)
# ---------------------------------------------------------------------------
def test_contract_new_kinds_validate_then_503(contract_client):
    """R5 kind 扩充: accompaniment/motion 通过 pydantic 校验后被闸门 503 拦下;
    无关值仍 422 — 校验面与 DB CHECK 同步扩, 不许出现"API 收、DB 拒"的裂缝。"""
    for kind in ("accompaniment", "motion"):
        res = contract_client.post(ASSET_URL, json={"kind": kind, "title": "t"})
        assert res.status_code == 503, f"{kind} must pass validation, hit the DB gate"
        assert res.json()["detail"]["reason"] == "database_unavailable"
    res = contract_client.post(ASSET_URL, json={"kind": "bogus", "title": "t"})
    assert res.status_code == 422
    res = contract_client.get(ASSET_URL, params={"kind": "accompaniment"})
    assert res.status_code == 503, "kind filter accepts the new values too"


def test_contract_interop_field_validation_before_pg(contract_client):
    """互通字段语法校验先于闸门: 父指针非法 UUID → 400; 超长 source/project
    → 422; 合法组合通过校验 → 503(闸门)。"""
    res = contract_client.post(
        ASSET_URL, json={"kind": "score", "title": "t", "parent_asset_id": "not-a-uuid"}
    )
    assert res.status_code == 400
    assert "invalid parent_asset id" in json.dumps(res.json()["detail"])
    res = contract_client.post(
        ASSET_URL, json={"kind": "score", "title": "t", "source_module": "x" * 65}
    )
    assert res.status_code == 422
    res = contract_client.post(
        ASSET_URL, json={"kind": "score", "title": "t", "project_id": "p" * 129}
    )
    assert res.status_code == 422
    res = contract_client.post(
        ASSET_URL,
        json={
            "kind": "score", "title": "t",
            "source_module": "score_studio",
            "project_id": "proj-1",
            "parent_asset_id": str(uuid.uuid4()),
        },
    )
    assert res.status_code == 503, "a syntactically valid interop payload reaches the gate"
    assert res.json()["detail"]["reason"] == "database_unavailable"


def test_contract_versions_endpoint_503_without_pg(contract_client):
    """版本链端点在无 PG 时同样 503 + database_unavailable(不伪造空链)。"""
    res = contract_client.get(f"{ASSET_URL}/{uuid.uuid4()}/versions")
    assert res.status_code == 503
    detail = res.json()["detail"]
    assert detail["reason"] == "database_unavailable"
    # 伪造空链结构(items/count/root_id)绝不能出现在 503 响应里。
    # A fabricated chain shape (items/count/root_id) must never appear in 503.
    assert "items" not in json.dumps(res.json())


# ---------------------------------------------------------------------------
# Tier B — real PostgreSQL integration (honest skip without PG)
# ---------------------------------------------------------------------------
PG_DSN = os.environ.get("WORKSPACE_TEST_DATABASE_URL", "").strip()


def _pg_probe(dsn: str) -> tuple[bool, str]:
    """真连接探测: 不用 exists()/导入成功与否冒充"PG 可用"。"""
    if not dsn.startswith("postgres"):
        return False, "WORKSPACE_TEST_DATABASE_URL not set to a postgres DSN"
    try:
        with connect_pg(dsn) as conn, conn.cursor() as cur:
            cur.execute("SELECT 1")
            cur.fetchone()
        return True, ""
    except Exception as exc:  # 连接失败 → 如实上报类名与首行原因
        return False, f"{type(exc).__name__}: {exc}"


@pytest.fixture(scope="session")
def pg_dsn():
    ok, why = _pg_probe(PG_DSN)
    if not ok:
        pytest.skip(
            "workspace PG integration requires a real PostgreSQL "
            f"(scripts/workspace_pg_test.sbatch injects it); honestly skipped: {why}"
        )
    return PG_DSN


def _apply_0003_migration_source(dsn: str) -> list[str]:
    """Evidence-is-source: execute the shipped 0003 migration module's SQL.

    与 verify_postgres.py 同款 stub-op 模式: 加载真实迁移文件, 捕获其 SQL
    并逐条执行 — 测试对象是随仓库交付的迁移源码, 不是抄写副本。
    """
    mig_path = REPO / "backend" / "alembic" / "versions" / "0003_workspace_tables.py"
    spec = importlib.util.spec_from_file_location("mig0003_under_test", mig_path)
    assert spec is not None and spec.loader is not None
    mig = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mig)

    real_alembic = sys.modules.get("alembic")
    stub = types.ModuleType("alembic")
    executed: list[str] = []

    class _StubOp:
        def execute(self, sql: str) -> None:
            executed.append(sql)

    stub.op = _StubOp()
    sys.modules["alembic"] = stub
    try:
        mig.upgrade()
    finally:
        if real_alembic is not None:
            sys.modules["alembic"] = real_alembic
        else:
            sys.modules.pop("alembic", None)

    assert executed, "0003 migration emitted no SQL"
    with connect_pg(dsn) as conn, conn.cursor() as cur:
        for sql in executed:
            cur.execute(sql)
        conn.commit()
    return executed


def _load_migration_module(filename: str, module_name: str):
    """加载真实迁移文件为模块(evidence-is-source 的公共装载步骤)。"""
    mig_path = REPO / "backend" / "alembic" / "versions" / filename
    spec = importlib.util.spec_from_file_location(module_name, mig_path)
    assert spec is not None and spec.loader is not None
    mig = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mig)
    return mig


def _apply_0005_migration_source(dsn: str) -> list[str]:
    """Evidence-is-source: 在真实 PG 上执行随仓库交付的 0005 迁移源码。

    EN: 0005 differs from 0003 in that it runs through ``op.get_bind()`` with
    ``sa.text`` statements — the stub ``op`` therefore hands back a REAL
    SQLAlchemy connection (driver selected to match connect_pg's preference:
    psycopg v3 when importable, else the default psycopg2 dialect). Executed
    statements are counted, the transaction is committed once at the end —
    exactly what alembic's env.py would do around a real migration.

    ZH: 0005 与 0003 的差异在于经 ``op.get_bind()`` 执行 ``sa.text`` 语句 —
    stub ``op`` 因此回传真实 SQLAlchemy 连接(驱动选择与 connect_pg 的偏好
    一致: 可导入 psycopg v3 则用 +psycopg, 否则默认 psycopg2 方言)。执行的
    语句逐条计数, 事务在结束时统一提交 — 与 alembic env.py 包裹真实迁移的
    行为一致。
    """
    import sqlalchemy as sa_mod

    mig = _load_migration_module("0005_workspace_asset_interop.py", "mig0005_under_test")

    try:
        import psycopg  # noqa: F401  # psycopg v3 available → use its dialect

        url = dsn.replace("postgresql://", "postgresql+psycopg://", 1)
    except ImportError:
        url = dsn  # 默认 psycopg2 方言 / default psycopg2 dialect
    engine = sa_mod.create_engine(url)
    conn = engine.connect()

    real_alembic = sys.modules.get("alembic")
    stub = types.ModuleType("alembic")
    executed: list[str] = []

    class _StubOp:
        def get_bind(self):
            return conn

    real_execute = conn.execute

    def _counting_execute(stmt, *args, **kwargs):
        executed.append(str(stmt))
        return real_execute(stmt, *args, **kwargs)

    conn.execute = _counting_execute  # type: ignore[method-assign]
    stub.op = _StubOp()
    sys.modules["alembic"] = stub
    try:
        mig.upgrade()
        conn.commit()
    finally:
        if real_alembic is not None:
            sys.modules["alembic"] = real_alembic
        else:
            sys.modules.pop("alembic", None)
        conn.close()
        engine.dispose()

    assert executed, "0005 migration emitted no SQL"
    return executed


def _run_0005_downgrade_source(dsn: str) -> None:
    """同款 stub-op 模式执行 0005.downgrade()(降级往返测试用)。"""
    import sqlalchemy as sa_mod

    mig = _load_migration_module("0005_workspace_asset_interop.py", "mig0005_down_under_test")
    try:
        import psycopg  # noqa: F401

        url = dsn.replace("postgresql://", "postgresql+psycopg://", 1)
    except ImportError:
        url = dsn
    engine = sa_mod.create_engine(url)
    conn = engine.connect()
    real_alembic = sys.modules.get("alembic")
    stub = types.ModuleType("alembic")

    class _StubOp:
        def get_bind(self):
            return conn

    stub.op = _StubOp()
    sys.modules["alembic"] = stub
    try:
        mig.downgrade()
        conn.commit()
    finally:
        if real_alembic is not None:
            sys.modules["alembic"] = real_alembic
        else:
            sys.modules.pop("alembic", None)
        conn.close()
        engine.dispose()


@pytest.fixture(scope="session")
def ws_pg(pg_dsn):
    # R5: 工作区表先按 0003 建立, 再由 0005 扩展(kind 七类/新列/FK/索引)。
    # 0005 之后的 schema 才与当前 API 的 SELECT 列集(_ASSET_COLS)匹配。
    # R5: the workspace tables come from 0003 and are extended by 0005 (seven
    # kinds / new columns / FK / indexes). Only the post-0005 schema matches
    # the API's current SELECT column list (_ASSET_COLS).
    _apply_0003_migration_source(pg_dsn)
    _apply_0005_migration_source(pg_dsn)
    return pg_dsn


@pytest.fixture()
def store(ws_pg):
    return ws.WorkspaceStore(ws_pg)


@pytest.fixture()
def owner_id():
    # 每测试唯一 owner → 在共享开发库上重跑也不串数据。
    # Unique owner per test → reruns against a shared dev DB never collide.
    return f"ws-test-{uuid.uuid4().hex[:10]}"


@pytest.fixture()
def pg_client(monkeypatch, ws_pg):
    """真实 PG 后端的端点级客户端(DATABASE_URL 注入)。"""
    monkeypatch.setenv("DATABASE_URL", ws_pg)
    app = FastAPI()
    app.include_router(ws.router, prefix="/api/v1")
    return TestClient(app)


def test_pg_asset_crud_lifecycle(store, owner_id):
    """真实 PG: 创建→读→列表(kind 过滤)→更新(标签替换)→tag 搜索→硬删。"""
    created = store.create_asset(
        owner=owner_id, kind="analysis", title="Sonata take 1",
        meta={"tempo": 92}, file_ref="analyses/a.json",
        tags=["sonata", "take1"],
    )
    aid = created["id"]
    assert created["owner"] == owner_id and created["kind"] == "analysis"
    assert sorted(created["tags"]) == ["sonata", "take1"]
    assert created["meta"] == {"tempo": 92}
    assert created["deleted_at"] is None
    assert created["created_at"] and created["updated_at"]

    got = store.get_asset(aid)
    assert got is not None and got["title"] == "Sonata take 1"

    items, total = store.list_assets(owner=owner_id, kind="analysis")
    assert total == 1 and items[0]["id"] == aid
    _items, total_score = store.list_assets(owner=owner_id, kind="score")
    assert total_score == 0

    updated = store.update_asset(aid, title="Sonata take 1 (rev)", tags=["take2"])
    assert updated is not None
    assert updated["title"] == "Sonata take 1 (rev)"
    assert updated["tags"] == ["take2"], "tags must be replace-all semantics"
    assert updated["meta"] == {"tempo": 92}, "meta untouched when absent"

    hits, total_hits = store.list_assets(owner=owner_id, tag="take2")
    assert total_hits == 1 and hits[0]["id"] == aid
    misses, total_miss = store.list_assets(owner=owner_id, tag="sonata")
    assert total_miss == 0, "replaced tag must no longer match"

    mode, view = store.delete_asset(aid)
    assert mode == "hard", "unreferenced asset must hard-delete"
    assert view["id"] == aid
    assert store.get_asset(aid) is None


def test_pg_soft_delete_when_referenced(store, owner_id):
    """删除保护: 被练习记录引用 → 软删; 解除引用(新资产) → 硬删。"""
    a = store.create_asset(owner=owner_id, kind="analysis", title="A", meta={}, file_ref=None, tags=[])
    rec = store.create_practice_record(user=owner_id, session_meta={}, analysis_ref=a["id"])
    mode, view = store.delete_asset(a["id"])
    assert mode == "soft" and view["deleted_at"] is not None
    # store 层仍可见(带 deleted_at), 由端点层决定 410。
    still = store.get_asset(a["id"])
    assert still is not None and still["deleted_at"] is not None

    # 引用解除后, 新资产应可硬删(软删状态本身不回滚, 故用全新资产验证)。
    b = store.create_asset(owner=owner_id, kind="analysis", title="B", meta={}, file_ref=None, tags=[])
    assert store.delete_practice_record(rec["id"]) is True
    mode2, _ = store.delete_asset(b["id"])
    assert mode2 == "hard"


def test_pg_endpoint_soft_delete_410_and_include_deleted(pg_client, owner_id):
    """端点契约: 软删 → DELETE 报 soft; GET 410; 列表默认隐藏, 显式包含可见。"""
    res = pg_client.post(
        ASSET_URL,
        json={"owner": owner_id, "kind": "analysis", "title": "protected"},
    )
    assert res.status_code == 201
    aid = res.json()["id"]

    rec = pg_client.post(
        RECORD_URL,
        json={"user": owner_id, "session_meta": {"piece": "sonata"}, "analysis_ref": aid},
    )
    assert rec.status_code == 201
    rid = rec.json()["id"]
    assert rec.json()["user"] == owner_id

    dele = pg_client.delete(f"{ASSET_URL}/{aid}")
    assert dele.status_code == 200
    body = dele.json()
    assert body["mode"] == "soft" and body["deleted"] is True
    assert "reason" in body and body["deleted_at"]

    gone = pg_client.get(f"{ASSET_URL}/{aid}")
    assert gone.status_code == 410
    assert gone.json()["detail"]["reason"] == "asset_soft_deleted"

    listed = pg_client.get(ASSET_URL, params={"owner": owner_id})
    assert listed.status_code == 200
    assert listed.json()["total"] == 0, "soft-deleted assets hidden by default"

    incl = pg_client.get(ASSET_URL, params={"owner": owner_id, "include_deleted": "true"})
    assert incl.status_code == 200
    assert incl.json()["total"] == 1
    assert incl.json()["items"][0]["deleted_at"] is not None

    # 解除引用后, 未经软删的资产可硬删并 404。
    assert pg_client.delete(f"{RECORD_URL}/{rid}").status_code == 200
    fresh = pg_client.post(
        ASSET_URL, json={"owner": owner_id, "kind": "score", "title": "plain"}
    )
    assert fresh.status_code == 201
    d2 = pg_client.delete(f"{ASSET_URL}/{fresh.json()['id']}")
    assert d2.status_code == 200 and d2.json()["mode"] == "hard"
    assert pg_client.get(f"{ASSET_URL}/{fresh.json()['id']}").status_code == 404


def test_pg_pagination_and_kind_filter(pg_client, owner_id):
    """分页(limit/offset/total)与 kind 过滤在真实 PG 上的行为。"""
    kinds = ["score", "recording", "generation", "analysis", "practice"]
    for i, kind in enumerate(kinds):
        r = pg_client.post(
            ASSET_URL,
            json={"owner": owner_id, "kind": kind, "title": f"asset {i}"},
        )
        assert r.status_code == 201

    page1 = pg_client.get(ASSET_URL, params={"owner": owner_id, "limit": 2, "offset": 0})
    assert page1.status_code == 200
    p1 = page1.json()
    assert p1["total"] == 5 and len(p1["items"]) == 2 and p1["limit"] == 2
    page2 = pg_client.get(ASSET_URL, params={"owner": owner_id, "limit": 2, "offset": 2})
    ids1 = {i["id"] for i in p1["items"]}
    ids2 = {i["id"] for i in page2.json()["items"]}
    assert not (ids1 & ids2), "offset pages must not overlap"

    only = pg_client.get(ASSET_URL, params={"owner": owner_id, "kind": "generation"})
    assert only.json()["total"] == 1
    assert only.json()["items"][0]["kind"] == "generation"


def test_pg_practice_records_lifecycle(pg_client, owner_id):
    """练习记录: 创建/按 user 过滤/读取/404/删除。"""
    r1 = pg_client.post(
        RECORD_URL,
        json={"user": owner_id, "session_meta": {"day": 1}, "analysis_ref": None},
    )
    r2 = pg_client.post(
        RECORD_URL, json={"user": f"other-{uuid.uuid4().hex[:6]}", "session_meta": {}}
    )
    assert r1.status_code == 201 and r2.status_code == 201
    rid = r1.json()["id"]

    got = pg_client.get(f"{RECORD_URL}/{rid}")
    assert got.status_code == 200
    assert got.json()["session_meta"] == {"day": 1}
    assert got.json()["analysis_ref"] is None

    mine = pg_client.get(RECORD_URL, params={"user": owner_id})
    assert mine.json()["total"] == 1 and mine.json()["items"][0]["id"] == rid

    assert pg_client.get(f"{RECORD_URL}/{uuid.uuid4()}").status_code == 404
    assert pg_client.get(f"{RECORD_URL}/not-a-uuid").status_code == 400
    assert pg_client.delete(f"{RECORD_URL}/{rid}").status_code == 200
    assert pg_client.get(f"{RECORD_URL}/{rid}").status_code == 404


def test_pg_file_serve_controlled_dir(pg_client, monkeypatch, tmp_path, owner_id):
    """读取侧受控目录: 200 命中 / 403 越界 / 410 缺盘 / 409 无引用 / 400 写侧拒绝。"""
    from backend.app import config

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setenv("VIOLINSENSE_DATA_DIR", str(tmp_path))
    target = tmp_path / "analyses" / "demo.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({"ok": True}), encoding="utf-8")

    res = pg_client.post(
        ASSET_URL,
        json={"owner": owner_id, "kind": "analysis", "title": "f",
              "file_ref": "analyses/demo.json"},
    )
    assert res.status_code == 201
    aid = res.json()["id"]
    assert res.json()["file_ref"] == "analyses/demo.json"

    served = pg_client.get(f"{ASSET_URL}/{aid}/file")
    assert served.status_code == 200
    assert served.content == target.read_bytes()

    # 写侧: 穿越引用直接 400(不落库)。
    bad = pg_client.post(
        ASSET_URL,
        json={"owner": owner_id, "kind": "score", "title": "bad",
              "file_ref": "../outside.txt"},
    )
    assert bad.status_code == 400

    # 读侧: 直插越界引用 → 403(复检必须独立于写侧校验存在)。
    escaped = ws.WorkspaceStore(os.environ["DATABASE_URL"]).create_asset(
        owner=owner_id, kind="score", title="escaped",
        meta={}, file_ref="../escape.txt", tags=[],
    )
    assert pg_client.get(f"{ASSET_URL}/{escaped['id']}/file").status_code == 403

    ghost = pg_client.post(
        ASSET_URL,
        json={"owner": owner_id, "kind": "analysis", "title": "ghost",
              "file_ref": "analyses/ghost.json"},
    )
    assert pg_client.get(f"{ASSET_URL}/{ghost.json()['id']}/file").status_code == 410

    nofile = pg_client.post(
        ASSET_URL, json={"owner": owner_id, "kind": "score", "title": "nofile"}
    )
    assert pg_client.get(f"{ASSET_URL}/{nofile.json()['id']}/file").status_code == 409


def test_pg_alembic_upgrade_head_chain(pg_dsn, monkeypatch):
    """完整迁移链 0001→0002→0003 于全新临时库, 含 downgrade 往返与二次升级。"""
    from alembic import command
    from alembic.config import Config

    scratch = f"vs_ws_mig_{uuid.uuid4().hex[:12]}"
    base = pg_dsn.rsplit("/", 1)[0]
    with connect_pg(pg_dsn) as conn:
        conn.autocommit = True
        with conn.cursor() as cur:
            cur.execute(f'CREATE DATABASE "{scratch}"')
    mig_dsn = f"{base}/{scratch}"
    try:
        monkeypatch.setenv("DATABASE_URL", mig_dsn)
        cfg = Config(str(REPO / "backend" / "alembic.ini"))
        cfg.set_main_option("script_location", str(REPO / "backend" / "alembic"))

        command.upgrade(cfg, "head")
        with connect_pg(mig_dsn) as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'public'"
            )
            tables = {row[0] for row in cur.fetchall()}
        for required in (
            "workspace_assets", "practice_records", "asset_tags",
            "inference_jobs", "scores", "users",
        ):
            assert required in tables, f"missing table after upgrade head: {required}"

        # 二次 upgrade head 无害(alembic 版本表幂等)。
        command.upgrade(cfg, "head")

        # downgrade 至 0002: 工作区三表消失, 既有对象保留。
        command.downgrade(cfg, "0002_lease_ownership")
        with connect_pg(mig_dsn) as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'public'"
            )
            after_down = {row[0] for row in cur.fetchall()}
        assert not after_down & {"workspace_assets", "practice_records", "asset_tags"}
        assert "inference_jobs" in after_down

        # 再次升级恢复(往返一致性)。
        command.upgrade(cfg, "head")
        with connect_pg(mig_dsn) as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) FROM information_schema.tables "
                "WHERE table_name = 'workspace_assets'"
            )
            assert cur.fetchone()[0] == 1
    finally:
        with connect_pg(pg_dsn) as conn:
            conn.autocommit = True
            with conn.cursor() as cur:
                try:
                    cur.execute(f'DROP DATABASE IF EXISTS "{scratch}" WITH (FORCE)')
                except Exception:
                    cur.execute(f'DROP DATABASE IF EXISTS "{scratch}"')


# ---------------------------------------------------------------------------
# R5 asset interop (Agent Z) — kind 扩充 / 来源模块 / 项目归属 / 统一搜索
# ---------------------------------------------------------------------------
def test_pg_new_kinds_accepted_end_to_end(pg_client, owner_id):
    """迁移 0005 的 CHECK 扩充实证: accompaniment/motion 在真实 PG 上
    可写、可读、可按 kind 过滤 — DB 约束与 API Literal 同步扩。"""
    for kind in ("accompaniment", "motion"):
        r = pg_client.post(
            ASSET_URL, json={"owner": owner_id, "kind": kind, "title": f"{kind} demo"}
        )
        assert r.status_code == 201, f"{kind} must be accepted by the 0005 CHECK"
        body = r.json()
        assert body["kind"] == kind
        assert body["source_module"] == "workspace", "default source_module is workspace"
    got = pg_client.get(ASSET_URL, params={"owner": owner_id, "kind": "motion"})
    assert got.json()["total"] == 1 and got.json()["items"][0]["kind"] == "motion"
    got2 = pg_client.get(ASSET_URL, params={"owner": owner_id, "kind": "accompaniment"})
    assert got2.json()["total"] == 1 and got2.json()["items"][0]["kind"] == "accompaniment"


def test_pg_source_module_default_normalize_and_filter(pg_client, owner_id):
    """source_module: 缺省 workspace; 写入侧规范化为小写 slug; 过滤为精确
    匹配(查询参数不做二次规范化)。"""
    r1 = pg_client.post(
        ASSET_URL,
        json={"owner": owner_id, "kind": "score", "title": "from score studio",
              "source_module": "  Score_Studio "},
    )
    assert r1.status_code == 201
    assert r1.json()["source_module"] == "score_studio", "slug is stripped + lowercased"
    r2 = pg_client.post(
        ASSET_URL,
        json={"owner": owner_id, "kind": "practice", "title": "academy record",
              "source_module": "academy"},
    )
    assert r2.status_code == 201
    only = pg_client.get(ASSET_URL, params={"owner": owner_id, "source_module": "score_studio"})
    assert only.json()["total"] == 1
    assert only.json()["items"][0]["source_module"] == "score_studio"
    none = pg_client.get(ASSET_URL, params={"owner": owner_id, "source_module": "maestro"})
    assert none.json()["total"] == 0
    exact_only = pg_client.get(ASSET_URL, params={"owner": owner_id, "source_module": "SCORE_STUDIO"})
    assert exact_only.json()["total"] == 0, "filter matches exactly; normalization is write-time"


def test_pg_project_id_persist_filter_and_patch_clear(pg_client, owner_id):
    """project_id: 写入(strip)/过滤(精确)/PATCH 显式 null 清除/未提供不动。"""
    r = pg_client.post(
        ASSET_URL,
        json={"owner": owner_id, "kind": "score", "title": "in project",
              "project_id": " proj-42 "},
    )
    assert r.status_code == 201
    aid = r.json()["id"]
    assert r.json()["project_id"] == "proj-42", "stripped on write"
    hit = pg_client.get(ASSET_URL, params={"owner": owner_id, "project_id": "proj-42"})
    assert hit.json()["total"] == 1 and hit.json()["items"][0]["id"] == aid
    miss = pg_client.get(ASSET_URL, params={"owner": owner_id, "project_id": "proj-43"})
    assert miss.json()["total"] == 0
    unassigned = pg_client.post(
        ASSET_URL, json={"owner": owner_id, "kind": "score", "title": "no project"}
    )
    assert unassigned.json()["project_id"] is None
    # PATCH 显式 null → 清除; 之后按旧值过滤为空。
    # PATCH with explicit null → clears; filtering by the old value yields none.
    cleared = pg_client.patch(f"{ASSET_URL}/{aid}", json={"project_id": None})
    assert cleared.status_code == 200 and cleared.json()["project_id"] is None
    still = pg_client.get(ASSET_URL, params={"owner": owner_id, "project_id": "proj-42"})
    assert still.json()["total"] == 0


def test_pg_title_search_substring_case_and_like_escape(pg_client, owner_id):
    """q 统一搜索: 标题不区分大小写子串; LIKE 元字符(% _)必须被转义为纯
    字面量 — decoy 资产让"转义失效"必然多命中, 断言不是空转。"""
    pg_client.post(ASSET_URL, json={"owner": owner_id, "kind": "score", "title": "Sonata Appassionata"})
    pg_client.post(ASSET_URL, json={"owner": owner_id, "kind": "recording", "title": "warmup take 100%"})
    # decoy: 含 "100" 但不含 "100%" — 转义失效时 %100%% 会把它也捞进来。
    # decoy: contains "100" but not "100%" — a broken escape turns the query
    # into a wildcard and this row would wrongly match.
    pg_client.post(ASSET_URL, json={"owner": owner_id, "kind": "recording", "title": "counted to 100 today"})
    pg_client.post(ASSET_URL, json={"owner": owner_id, "kind": "score", "title": "a_b_c literal"})
    # decoy: "bzc" 含 b?c 模式 — 下划线未转义时 q="b_c" 会误中。
    # decoy: "bzc" satisfies the b?c wildcard — an unescaped q="b_c" would hit it.
    pg_client.post(ASSET_URL, json={"owner": owner_id, "kind": "score", "title": "bzc decoy"})

    hit = pg_client.get(ASSET_URL, params={"owner": owner_id, "q": "appass"})
    assert hit.json()["total"] == 1 and hit.json()["items"][0]["kind"] == "score"
    upper = pg_client.get(ASSET_URL, params={"owner": owner_id, "q": "SONATA APPASSIONATA"})
    assert upper.json()["total"] == 1, "case-insensitive substring"
    pct = pg_client.get(ASSET_URL, params={"owner": owner_id, "q": "100%"})
    assert pct.json()["total"] == 1 and pct.json()["items"][0]["title"] == "warmup take 100%"
    underscore = pg_client.get(ASSET_URL, params={"owner": owner_id, "q": "b_c"})
    assert underscore.json()["total"] == 1
    assert underscore.json()["items"][0]["title"] == "a_b_c literal"
    none = pg_client.get(ASSET_URL, params={"owner": owner_id, "q": "no-such-title-xyz"})
    assert none.json()["total"] == 0


def test_pg_unified_q_matches_tags_and_tag_param_still_exact(pg_client, owner_id):
    """q 同时搜标签(与本地模式 title/tags 双匹配语义对齐); 旧 tag 参数的
    精确匹配语义保持不变(向后兼容)。"""
    pg_client.post(
        ASSET_URL,
        json={"owner": owner_id, "kind": "score", "title": "Untitled sketch", "tags": ["kreutzer"]},
    )
    hit = pg_client.get(ASSET_URL, params={"owner": owner_id, "q": "kreut"})
    assert hit.json()["total"] == 1, "q reaches tags as a substring"
    exact = pg_client.get(ASSET_URL, params={"owner": owner_id, "tag": "kreutzer"})
    assert exact.json()["total"] == 1, "legacy tag param stays exact-match"
    partial_tag = pg_client.get(ASSET_URL, params={"owner": owner_id, "tag": "kreut"})
    assert partial_tag.json()["total"] == 0, "tag param must NOT degrade to substring"


def test_pg_store_level_combined_filters(store, owner_id):
    """store 层组合过滤(q + source_module + project_id)按 AND 组合。"""
    a = store.create_asset(
        owner=owner_id, kind="score", title="Solo Sonata", meta={}, file_ref=None,
        tags=["s1"], source_module="score_studio", project_id="projA",
    )
    b = store.create_asset(
        owner=owner_id, kind="motion", title="Motion capture", meta={}, file_ref=None,
        tags=["m1"], source_module="motion", project_id="projB",
    )
    items, total = store.list_assets(owner=owner_id, q="sonata", source_module="score_studio")
    assert total == 1 and items[0]["id"] == a["id"]
    items, total = store.list_assets(owner=owner_id, project_id="projB")
    assert total == 1 and items[0]["id"] == b["id"]
    _items, total = store.list_assets(owner=owner_id, q="sonata", source_module="motion")
    assert total == 0, "filters combine with AND"


# ---------------------------------------------------------------------------
# R5 — 版本链 / parent_asset_id
# ---------------------------------------------------------------------------
def _mk_versioned_chain(pg_client, owner_id, depth=3):
    """构造 v1→v2→… 的线性版本链, 返回按序的资产 dict 列表。"""
    chain = []
    parent_id = None
    for i in range(1, depth + 1):
        payload = {"owner": owner_id, "kind": "score", "title": f"Kreutzer v{i}"}
        if parent_id:
            payload["parent_asset_id"] = parent_id
        r = pg_client.post(ASSET_URL, json=payload)
        assert r.status_code == 201
        body = r.json()
        if parent_id:
            assert body["parent_asset_id"] == parent_id
        chain.append(body)
        parent_id = body["id"]
    return chain


def test_pg_version_chain_walk_from_any_member(pg_client, owner_id):
    """版本链: 逐版创建; 从叶子/中间/根任一成员出发都取到整条链
    (root→leaf, chain_depth 0..n-1), root/latest 指针正确。"""
    v1, v2, v3 = _mk_versioned_chain(pg_client, owner_id, depth=3)
    res = pg_client.get(f"{ASSET_URL}/{v3['id']}/versions")
    assert res.status_code == 200
    body = res.json()
    assert body["count"] == 3
    assert body["root_id"] == v1["id"] and body["latest_id"] == v3["id"]
    assert [i["id"] for i in body["items"]] == [v1["id"], v2["id"], v3["id"]]
    assert [i["chain_depth"] for i in body["items"]] == [0, 1, 2]
    mid = pg_client.get(f"{ASSET_URL}/{v2['id']}/versions").json()
    assert mid["count"] == 3 and mid["items"][0]["id"] == v1["id"]
    top = pg_client.get(f"{ASSET_URL}/{v1['id']}/versions").json()
    assert top["count"] == 3 and top["latest_id"] == v3["id"]


def test_pg_version_chain_branch_lists_all_members(pg_client, owner_id):
    """分支链(两子同父, parent 无唯一约束)全成员可见, breadth-first 同层
    相邻 — 不因分支丢成员, 也不虚构线性顺序。"""
    root = pg_client.post(
        ASSET_URL, json={"owner": owner_id, "kind": "score", "title": "root"}
    ).json()
    b1 = pg_client.post(
        ASSET_URL,
        json={"owner": owner_id, "kind": "score", "title": "branch A",
              "parent_asset_id": root["id"]},
    ).json()
    b2 = pg_client.post(
        ASSET_URL,
        json={"owner": owner_id, "kind": "score", "title": "branch B",
              "parent_asset_id": root["id"]},
    ).json()
    body = pg_client.get(f"{ASSET_URL}/{b2['id']}/versions").json()
    assert body["count"] == 3 and body["root_id"] == root["id"]
    depths = [i["chain_depth"] for i in body["items"]]
    assert depths == [0, 1, 1], "breadth-first: same-depth siblings adjacent"
    assert {i["id"] for i in body["items"]} == {root["id"], b1["id"], b2["id"]}


def test_pg_parent_validation_semantics(pg_client, owner_id):
    """父指针语义校验(闸门后): 不存在→400 parent_asset_not_found; 软删→
    400 parent_asset_soft_deleted; 跨类→400 parent_kind_mismatch;
    非法 UUID → 400(闸门前)。"""
    res = pg_client.post(
        ASSET_URL,
        json={"owner": owner_id, "kind": "score", "title": "orphan",
              "parent_asset_id": str(uuid.uuid4())},
    )
    assert res.status_code == 400
    assert res.json()["detail"]["reason"] == "parent_asset_not_found"

    parent = pg_client.post(
        ASSET_URL, json={"owner": owner_id, "kind": "analysis", "title": "P"}
    ).json()
    rec = pg_client.post(
        RECORD_URL, json={"user": owner_id, "session_meta": {}, "analysis_ref": parent["id"]}
    ).json()
    assert pg_client.delete(f"{ASSET_URL}/{parent['id']}").json()["mode"] == "soft"
    res2 = pg_client.post(
        ASSET_URL,
        json={"owner": owner_id, "kind": "analysis", "title": "child of soft-deleted",
              "parent_asset_id": parent["id"]},
    )
    assert res2.status_code == 400
    assert res2.json()["detail"]["reason"] == "parent_asset_soft_deleted"

    live_other_kind = pg_client.post(
        ASSET_URL, json={"owner": owner_id, "kind": "analysis", "title": "A-live"}
    ).json()
    res3 = pg_client.post(
        ASSET_URL,
        json={"owner": owner_id, "kind": "recording", "title": "cross-kind child",
              "parent_asset_id": live_other_kind["id"]},
    )
    assert res3.status_code == 400
    assert res3.json()["detail"]["reason"] == "parent_kind_mismatch"

    res4 = pg_client.post(
        ASSET_URL,
        json={"owner": owner_id, "kind": "score", "title": "bad uuid",
              "parent_asset_id": "definitely-not-a-uuid"},
    )
    assert res4.status_code == 400
    assert "invalid parent_asset id" in json.dumps(res4.json()["detail"])

    # 清理 + 语义锁定(集成侧终验裁定, 恢复原契约): 软删是引用保护机制而非
    # 终身判决 — 解除引用后再删, 复查通过即升级硬删(动态复查); 引用仍在
    # 时幂等 soft。硬删可能性另以无引用全新资产反证。
    # Cleanup + locked semantics (integration-side final-acceptance ruling,
    # restoring the original contract): soft delete is a reference-protection
    # mechanism — after unreferencing, a repeated delete re-checks and
    # upgrades to hard (dynamic re-check); while referenced it stays
    # idempotently soft. Hard-deletability is additionally proven with a
    # fresh unreferenced asset.
    assert pg_client.delete(f"{RECORD_URL}/{rec['id']}").status_code == 200
    assert pg_client.delete(f"{ASSET_URL}/{parent['id']}").json()["mode"] == "hard"
    fresh = pg_client.post(
        ASSET_URL, json={"owner": owner_id, "kind": "analysis", "title": "fresh-unreferenced"}
    ).json()
    assert pg_client.delete(f"{ASSET_URL}/{fresh['id']}").json()["mode"] == "hard"


def test_pg_version_cycle_rejected_on_patch(pg_client, owner_id):
    """PATCH 成环防御: 把链中成员的 parent 指回其子孙 → 400 version_cycle;
    合法重挂(叶子改挂根, 形成分支)→ 200 且链形如实反映。"""
    v1, v2, v3 = _mk_versioned_chain(pg_client, owner_id, depth=3)
    res = pg_client.patch(
        f"{ASSET_URL}/{v2['id']}", json={"parent_asset_id": v3["id"]}
    )
    assert res.status_code == 400
    assert res.json()["detail"]["reason"] == "version_cycle"
    # 自指(parent = self)恒为环 → 400。
    # Self-parenting is always a cycle → 400.
    self_ref = pg_client.patch(
        f"{ASSET_URL}/{v2['id']}", json={"parent_asset_id": v2["id"]}
    )
    assert self_ref.status_code == 400
    assert self_ref.json()["detail"]["reason"] == "version_cycle"
    # 数据未被动过: 链仍是线性三条。
    # The chain is untouched: still a linear three-node chain.
    still = pg_client.get(f"{ASSET_URL}/{v3['id']}/versions").json()
    assert still["count"] == 3 and [i["id"] for i in still["items"]] == [v1["id"], v2["id"], v3["id"]]

    ok = pg_client.patch(
        f"{ASSET_URL}/{v3['id']}", json={"parent_asset_id": v1["id"]}
    )
    assert ok.status_code == 200 and ok.json()["parent_asset_id"] == v1["id"]
    branched = pg_client.get(f"{ASSET_URL}/{v2['id']}/versions").json()
    assert branched["count"] == 3
    assert [i["chain_depth"] for i in branched["items"]] == [0, 1, 1]

    # 显式置 null → 脱链成根(允许的修复路径)。
    # Explicit null → detach from the chain (an allowed repair path).
    detached = pg_client.patch(
        f"{ASSET_URL}/{v3['id']}", json={"parent_asset_id": None}
    )
    assert detached.status_code == 200 and detached.json()["parent_asset_id"] is None
    lone = pg_client.get(f"{ASSET_URL}/{v3['id']}/versions").json()
    assert lone["count"] == 1 and lone["root_id"] == v3["id"]


def test_pg_soft_delete_protects_version_parents(pg_client, owner_id):
    """删除保护(R5 列路径): 有存活子版本的版本(无论根还是中间层)软删;
    叶子版本硬删; 已软删者幂等保持 soft。"""
    v1, v2, v3 = _mk_versioned_chain(pg_client, owner_id, depth=3)
    # 根 v1 被存活子版本 v2 引用 → 软删。
    # Root v1 is referenced by live child v2 → soft delete.
    dele = pg_client.delete(f"{ASSET_URL}/{v1['id']}")
    assert dele.status_code == 200 and dele.json()["mode"] == "soft"
    assert "referenced" in dele.json()["reason"]
    # 中间层 v2 也被 v3 引用 → 同样软删(保护不看深度)。
    # Middle-layer v2 is referenced by v3 → soft too (protection ignores depth).
    assert pg_client.delete(f"{ASSET_URL}/{v2['id']}").json()["mode"] == "soft"
    # 叶子 v3 无引用 → 硬删。
    # Leaf v3 has no references → hard delete.
    assert pg_client.delete(f"{ASSET_URL}/{v3['id']}").json()["mode"] == "hard"
    assert pg_client.get(f"{ASSET_URL}/{v3['id']}").status_code == 404
    # 动态复查(集成侧终验裁定, 恢复原契约): v3 硬删后 v2 不再被引用 →
    # 升级硬删; v2 消失后 v1 亦然 — 软删态是引用保护的实现细节, 过期版本
    # 树可清理。与 0005 迁移的 FK ON DELETE SET NULL 语义自洽(硬删仅在
    # 无引用时发生, 不产生孤儿断链)。
    # Dynamic re-check (integration-side final-acceptance ruling, restoring
    # the original contract): after v3 is hard-deleted, v2 is unreferenced →
    # upgrade to hard; then v1 likewise. Soft-delete state is an
    # implementation detail of reference protection — stale version trees
    # can be cleaned up. Consistent with migration 0005's FK ON DELETE SET
    # NULL semantics (hard delete happens only when unreferenced, so no
    # orphaned broken chains).
    assert pg_client.delete(f"{ASSET_URL}/{v2['id']}").json()["mode"] == "hard"
    assert pg_client.delete(f"{ASSET_URL}/{v1['id']}").json()["mode"] == "hard"
    # 硬删可能性用无引用的全新资产反证(与既有用例同款模式)。
    # Hard-deletability is proven with a fresh unreferenced asset (same
    # pattern as the pre-existing tests).
    fresh = pg_client.post(
        ASSET_URL, json={"owner": owner_id, "kind": "score", "title": "fresh-leaf"}
    ).json()
    assert pg_client.delete(f"{ASSET_URL}/{fresh['id']}").json()["mode"] == "hard"


def test_pg_legacy_meta_parent_reference_still_protects(store, owner_id):
    """向后兼容: 旧客户端经 meta_json.parent_asset_id 建立的引用仍触发软删
    保护; 指向不存在 id 的悬空引用不阻止硬删。"""
    a = store.create_asset(owner=owner_id, kind="analysis", title="legacy parent",
                           meta={}, file_ref=None, tags=[])
    _child = store.create_asset(owner=owner_id, kind="analysis", title="legacy child",
                                meta={"parent_asset_id": a["id"]}, file_ref=None, tags=[])
    mode, _view = store.delete_asset(a["id"])
    assert mode == "soft", "legacy meta-based chains keep their soft-delete protection"
    dangling = store.create_asset(owner=owner_id, kind="analysis", title="dangling meta ref",
                                  meta={"parent_asset_id": str(uuid.uuid4())},
                                  file_ref=None, tags=[])
    mode_b, _ = store.delete_asset(dangling["id"])
    assert mode_b == "hard", "a meta reference to a nonexistent id is not a real reference"


def test_pg_parent_fk_set_null_on_raw_sql_delete(pg_client, ws_pg, owner_id):
    """DB 级语义(纵深防御): 绕过 API 用裸 SQL 物理删除父版本时, 子版本的
    parent_asset_id 由 FK ON DELETE SET NULL 置空 — 断链可查而非级联消失。"""
    v1, v2 = _mk_versioned_chain(pg_client, owner_id, depth=2)
    with connect_pg(ws_pg) as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM workspace_assets WHERE id = %s", (uuid.UUID(v1["id"]),))
        conn.commit()
    child = pg_client.get(f"{ASSET_URL}/{v2['id']}")
    assert child.status_code == 200, "child survives the raw parent delete"
    assert child.json()["parent_asset_id"] is None, "FK SET NULL severed the link visibly"


# ---------------------------------------------------------------------------
# R5 — 迁移 0005 幂等 / 降级往返 / schema.sql 引导等价
# ---------------------------------------------------------------------------
def _kind_check_def(dsn: str) -> Optional[str]:
    with connect_pg(dsn) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conrelid = 'workspace_assets'::regclass AND contype = 'c' "
            "AND conname = 'workspace_assets_kind_check'"
        )
        row = cur.fetchone()
    return row[0] if row else None


def _workspace_columns(dsn: str) -> set[str]:
    with connect_pg(dsn) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = 'workspace_assets'"
        )
        cols = {r[0] for r in cur.fetchall()}
    return cols


def test_pg_migration_0005_upgrade_roundtrip_on_0003_shape(pg_dsn, monkeypatch):
    """0005 源码于 0003 形态库: 升级(7 类+新列+FK)→ 幂等重放(仍恰一个
    kind CHECK)→ 降级还原 5 类 → 再升级恢复。全程真实 PG。"""
    scratch = f"vs_ws_m5_{uuid.uuid4().hex[:12]}"
    base = pg_dsn.rsplit("/", 1)[0]
    with connect_pg(pg_dsn) as conn:
        conn.autocommit = True
        with conn.cursor() as cur:
            cur.execute(f'CREATE DATABASE "{scratch}"')
    mig_dsn = f"{base}/{scratch}"
    try:
        # 0003 形态(旧库): kind 约束只有五类, 无新列。
        # 0003 shape (pre-R5 database): five-kind constraint, no new columns.
        _apply_0003_migration_source(mig_dsn)
        old_def = _kind_check_def(mig_dsn)
        assert old_def is not None and "accompaniment" not in old_def
        assert "source_module" not in _workspace_columns(mig_dsn)

        # 升级 0005: 七类约束 + 三新列 + FK + 索引。
        # Upgrade 0005: seven-kind constraint + three new columns + FK + indexes.
        _apply_0005_migration_source(mig_dsn)
        new_def = _kind_check_def(mig_dsn)
        assert new_def is not None
        for kind in ("score", "recording", "generation", "analysis", "practice",
                     "accompaniment", "motion"):
            assert f"'{kind}'" in new_def, f"0005 CHECK must admit {kind}"
        cols = _workspace_columns(mig_dsn)
        for col in ("source_module", "parent_asset_id", "project_id"):
            assert col in cols, f"0005 must add {col}"
        with connect_pg(mig_dsn) as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) FROM pg_constraint WHERE conrelid = "
                "'workspace_assets'::regclass AND contype = 'f'"
            )
            assert cur.fetchone()[0] == 1, "exactly one FK (parent_asset_id → id)"
            cur.execute(
                "SELECT COUNT(*) FROM pg_indexes WHERE tablename = 'workspace_assets' "
                "AND indexname IN ('idx_workspace_assets_parent', "
                "'idx_workspace_assets_source_module', 'idx_workspace_assets_project')"
            )
            assert cur.fetchone()[0] == 3, "three R5 lookup indexes present"
        # 新类别真的可写(CHECK 不是纸面声明)。
        # The new kinds are actually writable (the CHECK is not paper).
        with connect_pg(mig_dsn) as conn, conn.cursor() as cur:
            cur.execute(
                "INSERT INTO workspace_assets (owner, kind, title) "
                "VALUES ('migtest', 'accompaniment', 'it works') "
                "RETURNING source_module"
            )
            assert cur.fetchone()[0] == "workspace"
            conn.commit()
        # 非法 kind 必须被 CHECK 拒绝 — 独立事务, 污染插入不带入后续步骤。
        # A bogus kind must be rejected by the CHECK — isolated transaction so
        # the poisoned insert never reaches later steps.
        violated = False
        with connect_pg(mig_dsn) as conn, conn.cursor() as cur:
            try:
                cur.execute(
                    "INSERT INTO workspace_assets (owner, kind, title) "
                    "VALUES ('migtest', 'bogus', 'must fail')"
                )
                conn.commit()
            except Exception as exc:
                violated = True
                conn.rollback()
                assert "check" in str(exc).lower() or "CheckViolation" in type(exc).__name__, (
                    f"expected a CHECK violation, got {type(exc).__name__}: {exc}"
                )
        assert violated, "bogus kind must violate the 0005 CHECK"

        # 幂等重放: 同一迁移再跑一遍 — 成功且仍恰一个 kind CHECK。
        # Idempotent replay: the same migration again — succeeds with exactly
        # one kind CHECK.
        _apply_0005_migration_source(mig_dsn)
        with connect_pg(mig_dsn) as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) FROM pg_constraint WHERE conrelid = "
                "'workspace_assets'::regclass AND contype = 'c' "
                "AND pg_get_constraintdef(oid) LIKE '%kind%'"
            )
            assert cur.fetchone()[0] == 1, "no stray duplicate kind CHECK after replay"
        replay_def = _kind_check_def(mig_dsn)
        assert replay_def is not None and "'motion'" in replay_def

        # 降级: 还原 0003 形态(列消失, 约束回到五类 NOT VALID — 保数据)。
        # Downgrade: back to the 0003 shape (columns gone; five-kind CHECK
        # re-added NOT VALID so existing 7-kind rows survive).
        _run_0005_downgrade_source(mig_dsn)
        down_def = _kind_check_def(mig_dsn)
        assert down_def is not None and "accompaniment" not in down_def and "'motion'" not in down_def
        assert "NOT VALID" in down_def, "downgrade must not re-validate surviving 7-kind rows"
        cols = _workspace_columns(mig_dsn)
        for col in ("source_module", "parent_asset_id", "project_id"):
            assert col not in cols, f"downgrade must drop {col}"
        # NOT VALID 只豁免既有行 — 新写入的 5 类外 kind 仍必须被拒。
        # NOT VALID only exempts EXISTING rows — a NEW write outside the five
        # kinds must still be rejected.
        violated_down = False
        with connect_pg(mig_dsn) as conn, conn.cursor() as cur:
            try:
                cur.execute(
                    "INSERT INTO workspace_assets (owner, kind, title) "
                    "VALUES ('migtest', 'motion', 'post-downgrade')"
                )
                conn.commit()
            except Exception as exc:
                violated_down = True
                conn.rollback()
                assert "check" in str(exc).lower() or "CheckViolation" in type(exc).__name__
        assert violated_down, "post-downgrade inserts must obey the five-kind CHECK"

        # 再升级恢复 R5 形态(往返一致)。
        # Re-upgrade restores the R5 shape (round-trip consistency).
        _apply_0005_migration_source(mig_dsn)
        final_def = _kind_check_def(mig_dsn)
        assert final_def is not None and "'motion'" in final_def
        assert "source_module" in _workspace_columns(mig_dsn)
    finally:
        with connect_pg(pg_dsn) as conn:
            conn.autocommit = True
            with conn.cursor() as cur:
                cur.execute(f'DROP DATABASE IF EXISTS "{scratch}" WITH (FORCE)')


def test_pg_schema_sql_bootstrap_then_alembic_head_is_noop(pg_dsn, monkeypatch):
    """引导等价: 全新库先应用 schema.sql(=0001), 再 alembic upgrade head —
    0002…0005 必须全部幂等空操作, 终态与迁移链路径一致(七类约束/三新列/
    资产可写)。"""
    from alembic import command
    from alembic.config import Config

    scratch = f"vs_ws_boot_{uuid.uuid4().hex[:12]}"
    base = pg_dsn.rsplit("/", 1)[0]
    with connect_pg(pg_dsn) as conn:
        conn.autocommit = True
        with conn.cursor() as cur:
            cur.execute(f'CREATE DATABASE "{scratch}"')
    mig_dsn = f"{base}/{scratch}"
    try:
        monkeypatch.setenv("DATABASE_URL", mig_dsn)
        cfg = Config(str(REPO / "backend" / "alembic.ini"))
        cfg.set_main_option("script_location", str(REPO / "backend" / "alembic"))

        command.upgrade(cfg, "0001_initial_v04")  # = schema.sql bootstrap
        # 引导态就已带 R5 形态(schema.sql 是权威形态)。
        # The bootstrap shape already carries the R5 shape (schema.sql is
        # authoritative).
        boot_def = _kind_check_def(mig_dsn)
        assert boot_def is not None and "'accompaniment'" in boot_def and "'motion'" in boot_def
        assert {"source_module", "parent_asset_id", "project_id"} <= _workspace_columns(mig_dsn)

        command.upgrade(cfg, "head")  # 0002…0005 must all be no-ops
        head_def = _kind_check_def(mig_dsn)
        assert head_def == boot_def, "incremental migrations must not drift the shape"
        with connect_pg(mig_dsn) as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) FROM pg_constraint WHERE conrelid = "
                "'workspace_assets'::regclass AND contype = 'c' "
                "AND pg_get_constraintdef(oid) LIKE '%kind%'"
            )
            assert cur.fetchone()[0] == 1
            # 引导库 + 增量迁移后必须恰一个 FK — 0005 的目录查询以显式命名
            # (workspace_assets_parent_asset_id_fk)识别 schema.sql 内联命名
            # 约束, 否则会产生重复外键。
            # Exactly one FK after bootstrap + incremental migrations — 0005
            # locates the schema.sql-named constraint via its explicit name;
            # otherwise a duplicate foreign key would appear.
            cur.execute(
                "SELECT COUNT(*) FROM pg_constraint WHERE conrelid = "
                "'workspace_assets'::regclass AND contype = 'f'"
            )
            assert cur.fetchone()[0] == 1, "no duplicate FK after boot + head"
            cur.execute(
                "INSERT INTO workspace_assets (owner, kind, title, source_module, project_id) "
                "VALUES ('boot', 'motion', 'bootstrapped', 'motion_studio', 'p1') RETURNING id"
            )
            inserted = str(cur.fetchone()[0])
            conn.commit()
        # 端到端: 引导库上 API 也能走通 CRUD(真实 DSN 注入)。
        # End to end: the API also works against the bootstrapped database.
        monkeypatch.setenv("DATABASE_URL", mig_dsn)
        app = FastAPI()
        app.include_router(ws.router, prefix="/api/v1")
        boot_client = TestClient(app)
        got = boot_client.get(f"{ASSET_URL}/{inserted}")
        assert got.status_code == 200 and got.json()["kind"] == "motion"
        listed = boot_client.get(ASSET_URL, params={"owner": "boot", "kind": "motion"})
        assert listed.json()["total"] == 1
        # 二次 upgrade head 仍无害(alembic 版本表幂等)。
        command.upgrade(cfg, "head")
    finally:
        monkeypatch.delenv("DATABASE_URL", raising=False)
        with connect_pg(pg_dsn) as conn:
            conn.autocommit = True
            with conn.cursor() as cur:
                try:
                    cur.execute(f'DROP DATABASE IF EXISTS "{scratch}" WITH (FORCE)')
                except Exception:
                    cur.execute(f'DROP DATABASE IF EXISTS "{scratch}"')


def test_pg_alembic_0005_step_downgrade_restores_0003_shape(pg_dsn, monkeypatch):
    """alembic 命令链上的 0005 单步降级: head → 0004 后列消失/约束回五类 →
    再升 head 恢复(与 0003 的表级降级正交)。"""
    from alembic import command
    from alembic.config import Config

    scratch = f"vs_ws_m5d_{uuid.uuid4().hex[:12]}"
    base = pg_dsn.rsplit("/", 1)[0]
    with connect_pg(pg_dsn) as conn:
        conn.autocommit = True
        with conn.cursor() as cur:
            cur.execute(f'CREATE DATABASE "{scratch}"')
    mig_dsn = f"{base}/{scratch}"
    try:
        monkeypatch.setenv("DATABASE_URL", mig_dsn)
        cfg = Config(str(REPO / "backend" / "alembic.ini"))
        cfg.set_main_option("script_location", str(REPO / "backend" / "alembic"))
        command.upgrade(cfg, "head")
        assert "'motion'" in (_kind_check_def(mig_dsn) or "")

        command.downgrade(cfg, "0004_score_studio_job_types")
        down_def = _kind_check_def(mig_dsn)
        assert down_def is not None
        assert "'motion'" not in down_def and "accompaniment" not in down_def
        cols = _workspace_columns(mig_dsn)
        for col in ("source_module", "parent_asset_id", "project_id"):
            assert col not in cols
        # 0003 的表本体在单步降级后仍在。
        # The 0003 tables themselves survive the single-step downgrade.
        with connect_pg(mig_dsn) as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) FROM information_schema.tables "
                "WHERE table_name = 'workspace_assets'"
            )
            assert cur.fetchone()[0] == 1

        command.upgrade(cfg, "head")
        assert "'motion'" in (_kind_check_def(mig_dsn) or "")
        assert "source_module" in _workspace_columns(mig_dsn)
    finally:
        monkeypatch.delenv("DATABASE_URL", raising=False)
        with connect_pg(pg_dsn) as conn:
            conn.autocommit = True
            with conn.cursor() as cur:
                try:
                    cur.execute(f'DROP DATABASE IF EXISTS "{scratch}" WITH (FORCE)')
                except Exception:
                    cur.execute(f'DROP DATABASE IF EXISTS "{scratch}"')
