"""Real PostgreSQL verification for the persistent job queue (P0-§6, V0.5 hardened).

在 Slurm 作业内: initdb(按 Job ID 隔离目录) → 起库 → schema → 队列全语义验证。
V0.5 强化(P0-1.3/1.4):
  - PGDATA/数据库名按 SLURM_JOB_ID 隔离, 不触碰任何固定/正式数据库
  - lease_token 所有权: 过期 Worker(A)被 B 接管后, A 的迟到提交必须被拒绝
  - 幂等键 + 不同 payload → ValueError 冲突拒绝
  - 取消后禁止覆盖为 succeeded
明确禁令: 只测 PostgresJobQueue(真库), 不允许用 InMemoryJobQueue 冒充;
测试不产生任何"生产数据"。
"""
from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

JOB_ID = os.environ.get("SLURM_JOB_ID", f"noslurm{os.getpid()}")
# 按 Job ID 完全隔离(P0-1.3): 目录、库名、socket 目录均专属本作业
# Fully job-scoped (P0-1.3): pgdata, database and socket dir are job-private.
PGDATA = Path(os.environ.get("VSAI_PGDATA", Path.home() / f"violinsense/pgtest-{JOB_ID}"))
PGBIN = Path(os.environ.get("VSAI_PGBIN", Path.home() / "miniconda3/envs/excn-pg/bin"))
PORT = int(os.environ.get("VSAI_PGPORT", "5433"))
SOCKET_DIR = PGDATA / "sock"
# 口令可由 sbatch 层注入(VSAI_PGPASSWORD, 供同作业的 alembic 段复用),
# 否则本脚本生成随机口令; 任何固定口令都不进入可部署配置。
# Password may be injected by the sbatch layer (shared with the alembic step);
# otherwise a random one is generated. No fixed credentials in deployable configs.
PASSWORD = os.environ.get("VSAI_PGPASSWORD") or f"vt_{secrets.token_hex(12)}"
DB = f"vs_test_{JOB_ID}"
USER = "violinsense_test"
DSN = f"postgresql://{USER}:{PASSWORD}@127.0.0.1:{PORT}/{DB}"

report: dict = {"dsn_host": "127.0.0.1", "port": PORT, "job_id": JOB_ID, "tests": []}


def record(name: str, ok: bool, detail: str = ""):
    report["tests"].append({"name": name, "ok": ok, "detail": str(detail)[:200]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name} {str(detail)[:150]}", flush=True)


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=120, **kw)


def pg(sql: str, db: str = "postgres") -> subprocess.CompletedProcess:
    env = dict(os.environ, PGPASSWORD=PASSWORD)
    return run([str(PGBIN / "psql"), "-h", "127.0.0.1", "-p", str(PORT), "-U", USER,
                "-d", db, "-v", "ON_ERROR_STOP=1", "-c", sql], env=env)


# --- 1. initdb + start (job-private) -----------------------------------------
if not (PGDATA / "PG_VERSION").exists():
    # initdb 要求数据目录为空 → 口令文件必须放在 PGDATA 之外
    # initdb requires an EMPTY data dir → keep the password file outside it.
    PGDATA.parent.mkdir(parents=True, exist_ok=True)
    pwfile = PGDATA.parent / f".initpw-{JOB_ID}"
    pwfile.write_text(PASSWORD + "\n")
    r = run([str(PGBIN / "initdb"), "-D", str(PGDATA), "-U", USER, "--auth=md5",
             f"--pwfile={pwfile}", "-E", "UTF8"])
    pwfile.unlink(missing_ok=True)
    if r.returncode != 0:
        print(r.stderr[-800:])
        sys.exit(2)
SOCKET_DIR.mkdir(parents=True, exist_ok=True)  # postgres 要求 socket 目录预先存在
r = run([str(PGBIN / "pg_ctl"), "-D", str(PGDATA),
         "-o", f"-p {PORT} -c listen_addresses=127.0.0.1 -k {SOCKET_DIR}",
         "-l", str(PGDATA / "server.log"), "start"])
if r.returncode != 0 and "already running" not in r.stdout + r.stderr:
    print(r.stderr[-800:])
    sys.exit(2)
time.sleep(2)

# --- 2. database + schema ------------------------------------------------------
r = run([str(PGBIN / "createdb"), "-h", "127.0.0.1", "-p", str(PORT), "-U", USER, DB],
        env=dict(os.environ, PGPASSWORD=PASSWORD))
schema = (REPO / "backend/app/database/schema.sql").read_text()
r3 = run([str(PGBIN / "psql"), "-h", "127.0.0.1", "-p", str(PORT), "-U", USER, "-d", DB,
          "-v", "ON_ERROR_STOP=1", "-f", str(REPO / "backend/app/database/schema.sql")],
         env=dict(os.environ, PGPASSWORD=PASSWORD))
record("schema_applied", r3.returncode == 0, r3.stderr[-300:] if r3.returncode else "ok")
tables = pg("\\dt", db=DB)
record("tables_present", "inference_jobs" in tables.stdout and "practice_sessions" in tables.stdout,
       f"raw={tables.stdout[:120]!r}")

# --- 3. queue semantics (真库, 全部带 lease_token 所有权) -------------------------
from backend.app.database.job_queue import PostgresJobQueue  # noqa: E402

q = PostgresJobQueue(DSN)

# 3a. 幂等(同键同 payload → 同任务)
j1 = q.enqueue("generation", {"prompt": "a"}, idempotency_key="idem-1")
j1b = q.enqueue("generation", {"prompt": "a"}, idempotency_key="idem-1")
record("idempotency_same_payload", j1 is not None and j1b is not None and j1.id == j1b.id,
       f"{j1.id}=={j1b.id if j1b else 'None'}")

# 3b. 幂等冲突(同键不同 payload → ValueError) — 与内存实现一致
conflict_raised = False
try:
    q.enqueue("generation", {"prompt": "TOTALLY-DIFFERENT"}, idempotency_key="idem-1")
except ValueError:
    conflict_raised = True
record("idempotency_payload_conflict_rejected", conflict_raised)

# 3c. SKIP LOCKED 并发领取不重复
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

# 3d. 心跳续租(须出示凭证; 错误凭证必须被拒)
if ids:
    tok = claimed[0].lease_token
    hb_ok = q2.heartbeat(ids[0], "w0", lease_seconds=120, lease_token=tok)
    hb_bad = q2.heartbeat(ids[0], "w0", lease_seconds=120, lease_token="00000000-0000-0000-0000-000000000000")
    record("heartbeat_with_token", bool(hb_ok) and not hb_bad, f"ok={hb_ok} wrong_token_rejected={not hb_bad}")

# 3e. 完成 + 取消 + 取消后禁止覆盖
if ids:
    q2.complete(ids[0], {"done": True}, lease_token=claimed[0].lease_token)
    got = q2.get(ids[0])
    late_complete = q2.complete(ids[0], {"fake": "again"}, lease_token=claimed[0].lease_token)
    record("complete_then_no_overwrite",
           got is not None and got.status == "succeeded" and late_complete is None,
           f"status={got.status if got else '?'} late={late_complete is not None and 'applied' if late_complete else 'rejected'}")
    victim = q.enqueue("generation", {"x": 1})
    q3.cancel(victim.id)
    got2 = q3.get(victim.id)
    record("cancel", got2 is not None and got2.status == "cancelled", got2.status if got2 else "?")
    late_complete2 = q3.complete(victim.id, {"fake": True}, lease_token=None)
    record("cancel_protects_from_complete", late_complete2 is None,
           "complete on cancelled job must be rejected")

# 3f. ★ 竞争条件核心场景(P0-1.4): A 领取 → 失联 → 租约过期 → B 接管 → A 迟到提交
#     必须拒绝 A 的旧结果, 只接受 B 的结果。
crash = q.enqueue("alignment", {"race": True})
a_rec = q2.claim_next("worker-A", job_types=["alignment"], lease_seconds=2)
assert a_rec is not None and a_rec.id == crash.id
time.sleep(3)  # A 的租约过期 — A's lease expires while it is unresponsive
b_rec = q3.claim_next("worker-B", job_types=["alignment"], lease_seconds=120)
took_over = b_rec is not None and b_rec.id == crash.id and b_rec.worker_id == "worker-B"
late_a = q2.complete(crash.id, {"result": "from-STALE-worker-A"}, lease_token=a_rec.lease_token)
b_commit = q3.complete(crash.id, {"result": "from-worker-B"}, lease_token=b_rec.lease_token if b_rec else None)
final = q3.get(crash.id)
record("lease_expiry_takeover_rejects_stale_submit",
       took_over and late_a is None and b_commit is not None
       and final is not None and final.result.get("result") == "from-worker-B",
       f"took_over={took_over} late_A_rejected={late_a is None} "
       f"final={final.result.get('result') if final else '?'}")

# 3g. 重试上限 → 死信(独占 job_type 隔离)
dl = q.enqueue("benchmark", {"flaky": True}, max_attempts=2)
for attempt in range(3):
    jc = q2.claim_next("w-fail", job_types=["benchmark"], lease_seconds=60)
    if jc is None:
        break
    q2.fail(jc.id, "boom", retryable=True, lease_token=jc.lease_token or "")
final = q2.get(dl.id)
record("retry_to_dead_letter", final is not None and final.status == "dead_letter",
       f"status={final.status if final else '?'} attempts={final.attempts if final else '?'}")

# 3h. ★ 旧库增量迁移(P0-1.4 补充): 模拟旧 schema 的 inference_jobs(无
#     idempotency_key/lease_token), 应用 0002 迁移语句, 再验证完整语义可用 —
#     保证已有部署可以不重建库直接升级。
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
mig_db = f"{DB}_mig_test"
pg(f"DROP DATABASE IF EXISTS {mig_db} WITH (FORCE);")
r_cre = run([str(PGBIN / "createdb"), "-h", "127.0.0.1", "-p", str(PORT), "-U", USER, mig_db],
            env=dict(os.environ, PGPASSWORD=PASSWORD))
_ = r_cre
leg = pg(LEGACY_DDL, db=mig_db)
# 加载真实迁移文件, 用 stub op 捕获其 SQL(证据即源码, 不会漂移)
# Load the real migration module and capture its SQL via a stub op —
# the test exercises the shipped code, not a copy.
import importlib.util
import types

mig_path = REPO / "backend/alembic/versions/0002_lease_ownership_columns.py"
spec = importlib.util.spec_from_file_location("mig0002_under_test", mig_path)
mig = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mig)


class _FakeOp:
    def __init__(self):
        self.sqls: list[str] = []

    def execute(self, sql):
        self.sqls.append(sql)


_real_alembic = sys.modules.get("alembic")
_stub = types.ModuleType("alembic")
fake_op = _FakeOp()
_stub.op = fake_op
sys.modules["alembic"] = _stub
try:
    mig.upgrade()
finally:
    if _real_alembic is not None:
        sys.modules["alembic"] = _real_alembic
    else:
        sys.modules.pop("alembic", None)

applied = bool(fake_op.sqls) and all(
    pg(s, db=mig_db).returncode == 0 for s in fake_op.sqls
)
# 迁移后在该表上跑一轮 领取→凭证→完成
qm = PostgresJobQueue(DSN.replace(f"/{DB}", f"/{mig_db}"))
jm = qm.enqueue("alignment", {"legacy": True})
cm = qm.claim_next("legacy-worker", job_types=["alignment"], lease_seconds=120)
done = qm.complete(cm.id, {"ok": True}, lease_token=cm.lease_token) if cm else None
record("legacy_db_incremental_migration",
       leg.returncode == 0 and applied and cm is not None and done is not None,
       f"applied={applied} claim={cm is not None} complete={done is not None}")

report["ok"] = all(t["ok"] for t in report["tests"])
out = Path(os.environ.get("PG_REPORT", REPO / "runs/postgres_verify_report.json"))
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(json.dumps(report, indent=1))
print(f"PG_VERIFY_{'OK' if report['ok'] else 'FAILED'}")
