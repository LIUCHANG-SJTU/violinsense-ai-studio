# TODO — ViolinSense AI Studio

统一任务跟踪(按 .claude/rule.md §4 维护): 优先级、已知问题、验收标准、
已验证状态。完成一项更新一项, 不另开重复清单。
Unified task tracking per engineering rule §4: priorities, known issues,
acceptance criteria, verified status. Update in place; no duplicate lists.

## 状态图例 / Legend

`DONE`(已验证并有证据) · `WIP` · `BLOCKED`(附原因) · `PLANNED`

## P0 — 交付闭环

| 任务 | 状态 | 证据 / 验收标准 |
| --- | --- | --- |
| Git 同步与独立验收(干净 worktree) | DONE | `violinsense-v04-clean` @ d119269;24/24 单测独立复现 + py_compile |
| external/ 18 包入库(SHA256+完整性+许可证) | DONE | `upstream.lock.json` / `assets.lock.json`;ACE-Step 许可证修正为 MIT |
| PostgreSQL 真库验证 | DONE | 9/9 队列语义 + alembic rc=0;报告 `runs/postgres_verify_report.json` |
| CPU 全链路集成 | DONE | 14/14;报告 `runs/integration_cpu_report.json` |
| 前端 tsc lint + 生产构建复验 | DONE | LINT_RC=0 + BUILD_RC=0(✓ built in 4.49s);修复 3 处交付缺口后达成(数据层误删/gitignore 误伤/band 类型) |
| Qwen2.5-Omni GPU 冒烟(§5) | WIP | 作业 **51365401**(vsomni)a100 排队(旧 51352528 已失效);验收=加载+7 项能力真实输出 |
| ACE-Step GPU 冒烟(§4) | WIP | 作业 **51365402**(vsace)a100 排队(旧 51353117 已失效);验收=器乐/歌词/风格/seed 复现 + RTF/VRAM 记录 |
| 交付缺口修复(Gemini V0.4) | DONE | 12 项:PG 队列 idempotency/lifecycle/list_jobs/幂等冲突 409、alembic env.py、pgvector 按需、license 文档、数据层误删、gitignore 误伤、a4_hz 字段、数据类型契约重建 |

## P1 — 联调与科研

| 任务 | 状态 | 验收标准 |
| --- | --- | --- |
| 6.1 Basic Pitch 接入 | DONE(端到端实证) | 集成联调 succeeded: HTTP 上传→队列→常驻 Worker→ONNX 推理→MIDI 经 API 下载(runs/tx_integration_*.mid); 精度 P=0.5/R=1.0/F1=0.667(= P2-A 基线); 产物 runs/basic_pitch_adapter/ |
| 6.2 torchcrepe 基线 | DONE | 与 YIN/pYIN 三方对比 12/12(research A 表);tiny/full 权重随源码自带 |
| 环境版本锁定 | DONE | environments.lock/ 四环境快照 + README 约束说明 |
| 增量迁移 0002 | DONE(实机验证) | 真实 alembic CLI 0001→0002, 历史行原样保留, MIGRATION_LEGACY_RC=0; 另有 stub 级单测 |
| Worker 回归修复+单元测试 | DONE | 3/3 绿: 成功路径/心跳拒绝放弃/模型恰一次; 双事件(lease_lost/stop_heartbeat)+attempt 不可变产物+__main__守卫 |
| vsomni 预验证 | DONE | REQUIRED 4/4 实证(Processor/音频/图片预处理冒烟); torchvision+lxml 补齐; autoawq 冲突披露(OPTIONAL) |
| 文件卫生脚本 | DONE | scripts/cleanup_workspace.sh(--dry-run), 首跑 51 项 220MB; 每类日志留 2 份 |
| 6.4 Matchmaker/Partitura 基线 | DONE(官方示例) | matchmaker 0.5.2 官方源码安装+run_examples --midi --method hmm 复现: 107帧/五档精度1.0/RTF=0.084/平滑度-9.27, 产物4份(results/); 变速/错音/停顿定制场景待做; 阻塞记录: FluidSynth 无集群二进制 |
| 6.6 FluidSynth + GeneralUser GS | PLANNED | SoundFont 确定性 MIDI 播放(许可证已审计 LGPL) |
| 6.5 Audiveris 图片→MusicXML | PLANNED | 独立进程适配器(AGPL, 不进程内链接) |
| V0.5-A 转谱前端闭环 | DONE(集群渲染级) | 面板接线+契约测试 13/13+集成 rc=0+chromium 渲染验收(RENDER OK, DOM 33KB); 交互式 Playwright 留本地(chromium-1248 可用, 1259 版本错位三振熔断) |
| V0.5-A 后端响应加固 | DONE | 公开白名单/内容寻址/受控路径 resolve+relative_to/legacy 端点下线/instrument+GM program 映射; MIDI 下载 6 项加固测试 |
| ViolinSense-Expression 基线 | WIP | 合成信号三方对比 DONE(12/12);待真实演奏数据集+盲测协议 |
| V0.6 C1 表现力引擎基础(pitch center/vibrato/glide) | DONE(合成信号级; 真实录音验证未做) | engines/expression/pitch_center.py(纯 numpy 确定性: 音分偏差/稳态 80ms+50ms 修边/稳态中位中心/偏差 RMS/揉弦 4-9Hz 主峰+>15 音分/滑音起音单向 >80 音分); POST /api/v1/expression/analyze 挂载(非空/有限/正数校验 422, 20 万帧上限 413); 合成真值测试 17/17(test_expression.py)+考级结构镜像 test_exam_structure.py(Python 常量 vs examScoring.ts/examStructure.ts, 30×3+21+21+18=150); 已入 align_regression.sbatch Stage 2 |
| Align V2 多假设束搜索 | DONE(V2.1 正确性轮, 20/20) | **旧 repeat 数值(4.56/3.0/5.7)标 INVALID** — 当时 GT 越界[16..23]+速度冻结缺陷, 不可比。V2.1(job 51394614): P0-1..P0-4 全修, 修正评价器后 repeat V2 0.200 vs V04 2.250; tempo MAE 全场景≤0.075, repeat/jump 污染消除(0.006/0.000); jump V2 3.6 = resync_after_wrong=6 结构性滞后 → V2.2 解决 |
| Align V2.2/V2.2g 自适应重定位+提交门控 | WIP(V0.5-C P0.1) | hypothesized/committed 分离: committed 才能驱动伴奏; 提交门控(commit_confirm_notes=3, 失配归零, epoch 递增); pending 禁 finished/confidence=1; V22_ungated 原始口径保留对照; 5 项门控严格测试 |
| Align Benchmark V2 多曲目 | WIP(V0.5-C P0.2 坐标修正) | **≤2e4cb63 的 DP/DTW 行以索引充拍位 — 标 INVALID 禁引用**; 事件对齐=matched onset, transport 单独(tracking 态); 恢复=committed 口径双判据(首次命中+稳定×3); repeat2 双结构事件; 错音意图真值+插入音场景(kinds 标注); 错误跳转=位移差+方向; 评价器测试(全八分/不等间距) |
| 6.6 FluidSynth + GeneralUser GS | DONE(统一时间轴, V0.5-C P0.3) | libfluidsynth 2.6.4 用户级构建; **render_events_to_wav: 单 Synth+全局采样时钟, 相邻事件间 get_samples 推进 → Note Off 精确落点, 踏板/CC/声部交互真实生效, 末尾统一 release; 同通道同音高 retrigger 策略; MAX_EVENTS=20000 上限; 离线免驱动(不调 start)**; MIDI 文件适配(partitura)+MusicIR 鸭子类型适配; render_to_wav=兼容包装(单引擎); sf2 锁定 soundfont.lock.json(sha256); 13 测试含时序包络/踏板/力度/重叠/尾音/上限 |
| ViolinSense-Arrange 可演奏性 | PLANNED | Viterbi 指法基线 vs 贪心;GuitarSet 验证 |
| ViolinSense-Ensemble 自适应伴奏 | PLANNED | 以 safety_pause/不确定性为验收点 |

### V1.0 Round 5(2026-12-16, 基线 fece274 → 56eb0be)

| 任务 | 状态 | 证据 / 验收标准 |
| --- | --- | --- |
| T0 验收治理修正 | DONE | npm test 4→6 套件真绿 93/93(实证根除 scoreEditor.bundle.js 脏 .test-tmp 假绿, 作业 51476119);npmtest_verify 退出码传递(51476067 如实 FAILED→修复后 rc=0);benchmarks 手动运行 mkdtemp |
| VS-Align V3(T) | DONE(混合结果如实) | align_v3.py(结构先验/自适应重定位/校准置信→HOLD)+30 测试;真实 Matchmaker 数据 BWV862:0.305 beats vs V2.2 20.093(59→29 次错误重定位);**负结果**:batik Mozart V3 0.88-1.30 vs V2.2 0.13-0.18,消融定位结构先验误伤+HOLD 保守性(作业 51477177/51477041/51477256) |
| VAGI(U) | DONE(TEST 负结果如实) | vagi.py(谐波图+NNLS 模板拟合+逐候选解释+校准)+27 测试;两阶段协议(DEV 冻结→TEST 单次):TEST onset F1 vagi_full 0.707 < bp_tuned 0.864,DEV 的 on-off 优势未迁移;MAESTRO 层出口 BLOCKED;价值=解释性/不确定性层(作业 51476702/51477025) |
| VS-Arrange 多目标(V) | DONE | multi_objective.py(显式加权+组态空间求解器×3+Pareto 输出+三格式导出)+34 测试;429-run 基准:多目标 vs dp 基线——可演奏性代价 20.7 vs 41.1、交错 0.128 vs 0.231、违规率 0.462 vs 0.513(违规全部来自构造性不可满足输入,如实);难度分=heuristic 标签(作业 51477287) |
| VS-Expression(S) | DONE(正负并报) | 主代理接手断点完成:7 引擎根因修复(坐标系/SNR 绝对地板/滑音窗重定义/斜率符号归类/FFT 消偏/帧重叠方差/tracker 时间轴锯齿);35 测试全绿;真实 MTG Vibrato 层(AGPL):DEV 揉弦 F1 0.80、TEST F1 0.909(P=1.0);**乐谱条件修正真实录音整八度陷阱(5.58c vs 无条件 1195.8c)**;A3 消融=FFT 细化已承担八度职能(如实)(51480112/51480181) |
| Design Phase III(Y) | DONE | 11 页+AudioToolsPanel 仪器面板化+shell 组件(命令面板/走带条/可调面板/波形画布);24/24 路由 dark/light 浏览器验收(51477020);**集成实证抓出交付漏验**:responsive prop 未声明+堆叠未实现(552b92a 修正);npm test 93/93 |
| Music Academy(AA) | DONE | academy 服务+API+40 测试(E2E 全绿 51477301;抓出 AcademyStore.reports 误初始化缺陷);证据闸门(无测量无任务);ABRSM 非官方标签;存储=进程内存(如实标注);main.py 接线由主代理完成 |
| Smart Score Studio(X) | DONE | A/B/C 三段+Transkun 真实推理全过(rc=0, 51481525);OMR 156 音符真实产物链;C 段 FluidSynth 真渲染;集成侧缺陷四处修复(schema 0004/attempt 目录/独立 dist);逐作业 dist 隔离(并发污染实证修复) |
| Workspace 资产互通(Z) | DONE | 七类资产/版本链/来源模块/项目归属/统一搜索/consent;0005 迁移;双模式;后端+前端+32 项 PG 测试+10 项浏览器冒烟 ALL_OK;集成侧终验裁定:环防御采 ancestor_ids 上行 CTE,拒收其幂等软删测试语义改动(改测试凑实现),实现动态复查(引用仍在→soft,解除→升级 hard),与 FK SET NULL 自洽(51481307 32/0);E2E 51481526 rc=0 |
| GPU 51365401/02(omni/ace) | BLOCKED(排队) | a100 Priority 持续 PENDING;不重复提交 |

### V1.0 Round 6 发布工程(2026-12-17, 基线 `3213567`; Agent D = P3 网站/产物 + P5 文档定版)

| 任务 | 状态 | 证据 / 验收标准 |
| --- | --- | --- |
| Pages 配置与产物(P3) | DONE(产物+配置; 实机重部署 PENDING_PI) | `docs/DEPLOY.md`(构建命令/输出目录/NODE_VERSION/VITE_API_BASE_URL 语义/部署验收清单);`web/public/_redirects` SPA 回退(`/*  /index.html  200`)实测进 dist;dist 完整性: 13 files + index 引用全解析 + 产物零敏感串(job **51496843** stage B);**线上实测 2026-12-18**: pages.dev 在线且 `/ensemble` 深链 200, 但服务旧 V0 构建(title/资产哈希为 V0 特征)→ 需按 DEPLOY.md 重部署;本仓库无 Cloudflare 凭证, 不伪造部署成功 |
| Preview 可用性验证(P3) | DONE | job **51496843** @ `3213567` **overall_rc=0**:vite preview(纯静态=Pages 形态)九路由 chromium 全过 — 首页 Browser Local Mode、零 pageerror、Maestro/Studio-music/Upload/Scores 自托管文案在位;loopback uvicorn(零环境, 无 PG):`/api/v1/workspace/assets` 503 + `database_unavailable` 机读原因,浏览器端 Workspace 页如实显示 503 降级本地存储(degraded503=true)、不白屏 |
| 安全边界审计(P3) | DONE | 运行时代码(web/src, web/public, dist 产物)与文档(/dssg、pi.sjtu、.ssh、password 样式串、nodeNNN 主机)零命中;`benchmarks/` 历史 9 处集群绝对路径脱敏为 home 相对(4 个证据 JSON + align_benchmark_v3_real.py 默认数据目录改 `$HOME` 约定布局 + VIOLINSENSE_MM_DATA 覆盖, 语义不变);scripts/*.sbatch 集群运维路径按既有 release-check 扫描约定豁免(非运行时/非文档) |
| README 四形态重写(P5) | DONE | 三/四形态定位表(Web 公开体验版/Studio 自托管完整版/Research 科研线/Academy 教学线)+ 三档安装(浏览器即用/自托管 CPU/自托管 GPU)+ mermaid 架构图(零新依赖)+ 诚实降级契约说明 |
| Release Notes v1.0.0-rc1(P5) | DONE | `docs/RELEASE_NOTES_v1.0.0-rc1.md`:能力按工作流如实列、科研正负并报(VAGI TEST 负结果、VS-Align Mozart 负结果保留)、已知限制 7 项(GPU 排队/docker/麦克风/MIDI 等)、证据索引、截图 6 张(来源 job 51482472 真实页面, `docs/screenshots/`) |
| 25-skip 逐项台账(P5) | DONE | `docs/TESTING.md §6`:23× workspace PG(环境依赖, L2 真 PG 32/32 全覆盖)+ 2× OMR opt-in(专项作业覆盖);归类: 环境依赖 25 / 上层覆盖 23 / 硬件缺席 0;**0 项失败伪装**;独立复跑 job 51496843 stage E(rc=0, 471/25 @ `3213567`) |
| 仓库卫生(AGENTS.md) | DONE | `scripts/cleanup_workspace.sh` dry-run → review → sacct/squeue 核对(活跃作业 51535881/51541643/51536069/51540608 由脚本内置保护)→ --apply: **删除 26 项**(全部为本 worktree gitignored 的 `__pycache__`/`.pytest_cache`, ~104K;删除后复查 0 残留);logs/测试 DB 实例/临时口令三类零候选;发现并修复计数器缺陷(find\|while 管道子 shell 丢计数 → process substitution);GPFS 盘点(信息项): inodes≈11.4 万 / disk≈5.0 GB( violinsense 全域);跟踪文件禁入零命中(QA L8 同口径) |
| TODO/ACCEPTANCE 定版(P5) | DONE | 本节 + ACCEPTANCE.md R6 发布验收段(SHA 绑定, GPU/P0/P2 结果留主代理后补) |
| GPU 双模型线(R6.4 F/G) | WIP(ACE 全链就绪, 真实 E2E 等 GPU 排到) | ACE-Step GPU smoke job **51499198**: RTF 0.35–0.43 / 10.5 GiB(A100)→ **Functional**;CPU pilot job **51539503**: RTF 3.15–5.30(六轮交叉验证)→ Functional-async;**接线 `415ce40`** musicgen worker(AceStepHandler+LLMHandler+generate_music→attempt_dir/out.wav; env 契约 VIOLINSENSE_ACE_REPO+ACE_STEP_MODEL_PATH+MUSICGEN_DEVICE, 缺失即诚实 RuntimeError; 输出=有限值+非静音);Qwen2.5-Omni CPU **Functional**(音频理解中文输出实证, Thinker 路径; Talker 暂禁; CPU 反量化绕开 AWQ 加载);Omni GPU **Blocked**(AWQ 断言) — 最终验收行由主代理绑定 |

## P2 — 自研训练

| 任务 | 状态 | 验收标准 |
| --- | --- | --- |
| Transcribe v1.2.1 确定性修复 | DONE | 排列不变性(720排列)/决策完整性/快速重复/真八度保留 6/6 测试锁定 |
| 6 管线诚实对照(新 LOCKED2) | DONE | B_tuned(0.5, VALIDATION搜索)=1.0 最优; D 结构化 0.777(+0.007) — 合成数据振幅耦合使阈值充分; V1.3 频谱证据需在振幅解耦数据上证明 |
| V1.3 VAGI 频谱融合 | PLANNED | NNLS 谐波模板拟合 + 残差改善证据; 需振幅解耦 fixture 或真实录音 |
| ViolinSense-Transcribe V1.2 | DONE(协议修正+对照) | **V1.1 指标作废**(mir_eval 需 Hz 而非 MIDI 编号+琶音 GT 错误); 修正协议 LOCKED TEST: D onsetF1=0.968 vs A=0.763(+20.5点), FP 2 vs 16, R=1.0; C 朴素 FN=4 实证误删真音; 7 项协议回归测试; 遗留=2 个 FP 需频谱证据(v1.3) |
| Benchmark 优先(ViolinSense-Bench) | PLANNED | 真实演奏错误标注;禁止合成数据冒充泛化 |
| 轻量模型(蒸馏/LoRA) | BLOCKED | 等 P0 GPU 冒烟 + benchmark 数据;不从零预训练大模型 |

## 已知问题 / Known Issues

- 计算节点系统 python=3.6:所有 python 必须走 venv(scripts 已遵循)
- 驱动 545 只支持 CUDA≤12.3:禁用 cu126/cu128 轮子
- docs/API_CONTRACT.md 与实现有两处路由出入(/maestro/chat vs /maestro/feedback、/scores vs /score)——以代码为准,文档待统一
- 旧工作区 `violinsense-ai-studio-main` 保留为备份,不再开发
