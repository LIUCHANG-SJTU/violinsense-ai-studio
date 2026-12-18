# ViolinSense AI Studio — 部署指南 / Deployment Guide

> 范围声明 / Scope: V1.0 工作流 O(Self-hosted Platform) 新增文档。配套文件:
> `deploy/docker-compose.yml`、`deploy/docker-compose.gpu.yml`、
> `deploy/Dockerfile.backend`、`deploy/Dockerfile.frontend`、
> `deploy/.env.example`、`deploy/smoke.sh`。
>
> **验收分层(如实标注) / Acceptance ladder (label honestly):**
> 1. **配置校验** — `docker compose config` / Python YAML 解析 + AST 对照测试
>    (`backend/tests/test_deploy_config.py`)。本 HPC 集群无 docker CLI, 当前
>    仅完成这一层。
> 2. **实机部署验收** — `deploy/smoke.sh`(compose up → health 200 → down)。
>    需要一台有 docker 的宿主机, 集群上不可执行(见 §4)。
> 3. **功能回归** — `sbatch scripts/align_regression.sbatch` + benchmarks。
>
> 任何报告不得把第 1 层写成第 2 层("配置校验通过" ≠ "实机部署验收通过")。
> Never report tier 1 as tier 2 ("config validation passed" is not "real
> deployment accepted").

---

## 0. 模式矩阵 / Mode Matrix

| 模式 / Mode | 需要 / Requires | 数据库 / DB | GPU 能力 / GPU features | 适合谁 / Who |
| --- | --- | --- | --- | --- |
| ① 浏览器本地 / Browser Local | 现代浏览器, 零安装 | IndexedDB (`web/src/lib/mediaLibrary.ts`) | 无(浏览器端 DSP/程序化合成) | 快速试用, 隐私优先 |
| ② 自托管 CPU / Self-hosted CPU | docker + compose v2 | PostgreSQL 16 | 无(音高/转录/合奏走 CPU) | 个人/小型工作室自托管 |
| ③ 自托管 GPU / Self-hosted GPU | ② + NVIDIA 驱动 + nvidia-container-toolkit | PostgreSQL 16 | Qwen2.5-Omni / ACE-Step 1.5 | 本地音乐生成/辅导 |
| ④ HPC Slurm(本集群) / HPC cluster | Slurm + venv(无 docker) | PostgreSQL 16 (`scripts/pg_verify.sbatch`) | a100 分区 sbatch 训练/推理 | 本项目研发 |

> 如实注: ③ 的 Qwen2.5-Omni **GPU AWQ 加载受阻 = 已知限制**, 当前实证可用
> 路径是 CPU 反量化副本(§5.2); ② 的 ACE-Step CPU 为异步队列(非实时)。

---

## 1. 浏览器本地模式 / Browser Local Mode

零强制环境变量(AGENTS.md #1): 无 `.env`、无 API keys、无云服务也能完整启动。

```bash
git clone <repo> && cd violinsense-ai-studio-main
npm install --prefix web          # 或 cd web && npm ci
npm run dev --prefix web          # http://localhost:3000
```

- 音高分析走浏览器端 DSP, 合成走 Browser Procedural Synth(与 GPU 生成严格区分标注)。
- 数据存 IndexedDB, **不自动上传任何服务器**。
- 升级 / Upgrade: `git pull && npm ci && npm run build`。
- 备份 / Backup: 浏览器媒体库经 UI 导出; IndexedDB 随浏览器 profile 存活。
- 卸载 / Uninstall: 删除仓库目录 + 清浏览器站点数据, 无残留服务。

---

## 2. 自托管 CPU / Self-hosted CPU (docker compose)

> **UNVERIFIED / 未实机验证(如实标注, R7.0 复核)**: 开发集群无 docker,
> 本节 compose 栈的验收止于"配置校验层"(YAML 结构 + `.env`↔代码读取面双向
> AST 对照, `backend/tests/test_deploy_config.py`, L6 14/14)。
> **docker 实机构建与实跑均未执行。** 首次实机构建可能遇到的一次性修正
> 见 §2.1 末尾"已知待验项"。`deploy/smoke.sh` 是实机验收的标准入口。

### 2.1 安装 / Install

```bash
cp deploy/.env.example deploy/.env   # deploy/.env 已被 .gitignore 忽略
vi deploy/.env                       # 至少改 POSTGRES_PASSWORD
docker compose -f deploy/docker-compose.yml --profile cpu up -d --build
curl http://localhost:${BACKEND_PORT:-8000}/api/v1/health
```

- 栈组成: `postgres:16-alpine` + `backend`(deploy/Dockerfile.backend, python:3.12-slim)
  + `frontend`(deploy/Dockerfile.frontend, nginx 1.27 反代 `/api/*`)。
- 建库: 首次启动自动执行 `backend/app/database/schema.sql`(幂等 `IF NOT EXISTS`;
  无 pgvector 时 `music_embeddings` 自动降级 JSONB)。需要语义向量检索时把
  compose 里 postgres 镜像换成 `pgvector/pgvector:pg16`。
- 依赖清单来源: `environments.lock/vsai.txt`(py3.12), 镜像内版本与集群 vsai
  环境逐包一致。镜像含 torch 全家桶(数 GB); 只需 CPU 推理时可在构建前改用
  CPU-only 轮子(`pip install torch --index-url https://download.pytorch.org/whl/cpu`
  后再装其余 pin)。
- 可选常驻转录 worker: `--profile worker`。约束(如实): worker 需要从宿主机只读
  挂载 spotify basic-pitch 源码检出 + ICASSP ONNX 模型(布局见
  `backend/workers/transcribe_worker.py` 的 `BP_SRC` 约定), 且 `DATABASE_URL`
  必须指向 postgres(队列禁静默降级, P0-1.4)。
- 已知待验项(**UNVERIFIED**, 如实): Dockerfile 的 apt 层(`libsndfile1`/`ffmpeg`/`fluidsynth`/
  `libfluidsynth3`)按 Debian bookworm 命名, 尚未在 docker 实机构建上复核 —
  首次实机构建失败时按报错调整包名, 属预期一次性成本。

### 2.1.1 非 Docker 手动部署 / Manual (no Docker) — VERIFIED 路径

集群验收走的就是这条形态(无 docker), 因此它是**验证层次最高**的自托管路径:

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r backend/requirements.txt
export DATABASE_URL=postgresql://violinsense:<pw>@localhost:5432/violinsense
# 留空 DATABASE_URL = 内存队列(功能可用, 如实标注非持久)
uvicorn backend.app.main:app --host 0.0.0.0 --port 8000
cd web && npm ci && npm run build   # 产物 web/dist 由后端直接挂载
```

数据库初始化/迁移/备份见 [`docs/POSTGRES.md`](./POSTGRES.md)。

### 2.1.2 常驻 worker(CPU)/ Resident workers on CPU

队列消费者均为独立进程, 与后端同 `DATABASE_URL`(必须指向 postgres, 队列
禁静默降级):

| Worker | 启动命令 | 关键变量 | CPU 语义(如实) |
| --- | --- | --- | --- |
| 转录(Basic Pitch) | `python -m backend.workers.transcribe_worker` | 需宿主机挂载 basic-pitch 源码检出 + ICASSP ONNX(源码 `BP_SRC` 约定) | ONNX CPU EP, 正常路径 |
| 音乐生成(ACE-Step) | `python -m backend.workers.musicgen_worker` | `MUSICGEN_DEVICE=cpu`(默认 `cuda`, CPU 不设会误判) + `VIOLINSENSE_ACE_STEP_PATH` | **异步队列**, RTF ≈ 3–5, 非实时; 六轮交叉验证(job 51539503) |
| Omni 音频理解 | `python -m backend.workers.omni_worker` | `VIOLINSENSE_OMNI_DEQUANT_DIR`(反量化 BF16 副本, §5.2) | Thinker-only, 常驻加载 ~3min, 单次音频 QA 分钟级; Talker 暂禁 |

> 注意: `MUSICGEN_DEVICE` 不设或设 `cuda` 而主机无 GPU 时, 能力闸门会如实
> 报告不可用/失败 — CPU 自托管必须显式 `MUSICGEN_DEVICE=cpu`
> (R6.5 修正: CPU 异步路径不再被 cuda 硬闸误杀)。

### 2.2 升级 / Upgrade

```bash
# 先备份(见 2.3), 再:
git pull
docker compose -f deploy/docker-compose.yml --profile cpu build
docker compose -f deploy/docker-compose.yml --profile cpu up -d
# 数据库结构变更: schema.sql 幂等可重放; 精确迁移用 alembic:
DATABASE_URL=postgresql+psycopg://violinsense:<pw>@localhost:5432/violinsense \
  alembic -c backend/alembic.ini upgrade head
```

> DSN scheme 提醒(两个消费者两种口径, 如实区分): 应用队列
> `backend/app/database/job_queue.py` 走 `psycopg.connect` 直连 → 用 libpq 原生
> `postgresql://`(compose 内即此口径); alembic 走 SQLAlchemy `create_engine` →
> 只装了 psycopg3 时必须写 `postgresql+psycopg://`, 否则 SQLAlchemy 默认找
> psycopg2 会失败。

### 2.3 备份 / Backup

```bash
# 数据库 / database
docker exec $(docker compose -f deploy/docker-compose.yml ps -q postgres) \
  pg_dump -U violinsense violinsense > backup_$(date +%F).sql
# 用户数据卷(音频/分析结果) / user data volume
docker run --rm -v violinsense_violinsense_data:/data -v "$PWD":/out \
  alpine tar czf /out/violinsense_data_$(date +%F).tgz -C /data .
```

### 2.4 卸载 / Uninstall

```bash
docker compose -f deploy/docker-compose.yml --profile cpu down   # 保数据
docker compose -f deploy/docker-compose.yml --profile cpu down -v  # 连数据卷一起删(不可逆)
```

---

## 3. 自托管 GPU / Self-hosted GPU

> **UNVERIFIED(compose 路径)/ 未实机验证**: GPU override 文件
> (`deploy/docker-compose.gpu.yml`)同样只过到配置校验层。GPU 推理本身的
> **功能层验证状态**(venv + sbatch 直跑形态): GPU 验收以排队作业 
> 51540608(E2E)/51536069(种子复现)终态为准 — 历史轮 job 51499198 
> sacct 终态 FAILED/1:0, 其 RTF 数字无产物绑定, 本文不引用。
> 未验证的是"经 compose 在你的 GPU 宿主机实跑"(docker UNVERIFIED)。
> 上拉起"这一步 — 两者请分开解读。

前置条件(缺任一项时 GPU 声明会让 up 失败 — compose 会报
`could not select device driver "nvidia"`):

1. NVIDIA 驱动
2. `nvidia-container-toolkit`(`/etc/docker/daemon.json` 配
   `"default-runtime": "nvidia"` 后重启 docker)

```bash
docker compose -f deploy/docker-compose.yml \
               -f deploy/docker-compose.gpu.yml \
               --profile gpu up -d --build
```

- **权重不进镜像**: Qwen2.5-Omni / ACE-Step 1.5 目录只读挂载进容器, 用
  `VIOLINSENSE_QWEN_OMNI_PATH` / `VIOLINSENSE_ACE_STEP_PATH` 指向容器内挂载点
  (`model_gateway/qwen_omni.py`、`model_gateway/ace_step.py` 的读取契约)。
  下载与 SHA256 校验见 §5。
- 未挂模型目录时: 这些 provider 在 `/api/v1/models` 里如实显示 `unavailable`,
  栈其余功能不受影响(零强制环境变量)。
- 隔离约束(来自 `environments.lock/README.md`, 勿混装): Qwen2.5-Omni 与
  ACE-Step 各有独立 venv 锁(vsomni/vsace), 自托管单容器同时加载两者时以
  `transformers==4.57.1` 公共区间为准; 冲突时分开容器跑。

### 3.1 能力差异表 / CPU vs GPU capability matrix

| 能力 / Capability | 自托管 CPU | 自托管 GPU | 备注 / Notes |
| --- | --- | --- | --- |
| 音高分析 + 揉弦反馈 (`/api/v1/analysis`) | ✓ | ✓ | librosa→pyin/yin + 纯 numpy 回退链, 纯 CPU |
| FluidSynth 合奏渲染 (`/api/v1/ensemble/*`) | ✓ | ✓ | 需挂载 GeneralUser-GS.sf2(§5) |
| Basic Pitch 转录 (ONNX CPU EP) | ✓ | ✓(更快) | GPU 需 CUDA EP, 无则如实回退 CPU |
| Transkun 钢琴转录适配器 | ✓ | ✓ | MIT, 可选适配器 |
| OMR (Audiveris 外部 CLI) | ✓ | ✓ | AGPL 隔离边界(§7), 不依赖 GPU |
| Qwen2.5-Omni 多模态辅导 | ✓(CPU 反量化, Thinker-only) | ⚠ GPU AWQ 加载受阻(已知限制) | 实际可用路径 = `VIOLINSENSE_OMNI_DEQUANT_DIR` CPU worker(§2.1.2/§5.2); `VIOLINSENSE_QWEN_OMNI_PATH` 仅 preflight |
| ACE-Step 1.5 音乐生成 | ✓(CPU 异步, RTF 3–5) | ✓(GPU 验收作业 51540608 排队中, 终态为准) | `MUSICGEN_DEVICE=cpu\|cuda` + `VIOLINSENSE_ACE_STEP_PATH`; 生成结果按设备如实标注 |
| 编配引擎 (`/api/v1/arrange/*`) | ✓ | ✓ | 三求解器, 纯 CPU |
| Browser Procedural Synth | ✓(本地模式) | ✓ | 与 GPU 生成严格区分标注 |

---

## 4. Slurm/HPC 研发线 / Slurm/HPC research mode

**如实声明: 研发集群不提供 docker, §2/§3 的 compose 路径在集群上不可执行;
集群验收一律走 venv + sbatch。** 本节是研发线备忘, 开源用户自托管不需要
本节; 项目研发集群的具体接入见 [`SJTU_INTEGRATION.md`](../SJTU_INTEGRATION.md)。

```bash
# venv(一次性, 见 environments.lock/README.md 约束 — torch 只走 cu121 索引)
python3 -m venv ~/venvs/vsai
~/venvs/vsai/bin/pip install -r environments.lock/vsai.txt -c environments.lock/vsai.txt

# 后端冒烟(计算节点起 uvicorn + curl /api/v1/health; 末尾 SMOKE_ALL_OK 才算过)
sbatch scripts/smoke_backend.sbatch

# 全量回归(对齐/合奏/Score Studio/FluidSynth + benchmark V1.2/V2)
sbatch scripts/align_regression.sbatch

# 交互式后端(分配内启动; 提交分区按本站配置替换 <cpu-partition>)
salloc -p <cpu-partition> -c 4 --mem=8G -t 01:00:00
PYTHONPATH=$SLURM_SUBMIT_DIR ~/venvs/vsai/bin/uvicorn backend.app.main:app \
    --host 0.0.0.0 --port 8737
# 本地访问: ssh -L 8737:<compute-node>:8737 <cluster-login-host>
curl http://127.0.0.1:8737/api/v1/health
```

- GPU 训练/推理: 走 GPU 分区 + 独立 venv(`vsomni`/`vsace`, 隔离约束见
  `environments.lock/README.md`); 集群 GPU 仅供研发, 生产=用户自托管。
- 升级/备份/卸载: 代码 `git pull` + 按需重建 venv; 数据库备份同 §2.3 的
  `pg_dump`(在分配内跑); 无常驻服务, 无卸载残留。

---

## 5. 模型资源下载与 SHA256 校验 / Model assets & SHA256 verification

**规则: 任何大二进制(声音字体/模型权重)不进 Git, 下载后必须校验 SHA256 才可挂载。**
**Rule: big binaries never enter Git; verify SHA256 before mounting.**

锁定文件模式(参照 `engines/synthesis/soundfont.lock.json`):
`{name, version, source, size_bytes, sha256, license, stored_at}`。

当前已锁定的资源 / Currently locked asset — GeneralUser GS 声音字体:

| 字段 | 值 |
| --- | --- |
| name | `GeneralUser-GS.sf2` |
| source | `https://github.com/mrbumpy409/GeneralUser-GS` (raw via gh api) |
| size_bytes | `32319396` |
| sha256 | `9575028c7a1f589f5770fccc8cff2734566af40cd26ed836944e9a5152688cfe` |
| license | GeneralUser GS license — royalty-free use and redistribution (S. Christian Collins) |
| stored_at | `~/violinsense/assets/soundfonts/GeneralUser-GS.sf2`(仓库外, 32MB 不进 Git) |

```bash
# 校验 / verify (any one):
sha256sum GeneralUser-GS.sf2          # 人工比对 lock 值
python3 -c "import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],'rb').read()).hexdigest())" \
    GeneralUser-GS.sf2
# scripts/align_regression.sbatch Stage 5 已内置同一校验(SF2_LOCK_VERIFIED)。
```

校验通过后设 `VIOLINSENSE_SOUNDFONT_PATH`(+ 容器场景按
`deploy/docker-compose.yml` 的注释行挂载)。

### 5.1 模型权重获取方式 / How to obtain model weights

**写获取方式, 不内嵌权重直链** — 请一律从上游官方发布页下载, 下载后按
§5 的 lock 模式补 `sha256`/`size_bytes` 记录再挂载; 未锁定就挂载属于违反
证据纪律。参考脚本: `scripts/download_models.sbatch` /
`scripts/verify_downloaded_models.sbatch`(校验逻辑可脱离集群复用)。

| 模型 | 上游 / Upstream | 获取方式 | 挂载变量 | 版本注意(如实) |
| --- | --- | --- | --- | --- |
| ACE-Step 1.5 | `ACE-Music/ACE-Step-1.5`(MIT; 上游分发页在 HuggingFace/ModelScope) | 从上游发布页下载完整 checkpoint 目录 | `VIOLINSENSE_ACE_STEP_PATH` | 自托管单容器与 Omni 并载时以 `transformers==4.57.1` 公共区间为准(§3 隔离约束) |
| Qwen2.5-Omni-7B | `QwenLM/Qwen2.5-Omni`(Apache-2.0/Qwen) | 下载 AWQ 量化版权重目录; 另按 §5.2 制作 CPU 反量化副本 | `VIOLINSENSE_QWEN_OMNI_PATH`(preflight)/ `VIOLINSENSE_OMNI_DEQUANT_DIR`(worker 实用) | **GPU AWQ 加载断言失败 = 已知限制(Blocked)**; 实际可用路径 = CPU 反量化 Thinker-only |
| GeneralUser GS 声音字体 | `mrbumpy409/GeneralUser-GS` | 上游 repo raw 下载(32MB) | `VIOLINSENSE_SOUNDFONT_PATH` | lock 值见上表, royalty-free 可再分发 |
| MediaPipe 视觉资产 | `google-ai-edge/mediapipe`(Apache-2.0) | **前端浏览器侧**, 非 GPU 主机: `cd web && npm run fetch:motion` | 无需环境变量(落 `web/` 本地资产) | 模型资产不进 Git, 由脚本拉取 |

### 5.2 Qwen2.5-Omni CPU 反量化副本 / CPU dequantized copy

如实背景: Qwen2.5-Omni-7B **AWQ 权重在 GPU 上加载断言失败**(R6.4 能力矩阵,
Blocked, 待上游/驱动侧解决), 当前**唯一实证可用**路径是把 AWQ 权重手动
反量化成 BF16 副本后在 CPU 上跑 Thinker(音频理解→文本):

- 副本规格: ~21GB、六分片 safetensors; 产物 SHA256 索引在案(锁定纪律同 §5)。
- worker 读取点: `backend/workers/omni_worker.py` → 环境变量
  `VIOLINSENSE_OMNI_DEQUANT_DIR`(缺省 `~/violinsense/incoming/Qwen2.5-Omni-7B-AWQ-dequant-bf16`,
  可覆盖)。
- 诚实边界: Thinker 路径 only(Talker 音频输出暂禁); 常驻加载 ~3min,
  单次音频问答分钟级 → 异步队列语义, 不承诺实时; `torch<2.6` 的
  `torch.load` 有受控 shim(仅放行本地 SHA256 基线在案的信任文件, 仅限
  worker 进程内)。
- 反量化本身是一次性离线步骤: 在装有 `autoawq`/`transformers` 的环境里
  load AWQ → save_pretrained BF16; 产出手动核对分片数与 SHA256 后登记。

---

## 6. 健康检查端点 / Health endpoints

| 端点 | 语义 | 通过标准 |
| --- | --- | --- |
| `GET /api/v1/health` | 版本 + 可用音高引擎列表 | HTTP 200 且 JSON 含 `version`、`engines`; 路径 = `config.API_PREFIX` 常量 `/api/v1` |
| `GET /api/v1/models` | 引擎注册表: 本部署此刻真正能跑什么(providers/adapters) | HTTP 200; 未配置的 provider 如实显示 `unavailable`, 不虚报 |

`deploy/smoke.sh` 实机验收 = compose up + `health`/`models`/前端首页/SPA 深链
四项 200 + down 清理。功能质量验收(转录误差/对齐 F1 等)不在冒烟范围,
走 `benchmarks/` 与 `scripts/align_regression.sbatch`。

---

## 7. 第三方许可证清单与隔离边界 / Third-party licenses & isolation

明细表见 [`docs/THIRD_PARTY.md`](./THIRD_PARTY.md); 部署视角的关键边界:

| 组件 | 许可证 | 隔离边界 / Isolation boundary |
| --- | --- | --- |
| Audiveris (OMR) | **AGPL-3.0** | 仅作**外部 CLI** 调用(`engines/omr/audiveris_adapter.py`), 不链接进后端进程, 不打进镜像, 不随之再分发 — AGPL 不传染本仓代码。自托管者自行安装 JVM+Audiveris 或完全不用(功能如实降级)。 |
| Transkun | MIT | 可选适配器, 仓库内集成代码为本仓 MIT/同仓许可。 |
| Basic Pitch (Spotify) | Apache-2.0 | pip 可装或挂载源码检出(worker 场景), 不进 Git。 |
| FluidSynth | LGPL-2.1 | 系统动态库(apt 层), 经 ctypes dlopen, 未静态链接。 |
| MediaPipe (tasks-vision) | Apache-2.0 | 浏览器侧姿态/手部关键点; 视觉模型资产经 `npm run fetch:motion` 本地拉取, 不进 Git、不进镜像。 |
| GeneralUser GS 声音字体 | Royalty-free redistribution (S. Christian Collins) | 32MB 不进 Git; SHA256 锁定见 §5。 |
| Qwen2.5-Omni / ACE-Step 1.5 | Apache-2.0/Qwen; MIT (ACEStep) | 权重自下载, 不随镜像再分发。 |

---

## 8. 环境变量对照表 / Environment variable cross-reference

模板: `deploy/.env.example`(变量 → 真实读取位置, 由
`backend/tests/test_deploy_config.py` AST 双向核对防漂移)。

| 变量 | 读取点 / Reader | 默认 / Default |
| --- | --- | --- |
| `VIOLINSENSE_DATA_DIR` | `backend/app/config.py` | `<repo>/data`(容器内 `/app/data`) |
| `VIOLINSENSE_CORS_ORIGINS` | `backend/app/config.py` | `localhost:3000,5173,4173` |
| `VIOLINSENSE_MAX_UPLOAD_MB` | `backend/app/config.py` | `50` |
| `VIOLINSENSE_A4_HZ` | `backend/app/config.py` | `440` |
| `DATABASE_URL` | `backend/app/database/job_queue.py`, `backend/alembic/env.py` | 空 → 内存队列; compose 内固定指向 postgres 服务 |
| `VIOLINSENSE_SOUNDFONT_PATH` | `backend/app/api/ensemble_instruments.py` | `~/violinsense/assets/soundfonts/GeneralUser-GS.sf2` |
| `VIOLINSENSE_SF2` | `engines/synthesis/fluidsynth_adapter.py`(同一字体的历史名) | 空 → 必须传 sf2_path |
| `VIOLINSENSE_OMR_MAX_UPLOAD_MB` | `backend/app/api/omr.py` | `30` |
| `VIOLINSENSE_QWEN_OMNI_PATH` | `model_gateway/qwen_omni.py` | 空 → provider `unavailable` |
| `VIOLINSENSE_ACE_STEP_PATH` | `model_gateway/ace_step.py` | 空 → provider `unavailable` |
| `API_PREFIX` | **非环境变量** — `config.py` 冻结常量 `/api/v1` | nginx 反代/healthcheck/smoke.sh 均按此常量对齐 |
| `POSTGRES_PASSWORD` / `POSTGRES_PORT` / `BACKEND_PORT` / `FRONTEND_PORT` / `VITE_API_BASE_URL` | 仅 compose/Dockerfile 消费 | 见 `deploy/.env.example` §[D] |
| `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` / `GEMINI_API_KEY` | `model_gateway/gateway.py`(服务端 BYOK) | 空 → provider `unavailable`; 严禁进 `VITE_*`/浏览器 |
