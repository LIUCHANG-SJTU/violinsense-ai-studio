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
