# Release Notes — ViolinSense AI Studio v1.0.0-rc1

> **SUPERSEDED / 已被取代(R7.0-C)**: 本文件为 rc1 阶段历史记录,保留不删
> (证据链)。当前权威版本 = [`RELEASE_NOTES_v1.0.md`](./RELEASE_NOTES_v1.0.md)
> (补齐 R6.4–R6.6 增量与本线交付工程)。文中 `docs/screenshots/` 已迁移至
> [`docs/assets/`](./assets/)。

- 日期 / Date: 2026-12-17
- 基线 / Tree: `integration/v04-verified` @ **`3213567`**(R5 终验定版)+ R6 发布工程
  分支增量;发布提交 SHA 以仓库分支 `r6-agent-d-p3p5` 为准,由主代理合入时绑定。
- 性质 / Status: **rc**(release candidate)— 功能面冻结,已知限制如实列于 §4;
  Cloudflare Pages 实机部署状态 `PENDING_PI`(见 [`DEPLOY.md`](./DEPLOY.md) §4)。
- 前一版本 / Supersedes: V0.4(见 [`CHANGELOG.md`](../CHANGELOG.md))

---

## 1. 一仓四形态 / Four forms

| 形态 | 内容 | 状态 |
| --- | --- | --- |
| **ViolinSense Web**(公开体验版) | 纯静态 SPA,Cloudflare Pages 托管,Browser Local Mode 全功能;服务端专属能力如实显示自托管要求 | 产物+配置就绪;线上站点在线但服务**旧 V0 构建**(2026-12-18 实测),需按 [`DEPLOY.md`](./DEPLOY.md) 重部署 → `PENDING_PI(重部署)` |
| **ViolinSense Studio**(自托管完整版) | SPA + FastAPI + PostgreSQL(+可选 GPU):持久工作区/转录队列/合奏渲染/OMR/编配/Academy | 自托管 compose 配置验收 L6 层 14/14;docker 实机未验(§4.1) |
| **ViolinSense Research**(科研线) | `engines/` + `benchmarks/`:VS-Align V3 / VAGI / VS-Arrange / VS-Expression / Transcribe V1.2 | 正负结果并报(§3) |
| **ViolinSense Academy**(教学线) | 证据闸门练习系统:无测量不出任务;ABRSM 自测显式标注"非官方" | 40 测试 + E2E 全绿 |

## 2. 产品能力 / Product capabilities

全部能力经 QA 矩阵(job **51481710**, 八层 overall_rc=0)或专项 E2E 验证;
标注 = 平台自测,**非官方考级成绩**。

### Score Studio(智能乐谱工作站)
- 三段闭环:转录/OMR(Basic Pitch · Transkun 真权重推理 · Audiveris 外部 CLI)→
  编辑(Undo/Redo、纯声部编辑、Piano Roll、三版本对照 Original/Enhanced/User)→
  输出(MusicXML/MIDI 导出、FluidSynth 真实离线渲染 WAV、服务器编排)。
- 真实产物链:OMR 156 音符真样例识别、Transkun 真实推理 E2E(job 51481525 rc=0)。
- 诚实降级:渲染引擎/SoundFont 缺失时后端显式 503,前端如实展示而非伪造。

### Workspace(资产互通)
- 七类资产、版本链(ancestors CTE 环防御)、来源模块、项目归属、统一搜索、
  consent 门控;双持久层如实标注:PostgreSQL(自托管)或浏览器本地(503 降级)。
- 32 项真 PG 测试(job-private PG, 51481710)+ 10 项浏览器冒烟(51481526 rc=0)。

### Ensemble(自适应合奏)
- 因果跟随 + beat_phase/uncertainty/safety_pause 状态;9 音自适应合奏全流程 E2E:
  committed 单调、无重触、零残留、零页面异常(job 51481710 L4b rc=0)。
- 三模式显式分离(Manual Trigger / Synthetic Test / Real Microphone),页面明示
  "不替代真实房间声学基准"。

### Practice / 多乐器练习
- 小提琴 YIN 实时音准+揉弦读数、长音稳定度、PCM 录音入库;钢琴 Web MIDI +
  CC64 踏板 + Piano Roll;吉他多调弦/capo/和弦图 + Viterbi DP 不可行音检测。
- ABRSM 150 分自检 = 六分量精确和(30+30+30+21+21+18),显式"未入分"守卫,
  零伪造历史。

### AI Maestro(证据导师)
- 严格依据真实声学测量给处方,无证据时明示"不会编造你的音准或揉弦数值";
  接入自托管 Qwen2.5-Omni 后升级为多模态对话(可选,无密钥时如实 unavailable)。

### AI Music Studio(DAW)
- Song Structure 块、浏览器 DSP(降噪/归一/裁剪)、WAV/LRC/SRT/WebM 导出;
  Browser Procedural Synth 与 ACE-Step GPU 生成严格区分标注,GPU 队列
  提交失败/未配置时给出自托管要求文案。
- **R6.4 全链接线**(F/G 线, `415ce40`):浏览器 → POST generate → PG 队列 →
  GPU/CPU worker(**真实 ACE-Step 推理**)→ WAV → 试听/下载/Workspace;
  缺环境即诚实 RuntimeError(lease 失败路径), 输出验收 = 有限值 + 非静音。

### 双模型能力矩阵(R6.4 实证, 如实)

| Provider | 路径 | 状态 | 证据 |
| --- | --- | --- | --- |
| ACE-Step 1.5 | GPU(A100) | **验收进行中** — 51540608/51536069 排队终态为准(历史轮 51499198 sacct FAILED, 不引用) | GPU 验收 job **51540608** |
| ACE-Step 1.5 | CPU | **Functional-async** — RTF 3.15–5.30(六轮交叉验证;队列异步语义, 非实时) | CPU pilot job **51539503** |
| Qwen2.5-Omni | CPU | **Functional** — 音频理解中文输出实证;Thinker 路径;**Talker 暂禁**(CPU 反量化绕开 AWQ 加载) | R6.4 F 线 |
| Qwen2.5-Omni | GPU(AWQ) | **Blocked** — AWQ 加载断言失败(CPU 反量化为当前绕行路径, 非 GPU 修复) | R6.4(GPU 线待解) |

生成产物均为真实推理输出(有限值 + 非静音验收契约), 与 Browser Procedural
Synth 严格区分标注。

### Design III
- 11 页 + AudioToolsPanel 仪器面板化 + shell 组件(命令面板/走带条/可调面板/
  波形画布);24 条路由 dark/light 双主题浏览器验收(job 51477020)。

## 3. 科研线结果(正负并报 / Research results, incl. negative results)

科研记录**不作美化**;负结果与正结果同等入档,冻结协议与原始报告在
`benchmarks/results/`。

### 3.1 VS-Align V3(结构先验 + 自适应重定位 + 校准置信)— 混合结果
- **正**:真实 Matchmaker 数据 BWV862(快板前奏曲):committed MAE **0.305 beats**
  (acc@0.5 0.858)vs V2.2 beam **20.093**(0.364,59 次错误重定位 → 29)。
  jobs 51477177(合成)/ 51477256(真实)。
- **负结果(保留)**:batik Mozart 两乐章(KV279-3 / KV280-1)V3 0.88–1.30 vs
  V2.2 **0.13–0.18** — V3 显著更差。消融定位两个机制性代价:结构先验在重复音型
  密集段落触发"重访旧地"误判(no_struct 恢复到 0.45/0.27)与 HOLD/否决保守性
  (false_hold 0.23)。默认参数未对真实数据调参(事先声明)。

### 3.2 VAGI(谐波图 + NNLS 模板拟合)— TEST 负结果
- 两阶段协议(DEV 冻结 → TEST 单次):**TEST onset F1 vagi_full 0.707 <
  bp_tuned 0.864**;DEV 阶段 on-off F1 优势(0.21 vs 0.29 反例)未迁移。
  jobs 51476702 / 51477025。
- 如实结论:V1.3 频谱融合不以精度为卖点;当前价值 = **逐候选解释性与
  不确定性层**。MAESTRO 真实数据层出口 BLOCKED(集群无外网出口)。
- 边界:数据层为 FluidSynth 真实 SF2 渲染(合成音频,非真实录音);
  Transkun 为钢琴模型,小提琴 clip 属 out-of-domain,如实报告。

### 3.3 VS-Expression(表现力分析)— 正负并报
- 7 处引擎根因修复(坐标系/SNR 绝对地板/滑音窗重定义/斜率符号归类/FFT 消偏/
  帧重叠方差/tracker 时间轴锯齿),35 项严格测试全绿;真实 MTG Vibrato 层(AGPL):
  DEV 揉弦 F1 0.80、**TEST F1 0.909(P=1.0)**。jobs 51480112 / 51480181。
- 修正记录:乐谱条件修正消除了真实录音的**整八度陷阱**(5.58 音分 vs
  无条件 1195.8 音分)— 该陷阱本身曾是产品语义缺陷,如实留档;
  A3 消融 = FFT 细化已承担八度职能(如实)。

### 3.4 VS-Arrange(多目标可演奏性编配)
- 429-run 基准:多目标 vs dp 基线 — 可演奏性代价 **20.7 vs 41.1**、交错
  **0.128 vs 0.231**、违规率 0.462 vs 0.513(违规全部来自构造性不可满足输入,
  如实);难度分 = heuristic 标签(非测量值,如实标注)。job 51477287。

### 3.5 ViolinSense-Transcribe V1.2(协议修正后 LOCKED TEST)
- **V1.1 指标作废**(mir_eval 需 Hz 而非 MIDI 编号 + 琶音 GT 错误)。
  修正协议 LOCKED TEST:D onsetF1 = **0.968** vs A = 0.763(+20.5 点),
  FP 2 vs 16,R = 1.0;7 项协议回归测试锁定。

## 4. 已知限制与阻塞(如实 / Known limitations & blocked)

1. **docker compose 实机未验证** — 集群无 docker。已验证:compose YAML 结构、
   `.env` ↔ 真实读取面双向对照(L6, 14/14)、镜像构建契约。自托管者首跑可能
   遇 Debian 包名一次性修正(DEPLOYMENT.md §2.1 如实声明)。
2. **实体 MIDI 硬件在环未验证** — WebMIDI 仅 UI 冒烟;集群无 MIDI 设备。
3. **真实麦克风采集在环未验证** — E2E 用合成音频;getUserMedia→AudioWorklet
   真链路需用户实机验证。
4. **GPU 线如实状态(R6.4)** — ACE-Step GPU 冒烟已过(job 51499198, RTF
   GPU 验收进行中(排队作业 51540608), 历史 FAILED 轮数字已撤),CPU 路径 Functional-async(RTF 3.15–5.30);
   Qwen2.5-Omni CPU 音频理解 Functional(Thinker 路径,中文输出实证),
   **Omni GPU(AWQ)加载断言失败 → Blocked**,Talker 暂禁;ACE 真实 E2E
   等待 GPU 作业排到后执行。GPU 不可达时产品侧如实 unavailable,不降级冒充。
5. **生产 PG 长运行形态未验证** — L2 用作业私有 PG 实例验证语义与迁移链,
   compose postgres 服务的长期运行属 §4.1 docker 阻塞。
6. **公开 Web 无后端** — 转录/OMR/GPU 生成/Maestro 多模态在 pages.dev 上
   如实显示自托管要求;浏览器本地能力( tuner/练习/乐谱编辑/考级自检/程序化
   合成/DSP)全可用。
7. 集群环境已知问题(计算节点 python 3.6 → 全走 venv;驱动 545 → cu121 轮子)
   见 TODO.md Known Issues。

## 5. 证据索引 / Evidence index

| 证据 | 内容 | 引用 |
| --- | --- | --- |
| job 51481710 | QA 矩阵八层 @ `d9eb296`(R5 终验):L1a 471/25 skip、L1b 24/24、L1c 93/93、L2 32/32、L3 dist、L4a 6/6 + L4b 9/9、L5 渲染、L6 14/14、L7 50、L8 卫生,overall_rc=0 | ACCEPTANCE.md |
| job 51496843 | **R6 发布验收**(本分支 @ `3213567`):前端构建 + dist 完整性(`_redirects` 入 dist、index 引用全解析、产物零敏感串)+ vite preview 九路由 chromium 验收(本地模式/零 pageerror/自托管文案)+ loopback uvicorn 503 契约与降级 + skip 审计独立复跑 | 本文件 §6/§7、TESTING.md §6 |
| job 51482472 | R6 视觉终验:全路由 × 4 分辨率截图 76/76、聚焦交互断言(scores/ensemble/workspace)全 PASS | `~/violinsense/r6/screenshots/`(GPFS, 仓库外) |
| 截图入库 | README 六张 = 该作业真实页面(1280×800, loopback 自托管后端在线),`docs/screenshots/` | README §Screenshots |

## 6. Skip 台账(25 项,无一例失败伪装)

见 [`TESTING.md §6`](./TESTING.md):
23 项 workspace PG 层(环境依赖,L2 真 PG 32/32 全覆盖)+ 2 项 OMR 真推理
opt-in 门控(专项作业覆盖)。归类:环境依赖 25 / 上层覆盖 23 / 硬件缺席 0;
**0 项因断言失败或导入错误而 skip**。

## 7. 发布工程说明 / Release engineering notes

- **安全边界审计**(R6):前端、文档、构建产物 grep 审计(`/dssg`、`pi.sjtu`、
  `.ssh`、password 样式串、node 编号主机)零命中于运行时代码与文档;
  `benchmarks/` 内 9 处历史证据路径已脱敏为 home 相对形式(保留度量,去身份);
  构建产物二次扫描零命中(job 51496843 stage B)。
- **仓库卫生**:Slurm 日志每类留 2 份;`runs/`/缓存/过程日志不进 Git;
  `scripts/cleanup_workspace.sh --dry-run` 先行,sacct 核对无活跃作业后 `--apply`。
- **迁移链**:alembic 0001→0005(0004 扩 `job_type` CHECK + omr/piano_transcription;
  0005 workspace FK);全新库链路 rc=0,fresh clone 验证见 release-check 线。
- **npm 布局**:仓库根为 npm workspace 根(`workspaces=["web"]`),依赖提升至
  仓库根 `node_modules`;构建入口统一 `cd web && npm ci && npm run build` 或
  根目录 `npm run build`。
