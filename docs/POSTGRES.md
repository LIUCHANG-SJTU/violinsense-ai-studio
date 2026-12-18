# PostgreSQL 指南 / PostgreSQL Guide

> 范围 / Scope: R7.0-C 新增。覆盖自托管 PostgreSQL 的初始化、alembic 迁移链
> (0001→0007)、备份与恢复。DSN 口径差异(两种消费者)见 §2;Docker Compose 场景
> 的栈组成见 [`DEPLOYMENT.md`](./DEPLOYMENT.md) §2(compose 实机 **UNVERIFIED**
> 标注同样适用于本文档的容器命令;裸 psql/pg_dump/alembic 命令为标准工具用法)。

## 1. 初始化 / Initialization

### 1.1 建库 / Create database

```bash
# 服务器侧(超级用户或管理角色)
createuser -P violinsense          # 设密码
createdb -O violinsense violinsense
```

Docker Compose 场景无需手工建库:`deploy/docker-compose.yml` 的 postgres 服务
以 `POSTGRES_USER/POSTGRES_PASSWORD/POSTGRES_DB` 自动初始化,并把
`backend/app/database/schema.sql` 挂到 `docker-entrypoint-initdb.d/` 首次启动
自动执行(幂等 `IF NOT EXISTS`)。

### 1.2 Schema 两条路径 / Two schema paths(二选一, 语义等价)

| 路径 | 命令 | 适用 |
| --- | --- | --- |
| A. schema.sql 直灌 | `psql "$DATABASE_URL" -f backend/app/database/schema.sql` | 全新库、快速起步;幂等可重放 |
| B. alembic 迁移 | `alembic -c backend/alembic.ini upgrade head` | 需要精确版本链/增量升级(§3) |

- pgvector:`schema.sql` 对缺 pgvector 的实例优雅降级
  (`music_embeddings` 回退 JSONB)。需要语义向量检索时使用
  `pgvector/pgvector:pg16` 镜像或自行 `CREATE EXTENSION vector`。
- schema.sql 与 alembic 0001 起点一致;混用场景(先 A 后 B)alembic 需
  `alembic stamp head` 对齐版本戳,避免重复执行已存在的对象。

## 2. DSN 口径 / DSN schemes(两种消费者, 如实区分)

| 消费者 | 驱动 | DSN scheme |
| --- | --- | --- |
| 应用队列 `backend/app/database/job_queue.py`(psycopg 直连) | psycopg3 | `postgresql://user:pw@host:5432/violinsense`(libpq 原生) |
| alembic `backend/alembic/env.py`(SQLAlchemy engine) | SQLAlchemy | 只装 psycopg3 时必须写 `postgresql+psycopg://...` |

`DATABASE_URL` 留空 = 内存队列(功能可用、重启即失, 前端如实标注);自托管
持久化必须配置。队列对挂死连接有 `statement_timeout = 30s` 防护(R6.5)。

## 3. Alembic 迁移链 / Migration chain (0001 → 0007)

| 版本 | 内容 / Content |
| --- | --- |
| `0001_initial_v04` | 初始 schema:jobs 队列 + 用户资产表(PostgreSQL + pgvector 起点) |
| `0002_lease_ownership` | `inference_jobs` 增 `idempotency_key` + `lease_token`(幂等去重与 worker 租约) |
| `0003_workspace_tables` | Music Workspace 统一持久化表(V1.0 工作流 N) |
| `0004_score_studio_job_types` | `job_type` CHECK 扩充 `omr` + `piano_transcription` |
| `0005_workspace_asset_interop` | workspace 资产互通:kind 扩充、版本链(ancestors CTE 环防御)、来源模块、项目归属 |
| `0006_musicgen_job_type` | `job_type` 扩充 `musicgen`(ACE-Step 生成队列) |
| `0007_omni_job_type` | `job_type` 扩充 `omni`(Qwen2.5-Omni 音频理解队列) |

```bash
# 升级到最新
DATABASE_URL=postgresql+psycopg://violinsense:<pw>@localhost:5432/violinsense \
  alembic -c backend/alembic.ini upgrade head

# 查看当前版本 / 当前链
alembic -c backend/alembic.ini current
alembic -c backend/alembic.ini history

# 全新库端到端验证(研发线已复跑 rc=0): upgrade head 后 /api/v1/health 200
```

说明:`script_location` 以 `%(here)s` 锚定 `backend/`(R6 修正), 任意 CWD
调用均可。

## 4. 备份 / Backup

```bash
# 4.1 逻辑备份(推荐, 标准工具)
pg_dump -Fc -U violinsense violinsense > violinsense_$(date +%F).dump

# Docker Compose 场景(UNVERIFIED 容器命令, 工具语义为标准用法)
docker exec $(docker compose -f deploy/docker-compose.yml ps -q postgres) \
  pg_dump -Fc -U violinsense violinsense > violinsense_$(date +%F).dump

# 4.2 用户数据卷(音频/分析结果/渲染缓存 — 与库分开备份)
docker run --rm -v violinsense_violinsense_data:/data -v "$PWD":/out \
  alpine tar czf /out/violinsense_data_$(date +%F).tgz -C /data .
```

- 备份策略建议:每日 `pg_dump -Fc` + 保留 N 份轮转;`DATA_DIR` 卷另做周期快照。
- 验证备份可用:`pg_restore --list` 能列出目录即结构完好;定期做一次
  恢复演练(§5)才算闭环。

## 5. 恢复 / Restore

```bash
# 5.1 全库恢复(custom 格式)
createdb -O violinsense violinsense_restored
pg_restore -U violinsense -d violinsense_restored violinsense_2026_12_18.dump

# 5.2 原地恢复(库已丢, 重建后灌入)
psql -U postgres -c "CREATE USER violinsense WITH PASSWORD '<pw>';"
createdb -O violinsense violinsense
pg_restore -U violinsense -d violinsense violinsense_2026_12_18.dump
# 结构若有缺口, 再补: alembic upgrade head(幂等)

# 5.3 数据卷恢复
docker run --rm -v violinsense_violinsense_data:/data -v "$PWD":/in \
  alpine sh -c "cd /data && tar xzf /in/violinsense_data_2026_12_18.tgz"
```

- 恢复后核对:`GET /api/v1/health` 200 且 `database` 状态正常;
  `/workspace` 资产计数与备份前一致。
- 卸载:`docker compose --profile cpu down`(保数据)/ `down -v`
  (连 `pgdata` 与数据卷一起删, **不可逆**)。

## 6. 研发线验证入口(参考)/ Research-line verification

- `scripts/pg_verify.sbatch` — 作业私有 PG 实例起停 + 迁移链验证。
- `backend/tests/` L2 真 PG 套件(32 项, job 51481710)— 迁移链 0001→0007
  全新库 rc=0;workspace PG 层 23 项 skip 台账见 `docs/TESTING.md §6`。
- **如实边界**:以上验证均为作业级(短生命周期)PG 实例;compose postgres
  服务的长期运行形态未验证(随 docker UNVERIFIED 项)。
