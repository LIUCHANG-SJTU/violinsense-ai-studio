"""Real PostgreSQL verification for the persistent job queue (P0-§6).

在 Slurm 作业内: initdb → 起库 → schema.sql → 队列全语义验证。
明确禁令: 只测 PostgresJobQueue(真库), 不允许用 InMemoryJobQueue 冒充。
覆盖: 幂等 / SKIP LOCKED 并发领取不重复 / 租约过期回收 / 心跳续租 /
重试上限→死信 / 取消 / worker 崩溃恢复。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

PGDATA = Path(os.environ.get("VSAI_PGDATA", Path.home() / "violinsense/pgdata"))
PGBIN = Path(os.environ.get("VSAI_PGBIN", Path.home() / "miniconda3/envs/excn-pg/bin"))
PORT = int(os.environ.get("VSAI_PGPORT", "5433"))
DB, USER, PASSWORD = "violinsense", "violinsense", "violinsense_local"
DSN = f"postgresql://{USER}:{PASSWORD}@127.0.0.1:{PORT}/{DB}"

report: dict = {"dsn_host": "127.0.0.1", "port": PORT, "tests": []}


def record(name: str, ok: bool, detail: str = ""):
    report["tests"].append({"name": name, "ok": ok, "detail": str(detail)[:200]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name} {str(detail)[:150]}", flush=True)


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=120, **kw)


def pg(*args: str, db: str = "postgres") -> subprocess.CompletedProcess:
    return run([str(PGBIN / "psql"), "-h", "127.0.0.1", "-p", str(PORT), "-U", USER,
                "-d", db, "-v", "ON_ERROR_STOP=1", "-c", *args])


# --- 1. initdb + start -------------------------------------------------------
if PGDATA.exists() and (PGDATA / "PG_VERSION").exists():
    print("reusing existing pgdata")
else:
    r = run([str(PGBIN / "initdb"), "-D", str(PGDATA), "-U", USER, "--auth=trust", "-E", "UTF8"])
    if r.returncode != 0:
        print(r.stderr[-800:])
        sys.exit(2)
r = run([str(PGBIN / "pg_ctl"), "-D", str(PGDATA), "-o", f"-p {PORT} -c listen_addresses=127.0.0.1",
         "-l", str(PGDATA / "server.log"), "start"])
if r.returncode != 0 and "already running" not in r.stdout + r.stderr:
    print(r.stderr[-800:])
    sys.exit(2)
time.sleep(2)

# --- 2. database + schema (每轮强制重建, 消除跨作业遗留状态) -------------------
# Force-recreate the database: PGDATA persists across Slurm jobs and stale
# orphan jobs from earlier rounds would otherwise pollute FIFO-based tests.
pg(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE);")
r = run([str(PGBIN / "createdb"), "-h", "127.0.0.1", "-p", str(PORT), "-U", USER, DB])
r2 = pg(f"ALTER USER {USER} WITH PASSWORD '{PASSWORD}';")
schema = (REPO / "backend/app/database/schema.sql").read_text()
r3 = pg("-c", schema) if False else run([str(PGBIN / "psql"), "-h", "127.0.0.1", "-p", str(PORT),
                                          "-U", USER, "-d", DB, "-v", "ON_ERROR_STOP=1",
                                          "-f", str(REPO / "backend/app/database/schema.sql")])
record("schema_applied", r3.returncode == 0, r3.stderr[-300:] if r3.returncode else "ok")
tables = pg("\\dt", db=DB)  # pg() helper prepends -c; 必须显式连业务库而非默认 postgres 库
record("tables_present", "inference_jobs" in tables.stdout and "practice_sessions" in tables.stdout,
       f"raw={tables.stdout[:150]!r} err={tables.stderr[:100]!r}")

# --- 3. queue semantics (真库队列) ---------------------------------------------
from backend.app.database.job_queue import PostgresJobQueue  # noqa: E402

q = PostgresJobQueue(DSN)

# 3a. 幂等
j1 = q.enqueue("generation", {"prompt": "a"}, idempotency_key="idem-1")
j1b = q.enqueue("generation", {"prompt": "a"}, idempotency_key="idem-1")
record("idempotency", j1 is not None and j1b is not None and j1.id == j1b.id,
       f"{j1.id}=={j1b.id if j1b else 'None'}")

# 3b. SKIP LOCKED 并发领取不重复
for i in range(6):
    q.enqueue("generation", {"n": i})
q2 = PostgresJobQueue(DSN)
q3 = PostgresJobQueue(DSN)
claimed: list = []
with ThreadPoolExecutor(max_workers=6) as pool:
    futs = [pool.submit(q_.claim_next, f"w{i}", lease_seconds=120) for i, q_ in enumerate([q2, q3] * 3)]
    claimed = [f.result() for f in futs]
ids = [c.id for c in claimed if c]
record("concurrent_claim_unique", len(ids) == len(set(ids)) and len(ids) >= 1,
       f"{len(ids)} claimed, unique={len(set(ids))}")

# 3c. 心跳续租
if ids:
    hb = q2.heartbeat(ids[0], "w0", lease_seconds=120)
    record("heartbeat", bool(hb), ids[0])

# 3d. 完成 + 取消
if ids:
    q2.complete(ids[0], {"done": True})
    got = q2.get(ids[0])
    record("complete", got is not None and got.status == "succeeded", got.status if got else "?")
    victim = q.enqueue("generation", {"x": 1})
    q3.cancel(victim.id)
    got2 = q3.get(victim.id)
    record("cancel", got2 is not None and got2.status == "cancelled", got2.status if got2 else "?")

# 3e. 租约过期回收(worker 崩溃恢复): 领取后不心跳, 短租约到期可被他人重新领取。
# 用独占 job_type 隔离, 避免被先前遗留队列任务干扰。
crash = q.enqueue("alignment", {"crash": True})
c = q2.claim_next("crashy-worker", job_types=["alignment"], lease_seconds=2)
time.sleep(3)  # 租约过期
recovered = q3.claim_next("recovery-worker", job_types=["alignment"], lease_seconds=120)
record("lease_expiry_reclaim",
       c is not None and recovered is not None and recovered.id == c.id and recovered.worker_id == "recovery-worker",
       f"first={c.id if c else None} reclaimed_id={recovered.id if recovered else None} by={recovered.worker_id if recovered else None}")

# 3f. 重试上限 → 死信(独占 job_type 隔离)
dl = q.enqueue("benchmark", {"flaky": True}, max_attempts=2)
for attempt in range(3):
    jc = q2.claim_next("w-fail", job_types=["benchmark"], lease_seconds=60)
    if jc is None:
        break
    q2.fail(jc.id, "boom", retryable=True)
final = q2.get(dl.id)
record("retry_to_dead_letter", final is not None and final.status == "dead_letter",
       f"status={final.status if final else '?'} attempts={final.attempts if final else '?'}")

report["ok"] = all(t["ok"] for t in report["tests"])
out = Path(os.environ.get("PG_REPORT", REPO / "runs/postgres_verify_report.json"))
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(json.dumps(report, indent=1))
print(f"PG_VERIFY_{'OK' if report['ok'] else 'FAILED'}")
