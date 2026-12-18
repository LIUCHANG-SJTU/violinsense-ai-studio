# Release Notes — ViolinSense AI Studio v1.0

- 日期 / Date: 2026-12-18
- 基线 / Tree: `integration/v04-verified`;R5 终验定版 `3213567`(R6 发布工程
  起点)→ R6.1–R6.6 增量 → R7.0-C 文档收线(本文件随 C 线入库)。
- 性质 / Status: **v1.0 功能面定版**。已知限制如实列于 §5,无一隐瞒;
  **取代** [`RELEASE_NOTES_v1.0.0-rc1.md`](./RELEASE_NOTES_v1.0.0-rc1.md)
  (rc1 基线 = R5 定版,R6.4–R6.6 增量在本文件补齐)。
- 配套 / See also: [`CHANGELOG.md`](../CHANGELOG.md) ·
  [`DEPLOYMENT.md`](./DEPLOYMENT.md) · [`TESTING.md`](./TESTING.md) ·
  [`THIRD_PARTY.md`](./THIRD_PARTY.md) · 中文入口 [`../README.md`](../README.md)

---

## 1. 产品形态 / Forms

| 形态 | 内容 | 状态 |
| --- | --- | --- |
| **ViolinSense Web**(公开体验版) | 纯静态 SPA,Cloudflare Pages,Browser Local Mode 全功能 | Pages 项目在线但**服务旧 V0 构建**;按 [`DEPLOY.md`](./DEPLOY.md) 重部署 → `PENDING_PI(重部署)` |
| **ViolinSense Studio**(自托管完整版) | SPA + FastAPI + PostgreSQL(+可选 GPU):工作区/转录队列/合奏渲染/OMR/编配/Academy/musicgen/omni | 非 Docker 手动路径验证层次最高;compose 实机 **UNVERIFIED**(§5.1) |
| **ViolinSense Research**(科研线) | VS-Align V3 / VAGI / VS-Expression / VS-Arrange / Transcribe V1.2 | 正负结果并报(§4) |
| **ViolinSense Academy**(教学线) | 证据闸门练习:无测量不出任务;ABRSM 自测显式"非官方" | 40 测试 + E2E 全绿 |

## 2. R5 基线交付(3213567,R6 发布工程起点)

八工作流:Score Studio(转录/OMR→编辑→FluidSynth 渲染)、Workspace 资产互通
(七类、版本链、双持久层 503 诚实降级)、Adaptive Ensemble(9 音闭环 E2E)、
Design III(11 页双主题)、Academy、AI Maestro(证据导师)、多目标 Arranger、
Expression/Align/VAGI 科研线。验收 = QA 矩阵八层(job **51481710**,
overall_rc=0)+ R6 发布验收(job **51496843**)+ 视觉终验 76/76
(job **51482472**)。详见 rc1 notes(保留,不重复)。

## 3. R6.x 增量(R6.1 → R6.6,逐项如实)

### R6.1–R6.3 — GPU 工程与 Omni CPU 路径
- GPU smoke 验收加固:退出码传播、报告 schema 统一、三层互斥自检
  (GPFS flock 实测,同秒双节点互斥);工具链版本化入库(`scripts/r6_gpu/`)。
- **Qwen2.5-Omni AWQ GPU 加载断言失败 → Blocked(已知限制,未解决)**;
  R6.3 手动反量化产出 BF16 副本(~21GB 六分片,SHA256 索引在案)打通
  **CPU Thinker 音频理解路径**;Talker 音频输出暂禁(PI 授权),能力矩阵
  如实标注。

### R6.4 — ACE-Step 真实推理接线 + 双模型能力矩阵
- musicgen worker 接**真实 ACE-Step 推理**(原 `TODO(GPU-READY)` 位置):
  浏览器 → `POST /api/v1/generation` → PG 队列 → GPU/CPU worker → WAV →
  试听/下载/Workspace;缺环境即诚实 RuntimeError,验收 = 有限值 + 非静音。
- 能力矩阵(R6.4 六轮实证,如实):
  - ACE-Step GPU:**验收进行中** — 排队作业 51540608(E2E)/ 51536069(种子
    复现)终态为准; 历史轮 job 51499198 sacct 终态 FAILED/1:0, 其 RTF 数字
    无产物绑定, 本文不引用
  - ACE-Step CPU:**Functional-async**,RTF 3.15–5.30(队列异步语义,非实时)
  - Omni CPU:**Functional**(Thinker,中文音频理解输出实证)
  - Omni GPU(AWQ):**Blocked** — CPU 反量化为绕行路径,非 GPU 修复
- alembic **0006**(`job_type` 扩 `musicgen`);`scripts/r6_gpu` 入库;公开站
  实测如实记录(pages.dev = 旧 V0 构建);移动端 390px 溢出两处修复;
  R6.4 E 线逐页验收 harness(job **51542920** 12/12 全绿)。

### R6.5 — musicgen E2E 与队列稳定性
- musicgen E2E 完整版(sbatch GPU/CPU 双变体 + mjs 驱动);E2E 判据改 API
  轮询 + CPU 异步如实计时(420s→900s);能力闸门设备感知(CPU 不再被 cuda
  硬闸误杀,`MUSICGEN_DEVICE=cpu` 语义确立)。
- **DB 连接泄漏根因修复**:psycopg3 `with conn` 不关闭连接 → 修复;
  队列连接 `statement_timeout = 30s`(挂死 claim 转异常重试穿透);
  worker 逐段探针/启动可见性诊断入档。

### R6.6 — Omni 产品闭环
- **Qwen2.5-Omni 接入 AI Maestro 前端**:真实音频理解产品闭环
  (`job_type="omni"` → 常驻 CPU worker → 结构化文本 → Maestro 引用);
  alembic **0007**(`job_type` 扩 `omni`);Omni E2E 判据标定修正
  (简短事实型回答是正当形态);omni sbatch 变量修复 + 测试替身签名同步。

### R7.0-C — 交付工程(本线)
- README 双语重写(中文主 README + `README_EN.md`);截图迁移 `docs/assets/`
  (8 张,~2.4MB,来源与收录规则入档);`docs/POSTGRES.md`(初始化/迁移链
  0001→0007/备份恢复);`docs/api.md`(openapi.json 自动生成,68 端点);
  `docs/THIRD_PARTY.md`(许可证审计,核验状态列);`.env.example` 逐变量
  注释重写;DEPLOYMENT.md UNVERIFIED 显式标注 + 模型获取方式 + worker 表;
  四算法复现入口(`RESEARCH_ALGORITHMS.md §6`)。

## 4. 科研线结果摘要(正负并报)

详见 rc1 notes §3 与 [`RESEARCH_ALGORITHMS.md §6`](./RESEARCH_ALGORITHMS.md)。
速览:VS-Align V3 BWV862 committed MAE 0.305 beats(Mozart 负结果保留);
VAGI TEST onset F1 0.707 < bp_tuned 0.864(**TEST 负结果**,价值=解释性层);
VS-Expression MTG TEST 揉弦 F1 0.909(P=1.0);VS-Arrange 429-run 可演奏性
代价 20.7 vs 41.1;ViolinSense-Transcribe V1.2 D onsetF1 0.968(V1.1 指标
作废如实入档)。

## 5. 已知限制与阻塞(如实 / Known limitations — honest)

1. **docker compose 实机 UNVERIFIED** — 开发集群无 docker。已验证:YAML 结构、
   `.env`↔代码读取面双向 AST 对照(L6 14/14)、镜像构建契约。
   [`DEPLOYMENT.md`](./DEPLOYMENT.md) §2/§3 均已显式标注;非 Docker 手动
   路径是验证层次最高的自托管方式(§2.1.1)。
2. **Qwen2.5-Omni GPU(AWQ)加载 Blocked** — 已知限制,未修复;当前唯一
   实证可用路径 = CPU 反量化 BF16 副本(Thinker-only,Talker 暂禁;常驻
   加载 ~3min,单次音频 QA 分钟级,异步队列语义不承诺实时)。
3. **实体 MIDI 硬件在环未验证** — WebMIDI 仅 UI 冒烟(研发环境无 MIDI 设备)。
4. **真实麦克风采集在环未验证** — E2E 用合成音频;getUserMedia→AudioWorklet
   真链路需用户实机验证。
5. **生产 PostgreSQL 长运行形态未验证** — L2 用作业私有 PG 实例验证语义与
   迁移链(全新库 0001→0007 rc=0);compose postgres 服务的长期运行随 §5.1
   docker 阻塞。
6. **公开 Web 无后端** — pages.dev 上转录/OMR/GPU 生成/Maestro 多模态如实
   显示自托管要求;且线上当前为旧 V0 构建,重部署 `PENDING_PI`。
7. **Motion Studio 视觉资产运行时拉取** — MediaPipe 模型资产经
   `npm run fetch:motion` 获取,不随仓库分发;npm 分发包再分发条款
   待上游确认([`THIRD_PARTY.md`](./THIRD_PARTY.md))。
8. MAESTRO 真实数据层出口 BLOCKED(研发集群无外网)——VAGI 真实录音层验证
   待出网环境。

## 6. 证据索引 / Evidence index

| 证据 | 内容 |
| --- | --- |
| job 51481710 | QA 矩阵八层 @ `d9eb296`(R5 终验):L1a 471/25 skip、L1b 24/24、L1c 93/93、L2 32/32、L4a 6/6 + L4b 9/9、L6 14/14、overall_rc=0 |
| job 51496843 | R6 发布验收 @ `3213567`:前端构建 + dist 完整性 + vite preview 九路由 + loopback 503 契约 + skip 审计复跑 |
| job 51482472 / 51542920 | 视觉终验 76/76 / R6.4 逐页验收 12/12 全绿(`docs/assets/` 来源) |
| job 51540608 / 51536069 | ACE-Step GPU 验收(排队中)/ 种子复现(排队中); CPU pilot 六轮见 benchmarks |
| job 51542090 / 51542733 | 全新安装验收全绿 / 终局裁决 12/12(rc 记账缺陷修复实证) |
| 25-skip 台账 | [`TESTING.md §6`](./TESTING.md) — 环境依赖 25 / 上层覆盖 23 / 硬件缺席 0;0 项失败伪装 |
