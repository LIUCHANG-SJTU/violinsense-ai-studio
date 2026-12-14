"""旧库增量迁移集成验证(P0-1.4 评审补充): 真实 alembic CLI, 0001→0002。

与 stub 测试不同, 本脚本走完整 CLI 路径:
  1. 按旧 schema 建 inference_jobs(无 idempotency_key/lease_token)
  2. 插入一条历史任务(模拟既有部署的数据)
  3. alembic stamp 0001(如实标记旧部署版本)
  4. alembic upgrade head(真实 CLI 执行 0002)
  5. 验证: 两列已加 + 历史行原样保留 + 迁移后的表可跑完整凭证语义
失败以非零码退出(由 sbatch 传播)。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

PGBIN = Path(os.environ["VSAI_PGBIN"])
PORT = os.environ["VSAI_PGPORT"]
USER = os.environ.get("VSAI_PGUSER", "violinsense_test")
PASSWORD = os.environ["VSAI_PGPASSWORD"]
DB = f"vs_legacy_{os.environ.get('SLURM_JOB_ID', 'manual')}"

# 与 0001 迁移之前的历史结构一致(无新列) — 这是"既有部署"的准确模拟。
LEGACY_DDL = """
CREATE TABLE IF NOT EXISTS inference_jobs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    job_type TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    priority INT NOT NULL DEFAULT 100,
    payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    result_json JSONB,
    error_message TEXT,
    worker_id TEXT,
    attempts INT NOT NULL DEFAULT 0,
    max_attempts INT NOT NULL DEFAULT 3,
    lease_expires_at TIMESTAMPTZ,
    heartbeat_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
"""

report: dict = {"checks": []}


def check(name: str, ok: bool, detail: str = ""):
    report["checks"].append({"name": name, "ok": bool(ok), "detail": str(detail)[:220]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name} {str(detail)[:140]}", flush=True)


def psql(sql: str, db: str = DB) -> subprocess.CompletedProcess:
    env = dict(os.environ, PGPASSWORD=PASSWORD)
    return subprocess.run(
        [str(PGBIN / "psql"), "-h", "127.0.0.1", "-p", PORT, "-U", USER,
         "-d", db, "-v", "ON_ERROR_STOP=1", "-c", sql],
        capture_output=True, text=True, env=env,
    )


def main() -> int:
    env = dict(os.environ)
    env["PGPASSWORD"] = PASSWORD
    env["DATABASE_URL"] = f"postgresql://{USER}:{PASSWORD}@127.0.0.1:{PORT}/{DB}"

    # 1. 建库 + 旧结构
    r = subprocess.run([str(PGBIN / "createdb"), "-h", "127.0.0.1", "-p", PORT,
                        "-U", USER, DB], capture_output=True, text=True, env=env)
    check("legacy_db_created", r.returncode == 0, r.stderr[-150:])
    r = psql(LEGACY_DDL)
    check("legacy_table_created", r.returncode == 0, r.stderr[-150:])

    # 2. 插入历史数据(迁移后必须原样保留)
    r = psql(
        "INSERT INTO inference_jobs (job_type, status, payload_json) "
        "VALUES ('generation', 'succeeded', '{\"prompt\": \"historical-2026\"}') RETURNING id;"
    )
    check("historical_row_inserted", r.returncode == 0, r.stdout.strip()[:60])
    # 从 RETURNING 输出中提取 UUID 行(表格含表头与 "(1 row)" 尾行, 不能取末行)
    import re

    m = re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
                  r.stdout)
    hist_id = m.group(0) if m else ""

    # 3. alembic CLI: stamp 0001(旧部署版本)→ upgrade head(真实执行 0002)
    alembic = Path.home() / "venvs/vsai/bin/alembic"
    r = subprocess.run([str(alembic), "-c", str(REPO / "backend/alembic.ini"),
                        "stamp", "0001_initial_v04"],
                       capture_output=True, text=True, cwd=REPO, env=env)
    check("alembic_stamp_0001", r.returncode == 0, (r.stdout + r.stderr)[-150:])
    r = subprocess.run([str(alembic), "-c", str(REPO / "backend/alembic.ini"),
                        "upgrade", "head"],
                       capture_output=True, text=True, cwd=REPO, env=env)
    out = (r.stdout + r.stderr)
    check("alembic_upgrade_head", r.returncode == 0, out[-200:])

    # 4a. 历史行完整性六项断言(P0 评审 §三.8): UUID/payload/status 原样,
    #     新两列为 NULL(未回填), alembic_version 指向 0002, 全表行数=1。
    r = psql("SELECT version_num FROM alembic_version;")
    ver = "0002_lease_ownership" in r.stdout
    r2 = psql("SELECT count(*) FROM inference_jobs;")
    count_ok = r2.stdout.strip().splitlines()[-2].strip() == "1"
    r = psql(f"SELECT id::text, status, payload_json->>'prompt' AS p, "
             f"idempotency_key, lease_token "
             f"FROM inference_jobs WHERE id = '{hist_id}';")
    row = r.stdout
    intact = (
        r.returncode == 0
        and hist_id in row
        and "historical-2026" in row
        and "succeeded" in row
        and row.count("|") >= 4
        and ver
        and count_ok
    )
    nulls_ok = ("|" in row) and any(
        part.strip() == "" for part in row.splitlines()[-2].split("|")[3:5]
    ) if row.count("|") >= 4 else False
    check("historical_row_preserved",
          intact and nulls_ok,
          f"uuid={hist_id in row} payload={'historical-2026' in row} "
          f"status={'succeeded' in row} ver0002={ver} count1={count_ok} "
          f"newcols_null={nulls_ok} raw={row[:120]!r}")

    # 4b. 新列在迁移后的表上真实可用: 完整凭证语义一轮
    from backend.app.database.job_queue import PostgresJobQueue

    q = PostgresJobQueue(env["DATABASE_URL"])
    j = q.enqueue("generation", {"migrated": True}, idempotency_key="mig-1")
    c = q.claim_next("legacy-mig-worker", lease_seconds=120)
    done = q.complete(c.id, {"ok": True}, lease_token=c.lease_token) if c else None
    check("migrated_table_full_semantics",
          j is not None and c is not None and done is not None and c.lease_token is not None,
          f"claim_token={bool(c.lease_token) if c else '?'} complete={done is not None}")

    report["ok"] = all(x["ok"] for x in report["checks"])
    out = REPO / "runs/migration_legacy_report.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1))
    print(f"MIGRATION_LEGACY_{'OK' if report['ok'] else 'FAILED'}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
