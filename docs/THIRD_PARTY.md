# Third-Party Licenses & Attribution / 第三方许可证与署名

> 范围 / Scope: R7.0-C 许可证审计权威文件(Root 的
> `THIRD_PARTY_LICENSES.md` 仅为本文件指针)。核验状态列如实标注:
> **已核验** = 本仓审计时读过上游 LICENSE 文本; **待上游确认** = 依据公开
> 惯例列出但未逐字核验上游最新文本, 一律不编造。无专有模型权重或商业数据集
> 入库; 大二进制(权重/SoundFont)部署时自下载、SHA256 锁定
> ([`DEPLOYMENT.md §5`](./DEPLOYMENT.md))。

## 1. 核心“图件”依赖 / Core engine & model dependencies

| 组件 | 上游 / Upstream | 许可证 / License | 在本仓中的用法 | 隔离边界 / Isolation | 核验状态 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **ACE-Step 1.5** | `ACE-Music/ACE-Step-1.5` | **MIT**(上游 LICENSE "MIT License, Copyright (c) 2026 ACEStep"; ModelScope 元数据同为 MIT) | 可选自托管音乐生成(`model_gateway/ace_step.py` + musicgen worker) | 权重自下载, 不进 Git/镜像, 不随仓库再分发 | 已核验(R6 审计读上游 LICENSE) |
| **Qwen2.5-Omni** | `QwenLM/Qwen2.5-Omni` | **Apache-2.0 / Qwen**(代码与 Qwen2.5 系权重; Qwen 家族个别旧模型为 Qwen 许可, 本仓仅接入 Qwen2.5-Omni) | 可选自托管多模态辅导(Thinker 音频理解; 当前实际可用路径 = CPU 反量化副本) | 权重自下载不进 Git; GPU AWQ 加载受阻 = 已知限制, 如实标注 | 代码 Apache-2.0 已核验; **权重分发条款随下载页, 待上游确认** |
| **Basic Pitch** | `spotify/basic-pitch` | **Apache-2.0** | 可选神经钢琴转录(pip 安装或挂载源码检出, ONNX CPU EP) | 不进 Git; worker 场景只读挂载 | 已核验 |
| **Transkun** | `Yujia-Yan/Transkun` | **MIT** | 可选神经钢琴转录适配器 | 仓库内集成代码为本仓 MIT; 上游权重/代码自获取 | 已核验(以 R6 审计为准; 上游如变更, 待上游确认) |
| **Audiveris** | `Audiveris/audiveris` | **AGPL-3.0** | 可选 OMR, 仅作**外部 CLI** 调用(`engines/omr/audiveris_adapter.py`) | **不链接进后端进程、不打进镜像、不随之再分发** — AGPL 不传染本仓代码; 自托管者自行安装 JVM+Audiveris 或完全不用(功能如实降级) | 已核验 |
| **FluidSynth** | FluidSynth 项目 | **LGPL-2.1** | 离线 SoundFont 渲染(合奏/Score Studio) | 系统动态库(apt 层), 经 ctypes dlopen, **未静态链接** | 已核验 |
| **GeneralUser GS** (SoundFont) | `mrbumpy409/GeneralUser-GS` | Royalty-free use & redistribution(S. Christian Collins) | 合奏/渲染音色源 | 32MB 不进 Git; SHA256 锁定(`engines/synthesis/soundfont.lock.json`) | 已核验(随字体分发 LICENSE) |
| **MediaPipe** | `google-ai-edge/mediapipe`; npm `@mediapipe/tasks-vision` | **Apache-2.0** | Motion Studio 姿态/手部关键点(纯前端) | 视觉模型资产经 `npm run fetch:motion` 运行时拉取, 不进 Git、不进镜像、不随仓库再分发 | 库 Apache-2.0 已核验; **npm 分发包与运行时 wasm 模型资产的再分发条款待上游确认** |

## 2. Python / Node 基础依赖 / Base dependencies

| 组件 | 来源 | 许可证 | 用法 |
| :--- | :--- | :--- | :--- |
| React / Vite / Tailwind CSS | npm | MIT | 前端工作站 UI |
| FastAPI / Uvicorn / Pydantic | PyPI | MIT / BSD-3 | 可选自托管 REST API |
| SQLAlchemy / Alembic / PostgreSQL | PyPI / PGDG | MIT / PostgreSQL Licence | 可选自托管关系持久化 |
| librosa / numpy / scipy / soundfile | PyPI | ISC / BSD-3 / MIT 等 | 声学分析与回退链 |
| torch(CPU/CUDA 轮子) | PyPI / pytorch.org | BSD-3 | 转录与生成推理(自托管) |
| OpenSheetMusicDisplay | `opensheetmusicdisplay/opensheetmusicdisplay` | BSD-3-Clause | MusicXML 参考生态 |
| alphaTab | `CoderLine/alphaTab` | MPL-2.0 | 吉他 TAB 参考生态 |
| music21 / pretty-midi / partitura | GitHub | BSD-3 / MIT / Apache-2.0 | 符号乐谱互通(评估/基准线) |
| Matchmaker | `pymatchmaker/matchmaker` | MIT | 实时乐谱跟随参考(对齐基准) |
| torchcrepe | `maxrmorrison/torchcrepe` | MIT | 可选单音 F0 适配器 |
| Google Fonts(Playfair Display, Plus Jakarta Sans, Noto Serif SC / Noto Sans SC, JetBrains Mono)+ Material Symbols | fonts.google.com | SIL OFL 1.1 / Apache-2.0(Material Symbols) | 运行时从 Google Fonts CDN 加载(`web/index.html`); 不打包不随再分发; 离线时静默回退系统字体 |

> Python 依赖逐包锁定见 `environments.lock/`(vsai/vsomni/vsace/vsomr 独立
> venv, 隔离约束见 `environments.lock/README.md`)。个别包的传递依赖许可证
> 以 pip 元数据为准, 未逐一展开(数量大, 且随版本漂移)。

## 3. 数据 / Data

- 内置示例乐谱(`web/src/lib/musicir.ts`): **CC0-1.0 或公有领域**。
- 科研基准数据: 合成数据自产(SF2 渲染, 如实标注); 外部真实数据
  (Matchmaker batik、MTG-Vibrato — 后者 **AGPL**)只在研发集群本地使用,
  **不进 Git、不随仓库分发**; 汇总指标入档时保留度量、去除身份信息。

## 4. 合规要点小结 / Compliance summary

1. 本仓代码 MIT;AGPL(Audiveris/MTG-Vibrato)组件均保持进程外/仓库外隔离。
2. 权重与 SoundFont 一律部署时自下载 + SHA256 锁定, 仓库零再分发。
3. 模型输出均按真实来源标注(ACE-Step GPU/CPU 生成 vs Browser Procedural
   Synth), 不伪造。
4. 标注“待上游确认”的条目在收到上游确认后更新本表; 在此之前不作断言。
