"""0005: workspace_assets 资产互通扩展(kind 扩充 + 版本链 + 来源模块 + 项目归属)。

R5 Agent Z — Music Workspace 全平台资产互通:

EN: Extends the workspace asset layer so every platform module can file its
    artifacts under one addressable asset model:
      * ``kind`` CHECK grows from 5 to 7 values — ``accompaniment``
        (伴奏记录) and ``motion`` (动作分析) join
        score/recording/generation/analysis/practice;
      * ``source_module`` (NOT NULL DEFAULT 'workspace'): lowercase slug of
        the producing module (score_studio | academy | maestro | motion | ...
        — deliberately an OPEN set, no CHECK: a new module must not need a
        migration just to be attributable);
      * ``parent_asset_id`` (NULL → root version): self-referencing FK with
        ON DELETE SET NULL forms the version chain. SET NULL (not CASCADE)
        keeps children queryable if a parent is ever removed by raw SQL —
        the API layer still soft-delete-protects referenced parents;
      * ``project_id`` (optional, opaque TEXT ≤128 chars): project
        attribution. Deliberately NOT an FK yet — there is no projects table
        in the single-user schema; multi-user mode will bind it to one
        (documented in workspace.py's security-boundary note, NOT implemented);
      * indexes for parent/source_module/project lookups.

    Idempotency mirrors 0004's proven pattern: the kind CHECK constraint is
    located by catalog query (pg_constraint), dropped and re-added; new
    columns use ADD COLUMN IF NOT EXISTS; the FK and indexes use guarded
    DO-block / IF NOT EXISTS forms. Fresh databases bootstrapped by
    schema.sql (0001 executes schema.sql) already carry the R5 shape — every
    statement here is a no-op there; databases created before R5 get the
    columns/constraint added in place.

    SECURITY BOUNDARY (honest scope statement): this migration does NOT add
    authentication, row-level security, or a projects table. ``owner`` stays
    a client-supplied label. Single-user self-hosting is the accepted,
    verified mode; multi-user isolation is NOT implemented here and remains
    documented as future work in workspace.py and schema.sql comments.

ZH: 扩展工作区资产层, 让平台各模块的产物归入统一可寻址的资产模型:
      * ``kind`` CHECK 从 5 类扩到 7 类 — 新增 ``accompaniment``(伴奏记录)与
        ``motion``(动作分析), 与既有 score/recording/generation/analysis/
        practice 并列;
      * ``source_module``(NOT NULL DEFAULT 'workspace'): 产生资产的模块
        slug(score_studio | academy | maestro | motion | ...)。刻意用开放
        集合、不加 CHECK — 新模块接入不应需要一次迁移才能被归属;
      * ``parent_asset_id``(NULL = 根版本): 指向自身的 FK, ON DELETE SET NULL
        构成版本链。用 SET NULL 而非 CASCADE — 即使父版本被裸 SQL 物理删除,
        子版本仍可查、断链可见; API 层依旧对被引用父版本做软删保护;
      * ``project_id``(可选, 不透明 TEXT ≤128 字符): 项目归属。刻意暂不做
        FK — 单用户 schema 没有 projects 表; 多用户模式再绑定(已在
        workspace.py 安全边界说明中文档化, 本轮未实现);
      * parent / source_module / project 查询索引。

    幂等写法沿用 0004 已实证的模式: kind CHECK 约束经目录查询
    (pg_constraint)定位后 DROP + 重建; 新列用 ADD COLUMN IF NOT EXISTS;
    FK 与索引用 DO 块守护 / IF NOT EXISTS。由 schema.sql(0001 执行
    schema.sql)引导的新库已带 R5 形态 — 以下每条语句在该形态下都是空操作;
    R5 之前创建的库则原地补列/换约束。

    安全边界(如实声明): 本迁移不新增认证、行级安全或 projects 表。
    ``owner`` 仍是客户端自报标签。单用户自托管是已验收模式; 多用户隔离
    本轮未实现, 作为未来工作记录于 workspace.py 与 schema.sql 注释。

Revision ID: 0005_workspace_asset_interop
Revises: 0004_score_studio_job_types
Create Date: 2026-12-16
"""
from __future__ import annotations

# op 延迟导入: 与 0003 相同的纪律 — 迁移函数在测试里会以 stub ``op`` 执行
# (evidence-is-source), 模块级导入会绑死真实 alembic; 函数内导入才可注入。
# op is imported INSIDE the functions — same discipline as 0003: tests run
# this migration source through a stub ``op`` (evidence-is-source), which a
# module-level import would defeat.
import sqlalchemy as sa

revision = "0005_workspace_asset_interop"
down_revision = "0004_score_studio_job_types"
branch_labels = None
depends_on = None

# 与 backend/app/api/workspace.py 的 ASSET_KINDS 保持一致的取值集合。
# Mirrors ASSET_KINDS in backend/app/api/workspace.py.
OLD_KINDS = ("score", "recording", "generation", "analysis", "practice")
NEW_KINDS = OLD_KINDS + ("accompaniment", "motion")

# 本迁移新建的对象名(重建/回滚都用同一名字, 避免漂移)。
# Object names created here (same names on rebuild/rollback — no drift).
KIND_CHECK_NAME = "workspace_assets_kind_check"
PARENT_FK_NAME = "workspace_assets_parent_asset_id_fk"


def _kind_check_sql(types: tuple[str, ...]) -> str:
    joined = ", ".join(f"'{t}'" for t in types)
    return f"CHECK (kind IN ({joined}))"


def _kind_check_names(conn) -> list[str]:
    """定位 workspace_assets 上包含 kind 的 CHECK 约束名(0004 同款查询)。

    Locate the kind-related CHECK constraint names on workspace_assets
    (same catalog-query pattern as 0004); returns ALL matches so a legacy
    database with duplicated checks cannot leave strays behind.
    """
    rows = conn.execute(sa.text(
        "SELECT conname FROM pg_constraint WHERE conrelid = 'workspace_assets'::regclass "
        "AND contype = 'c' AND pg_get_constraintdef(oid) LIKE '%kind%'")).fetchall()
    return [r[0] for r in rows]


def upgrade() -> None:
    from alembic import op  # type: ignore

    conn = op.get_bind()

    # 1) kind CHECK: 定位 → 全部丢弃 → 以 7 类定义重建(幂等: 已是 7 类时
    #    重建同定义, 语义不变)。
    # 1) kind CHECK: locate → drop ALL matches → recreate with 7 kinds
    #    (idempotent: re-creating the same definition on an R5 database).
    existing = _kind_check_names(conn)
    for name in existing:
        conn.execute(sa.text(f"ALTER TABLE workspace_assets DROP CONSTRAINT IF EXISTS {name}"))
    # 无论此前是否存在约束(手工建表等边缘形态), 都以统一名字重建为 7 类
    # 定义 — 幂等: R5 形态的库重建同定义, 语义不变。
    # Whether or not a constraint existed before (hand-built-table edge
    # cases), recreate it once under the canonical name with 7 kinds —
    # idempotent: an R5-shaped database re-adds the same definition.
    conn.execute(sa.text(
        f"ALTER TABLE workspace_assets ADD CONSTRAINT {KIND_CHECK_NAME} "
        f"{_kind_check_sql(NEW_KINDS)}"))

    # 2) 新列(幂等) / new columns (idempotent)
    conn.execute(sa.text(
        "ALTER TABLE workspace_assets ADD COLUMN IF NOT EXISTS source_module "
        "TEXT NOT NULL DEFAULT 'workspace'"))
    conn.execute(sa.text(
        "ALTER TABLE workspace_assets ADD COLUMN IF NOT EXISTS parent_asset_id UUID"))
    conn.execute(sa.text(
        "ALTER TABLE workspace_assets ADD COLUMN IF NOT EXISTS project_id TEXT"))

    # 3) 版本链自引用 FK: PG 无 ADD CONSTRAINT IF NOT EXISTS → 目录查询守护。
    #    ON DELETE SET NULL: 父版本被物理移除时子版本断链可查(不级联消失)。
    # 3) Self-FK for the version chain: PG has no ADD CONSTRAINT IF NOT
    #    EXISTS → guard by catalog query. ON DELETE SET NULL keeps children
    #    queryable if a parent is removed physically (no cascade vanish).
    fk_exists = conn.execute(sa.text(
        "SELECT 1 FROM pg_constraint WHERE conname = :name "
        "AND conrelid = 'workspace_assets'::regclass AND contype = 'f'"),
        {"name": PARENT_FK_NAME}).fetchone()
    if fk_exists is None:
        conn.execute(sa.text(
            f"ALTER TABLE workspace_assets ADD CONSTRAINT {PARENT_FK_NAME} "
            f"FOREIGN KEY (parent_asset_id) REFERENCES workspace_assets(id) "
            f"ON DELETE SET NULL"))

    # 4) 查询索引(幂等; 部分索引只覆盖真实使用路径)。
    # 4) Lookup indexes (idempotent; partial indexes cover real query paths).
    conn.execute(sa.text(
        "CREATE INDEX IF NOT EXISTS idx_workspace_assets_parent "
        "ON workspace_assets (parent_asset_id) WHERE parent_asset_id IS NOT NULL"))
    conn.execute(sa.text(
        "CREATE INDEX IF NOT EXISTS idx_workspace_assets_source_module "
        "ON workspace_assets (source_module)"))
    conn.execute(sa.text(
        "CREATE INDEX IF NOT EXISTS idx_workspace_assets_project "
        "ON workspace_assets (project_id) WHERE project_id IS NOT NULL"))


def downgrade() -> None:
    from alembic import op  # type: ignore

    conn = op.get_bind()

    # 回滚只撤销本迁移引入的对象; workspace 三表本体(0003)不动。
    # Rollback removes only objects introduced here; the three workspace
    # tables themselves (0003) are untouched.
    for index in (
        "idx_workspace_assets_project",
        "idx_workspace_assets_source_module",
        "idx_workspace_assets_parent",
    ):
        conn.execute(sa.text(f"DROP INDEX IF EXISTS {index}"))

    conn.execute(sa.text(
        f"ALTER TABLE workspace_assets DROP CONSTRAINT IF EXISTS {PARENT_FK_NAME}"))
    # DROP COLUMN 会连带其上的 FK; 顺序先去 FK 再去列以兼容极端目录状态。
    # DROP COLUMN carries the FK with it; drop the FK first anyway to be
    # robust against unusual catalog states.
    for column in ("parent_asset_id", "project_id", "source_module"):
        conn.execute(sa.text(f"ALTER TABLE workspace_assets DROP COLUMN IF EXISTS {column}"))

    # kind CHECK 还原为 5 类(0003 形态)。必须 NOT VALID: 表里可能已存在
    # 7 类形态下写入的 accompaniment/motion 行, 带 NOT VALID 重建约束可跳过
    # 既有行校验(降级成功、用户数据不破坏), 新写入仍受 5 类约束 — 这是
    # 数据保全与约束还原之间的诚实折衷; 自托管者清掉超集行后可手工
    # VALIDATE CONSTRAINT 恢复完全校验。
    # Restore the kind CHECK to the 5-value (0003) shape. NOT VALID is
    # mandatory here: rows written under the 7-kind shape (accompaniment /
    # motion) may exist, and a plain ADD CONSTRAINT would validate them and
    # fail — NOT VALID skips validation of EXISTING rows (downgrade succeeds,
    # user data survives) while still enforcing the 5 kinds on NEW writes.
    # Self-hosters can delete the supersets and run VALIDATE CONSTRAINT to
    # restore full validation.
    for name in _kind_check_names(conn):
        conn.execute(sa.text(f"ALTER TABLE workspace_assets DROP CONSTRAINT IF EXISTS {name}"))
    conn.execute(sa.text(
        f"ALTER TABLE workspace_assets ADD CONSTRAINT {KIND_CHECK_NAME} "
        f"{_kind_check_sql(OLD_KINDS)} NOT VALID"))
