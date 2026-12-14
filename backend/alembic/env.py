"""Alembic environment for ViolinSense migrations.

修复交付缺口: V0.4 脚手架缺少 env.py, `alembic upgrade head` 无法运行。
约定(与 alembic.ini 一致): 必须从仓库根目录执行, script_location =
backend/alembic, prepend_sys_path = . ; 目标库 DSN 优先取 DATABASE_URL
环境变量, 未设置时回退 ini 中的本地占位值(永不提交真实凭据)。

Alembic runtime bootstrap. Run from the repository root:
    DATABASE_URL=postgresql://... alembic -c backend/alembic.ini upgrade head
The migration 0001 executes app/database/schema.sql verbatim, so schema
changes stay single-sourced there.
"""
from __future__ import annotations

import os
import sys
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import create_engine, pool

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# 让 `from backend...` 与迁移脚本中的相对路径在任意调用点都可用
REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

database_url = os.environ.get("DATABASE_URL") or config.get_main_option("sqlalchemy.url")


def run_migrations_offline() -> None:
    context.configure(
        url=database_url,
        target_metadata=None,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = create_engine(database_url, poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=None)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
