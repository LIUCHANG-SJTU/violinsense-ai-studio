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
    REAL backend/alembic/versions/0003_workspace_tables.py source through a
    stub ``op`` (same pattern as scripts/verify_postgres.py), so tests
    exercise the shipped migration code rather than a copied DDL. A separate
    test drives the full ``alembic upgrade head`` chain (0001→0002→0003) on a
    scratch database, plus downgrade/upgrade round-trips.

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


@pytest.fixture(scope="session")
def ws_pg(pg_dsn):
    _apply_0003_migration_source(pg_dsn)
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
