# ViolinSense AI Studio

> **开源音乐智能工作站 / Open-source Music Intelligence Workstation**
> 小提琴 · 钢琴 · 吉他 · MusicIR 智能乐谱 · 因果实时伴奏 · 精确 150 分制考级自检 ·
> AI 音频工作站与 DSP · 可复现科研线。
>
> v1.0 · 发布说明: [`docs/RELEASE_NOTES_v1.0.md`](./docs/RELEASE_NOTES_v1.0.md) ·
> English: [`README_EN.md`](./README_EN.md)

**零强制环境变量。零 API key。零遥测。** 什么都不配置也能完整启动
**浏览器本地模式**——你录下的每一个音都留在你自己的机器上。

---

## 一仓一产品, 三种运行模式

| | ① 浏览器本地 / Browser Local | ② 自托管 CPU / Self-host CPU | ③ 自托管 GPU / Self-host GPU |
| :--- | :--- | :--- | :--- |
| **需要什么** | 现代浏览器, 零安装 | Docker Compose(或手动 FastAPI + PostgreSQL) | ② + NVIDIA 驱动 + nvidia-container-toolkit + 自下载权重 |
| **数据库** | IndexedDB(浏览器) | PostgreSQL 16 | PostgreSQL 16 |
| **音高分析 / 练习** | ✓ 浏览器端 YIN DSP | ✓ librosa→pyin + numpy 回退链 | ✓ |
| **乐谱转录 / OMR** | ✗(页面如实显示需自托管) | ✓ Basic Pitch ONNX · Transkun · Audiveris 外部 CLI | ✓(更快) |
| **合奏离线渲染** | 程序化合成(严格区分标注) | ✓ FluidSynth + GeneralUser GS | ✓ |
| **AI 生成(ACE-Step 1.5)** | ✗ | ✓ CPU 异步队列(RTF ≈ 3–5, 非实时, 如实计时) | ✓ RTF 0.35–0.43(A100 实证) |
| **多模态辅导(Qwen2.5-Omni)** | ✗ | ✓ CPU Thinker 路径(反量化 BF16 副本; GPU AWQ 加载受阻 = 已知限制) | 同 CPU 路径(GPU AWQ 待上游解决) |
| **数据位置** | 本机浏览器, 不上传 | 你自己的服务器 | 你自己的服务器 |

GPU 专属能力**从不在浏览器里伪造**——未接入自托管后端时, 相关面板如实显示
"需要自托管", 其余功能照常工作(零环境变量承诺, 降级契约见
`web/src/lib/workspaceClient.ts`)。

## 12 个产品模块

| # | 模块 | 路由 | 一句话说明 |
| :-- | :--- | :--- | :--- |
| 1 | Home Studio | `/` | 总览工作台与全局播放器 |
| 2 | 练习室 Practice | `/practice` | 小提琴 YIN 实时音准 + 揉弦读数 + 长音稳定度 + PCM 录音入库; 钢琴 Web MIDI + CC64 踏板 + Piano Roll; 吉他多调弦 / capo / 和弦图 + Viterbi DP 不可行音检测 |
| 3 | Score Studio 琴谱 | `/scores` | 转录/OMR → 编辑(Undo/Redo、Piano Roll) → MusicXML/MIDI 导出 → FluidSynth 真实离线渲染 |
| 4 | Design Studio 创作 | `/studio` | Design III 外壳: 命令面板、走带条、可调面板、波形画布 |
| 5 | Adaptive Ensemble 合奏 | `/ensemble` | 因果乐谱跟随 + `beat_phase`/`uncertainty`/`safety_pause`; 三模式显式分离(手动/合成测试/真实麦克风) |
| 6 | Performance 舞台演练 | `/performance` | 分段演练与舞台彩排流程 |
| 7 | Exam Academy 考级 | `/exam` · `/exams` | ABRSM 150 分自检 = 六分量精确和(30+30+30+21+21+18); **平台自测, 非官方考级成绩** |
| 8 | AI Maestro 导师 | `/maestro` | 严格依据真实声学测量给处方, 无证据时明示"不会编造数值"; 可选接入 Qwen2.5-Omni 多模态 |
| 9 | AI Music Studio | `/studio-music` | DAW: Song Structure 块、浏览器 DSP(降噪/归一/裁剪)、WAV/LRC/SRT/WebM 导出、ACE-Step 生成队列 |
| 10 | Music Workspace | `/workspace` | 七类资产、版本链、来源模块、统一搜索; PostgreSQL / 浏览器本地双持久层如实标注 |
| 11 | Instrument Doctor 仪器医生 | `/instrument-doctor` | 录音声学提示(SNR/衰减/调音偏差); **不是实体乐器诊断**(响应含 disclaimer) |
| 12 | Motion Studio 动作室 | `/motion` | MediaPipe 姿态/手部关键点(模型资产经 `npm run fetch:motion` 本地获取) |

辅助路由: Model Hub `/models`(引擎注册表, 未配置的 provider 如实显示
`unavailable`)、`/research`(科研线看板)、`/diagnostics`、`/gallery`、`/upload`、
`/story`。

## 截图

均为 Round 6 视觉验收真实页面(chromium 1280×800, loopback 自托管后端在线;
来源与收录规则见 [`docs/assets/README.md`](./docs/assets/README.md)):

| | |
| :--- | :--- |
| ![Home Studio](docs/assets/home.png) | ![Practice Room](docs/assets/practice.png) |
| ![Score Studio](docs/assets/scores.png) | ![Live Ensemble](docs/assets/ensemble.png) |
| ![Exam Academy](docs/assets/exams.png) | ![AI Maestro](docs/assets/maestro.png) |

更多: Model Hub [`docs/assets/models.png`](docs/assets/models.png) ·
AI Music Studio [`docs/assets/studio-music.png`](docs/assets/studio-music.png)。

## 三层架构

```mermaid
flowchart TB
    subgraph L1["第一层 · MusicIR 内核 (musicir/)"]
        IR["MusicIRDocument 统一乐谱表示<br/>MusicXML/MIDI 双向转换 · 可撤销修复审计"]
    end
    subgraph L2["第二层 · 四算法层 (engines/, 纯 Python stdlib + TS 镜像)"]
        EX["VS-Expression<br/>表现力分析: 揉弦/滑音分离"]
        AL["VS-Align<br/>因果在线乐谱跟随"]
        VA["VAGI<br/>谐波竞争音符推断"]
        AR["VS-Arrange<br/>多目标可演奏性编配"]
    end
    subgraph L3["第三层 · 开放模型与引擎 (自行获取, 权重不进 Git)"]
        ACE["ACE-Step 1.5<br/>音乐生成"]
        QWEN["Qwen2.5-Omni<br/>多模态辅导"]
        BP["Basic Pitch<br/>钢琴转录 ONNX"]
        TK["Transkun<br/>钢琴转录"]
        AU["Audiveris<br/>OMR 外部 CLI (AGPL 隔离)"]
        FS["FluidSynth +<br/>GeneralUser GS"]
        MP["MediaPipe<br/>姿态/手部关键点"]
    end
    IR --> EX
    IR --> AL
    IR --> VA
    IR --> AR
    AL -. "合奏/伴奏 (Causal Follower)" .-> FS
    AR -. "编配导出" .-> TK
    EX -. "Maestro 证据" .-> QWEN
    VA -. "转录候选解释" .-> BP
    AU -. "OMR 入口" .-> IR
```

- **第一层** MusicIR: 全仓统一的乐谱文档模型, 所有模块围绕它读写。
- **第二层** 四算法层: 原创算法, 确定性、可复现, 基准正负结果并报
  ([`docs/RESEARCH_ALGORITHMS.md`](./docs/RESEARCH_ALGORITHMS.md))。
- **第三层** 开放模型与引擎: 未配置时如实 `unavailable`, 绝不伪造输出;
  许可证与隔离边界见 [`docs/THIRD_PARTY.md`](./docs/THIRD_PARTY.md)。

## 快速启动

### 模式 ① — 仅浏览器(零安装)

使用 <https://violinsense-ai-studio.pages.dev>, 或本地跑 SPA:

```bash
cd web
npm ci          # 或: npm install
npm run dev     # http://localhost:3000
```

无 `.env`、无 key、无数据库。音频不出本机。(Motion Studio 的 MediaPipe 资产
按需执行 `npm run fetch:motion`。)

### 模式 ② — 自托管 CPU(完整工作室)

```bash
cp deploy/.env.example deploy/.env    # deploy/.env 已 git-ignore; 至少改 POSTGRES_PASSWORD
docker compose -f deploy/docker-compose.yml --profile cpu up -d --build
curl http://localhost:8000/api/v1/health
```

> **UNVERIFIED(如实标注)**: 上述 compose 栈在开发集群上无法执行 docker,
> 已验证的仅到"YAML 结构 + `.env`↔代码读取面双向 AST 对照(L6, 14/14)"这一层;
> **docker 实机构建/实跑未验证**。首次实机构建可能遇到 Debian 包名等一次性
> 修正, 见 [`docs/DEPLOYMENT.md`](./docs/DEPLOYMENT.md) §2。

不用 Docker: `pip install -r backend/requirements.txt` 后
`uvicorn backend.app.main:app --host 0.0.0.0 --port 8000`, 并在 `DATABASE_URL`
里给一个 PostgreSQL DSN(留空 = 内存队列, 如实标注)。CPU 生成走异步队列:
worker 设 `MUSICGEN_DEVICE=cpu`(RTF ≈ 3–5, 非实时)。前端 `cd web && npm run
build` 后由后端直接挂载 `web/dist`, 也可自用 nginx。常驻转录/生成/Omni worker
见 [`docs/DEPLOYMENT.md`](./docs/DEPLOYMENT.md) §2–§3。

### 模式 ③ — 自托管 GPU(生成 + 多模态)

模式 ② **加上**: NVIDIA 主机 + `nvidia-container-toolkit` + 你自行下载的权重
目录(权重永远不随本仓分发):

```bash
docker compose -f deploy/docker-compose.yml -f deploy/docker-compose.gpu.yml \
               --profile gpu up -d --build
# VIOLINSENSE_QWEN_OMNI_PATH / VIOLINSENSE_ACE_STEP_PATH 指向你的权重目录
```

模型与 SoundFont 获取方式(ACE-Step 1.5、Qwen2.5-Omni-7B-AWQ + CPU 反量化
副本、GeneralUser-GS.sf2、SHA256 锁定流程):
[`docs/DEPLOYMENT.md`](./docs/DEPLOYMENT.md) §5。
已实证状态: ACE-Step GPU RTF 0.35–0.43 / 峰值 10.5 GiB(A100); Qwen2.5-Omni
当前走 CPU 反量化 Thinker 路径, **GPU AWQ 加载受阻 = 已知限制**, 不降级冒充。

## 验证与测试

```bash
PYTHONPATH=. pytest backend/tests -q                     # 后端引擎/API/契约测试
PYTHONPATH=. python3 -m unittest discover -s tests -v    # 纯 stdlib 引擎回归
cd web && npm test                                       # 前端单测
cd web && npm run build && npm run lint                  # tsc + 生产构建
```

当前状态与 25 项 skip 台账(逐项归类, 无一例失败伪装):
[`docs/TESTING.md`](./docs/TESTING.md)。

## 文档地图

| 文档 | 内容 |
| :--- | :--- |
| [`docs/RELEASE_NOTES_v1.0.md`](./docs/RELEASE_NOTES_v1.0.md) | v1.0 能力、已知限制(如实)、科研正负结果、证据索引 |
| [`docs/DEPLOYMENT.md`](./docs/DEPLOYMENT.md) | 自托管 CPU/GPU/Slurm 部署、模型资产 SHA256 锁定、环境变量对照 |
| [`docs/DEPLOY.md`](./docs/DEPLOY.md) | Cloudflare Pages 纯静态部署(公开体验版) |
| [`docs/POSTGRES.md`](./docs/POSTGRES.md) | PostgreSQL 初始化、alembic 迁移链 0001→0007、备份恢复 |
| [`docs/api.md`](./docs/api.md) | REST API 端点总表(由 openapi.json 生成) |
| [`docs/API_CONTRACT.md`](./docs/API_CONTRACT.md) | API 语义契约: 幂等、取消、健康探针、诚实降级 |
| [`docs/RESEARCH_ALGORITHMS.md`](./docs/RESEARCH_ALGORITHMS.md) | 四条原创算法与复现入口 |
| [`docs/TESTING.md`](./docs/TESTING.md) | 测试入口、退出码纪律、skip 台账 |
| [`docs/THIRD_PARTY.md`](./docs/THIRD_PARTY.md) | 第三方许可证清单与隔离边界 |
| [`CHANGELOG.md`](./CHANGELOG.md) | 版本历史 |
| [`SJTU_INTEGRATION.md`](./SJTU_INTEGRATION.md) | 研发集群(Slurm/HPC)接入备忘 — 开源用户自托管不需要 |
| [`AGENTS.md`](./AGENTS.md) | 贡献者工程约定(人类与 AI) |

## 许可证

仓库代码: MIT(见 `LICENSE`)。第三方组件及其隔离边界(AGPL Audiveris 仅作外部
CLI、LGPL FluidSynth 仅作系统动态库、Apache-2.0/Qwen 系模型、MediaPipe)逐项
列于 [`docs/THIRD_PARTY.md`](./docs/THIRD_PARTY.md)。模型权重与 GeneralUser GS
声音字体在部署时自行下载、SHA256 锁定, 永不入库。
