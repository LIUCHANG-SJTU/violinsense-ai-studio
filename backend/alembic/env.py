"""Alembic environment for ViolinSense migrations.

修复交付缺口: V0.4 脚手架缺少 env.py, `alembic upgrade head` 无法运行。
约定: alembic.ini 的 script_location 锚定 %(here)s(见 R6 修复), 因此
`alembic -c backend/alembic.ini upgrade head` 从任意 CWD 执行均可;
仓库根仍由本文件显式插入 sys.path(Path(__file__).parents[2]), 不依赖
调用目录。目标库 DSN 优先取 DATABASE_URL 环境变量, 未设置时回退 ini 中
的本地占位值(永不提交真实凭据)。

Alembic runtime bootstrap. Run from any CWD via the ini-anchored
script_location (R6 fix):
    DATABASE_URL=postgresql://... alembic -c backend/alembic.ini upgrade head
The repository root is inserted into sys.path here via Path(__file__),
never derived from the caller's directory.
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

# 极简 alembic.ini 可能没有 [formatters]/[handlers]/[loggers] 段 —
# fileConfig 只在完整日志配置存在时启用, 否则回退 Python 默认日志。
# A minimal alembic.ini may omit the logging sections; enable fileConfig
# only when they exist, falling back to default logging otherwise.
if config.config_file_name is not None:
    try:
        fileConfig(config.config_file_name)
    except (KeyError, ValueError, RuntimeError):
        pass  # ini lacks logging sections — default logging is fine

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
