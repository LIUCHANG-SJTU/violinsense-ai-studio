# ViolinSense V1.0 统一验收矩阵 (Unified Acceptance Matrix)

- 入口 / Entry point: `sbatch scripts/qa_matrix.sbatch`(八层, 单作业顺序执行)
- 实现 / Implementation: `scripts/qa_matrix.sbatch` — 每层独立 rc + 结构化 JSON;
  退出码真实传播(docs/TESTING.md §0 纪律); skip 必须带原因与计数, 禁止放宽断言换绿。
- 绑定 / Bound tree: `integration/v04-verified` @ **`d9eb296`**(V1.0 Round 5 终验定版;
  矩阵作业自报 `git rev-parse HEAD`, 树上有未提交改动时会如实标注 `-dirty`)。
- 最新全矩阵证据 / Latest full-matrix evidence: Slurm job **51481710**(2026-12-17, 64c512g 分区,
  干净树 d9eb296, **overall_rc=0, 八层全过**; Round 4 证据 job 51475712 @ 6d720fc 留档)。

## 0. 执行语义 / Execution semantics

- 结果目录(冻结机制): `${VIOLINSENSE_QA_OUT:-/tmp/violinsense_qa_<user>}/<SLURM_JOB_ID>/`
  - `summary.json`(矩阵 + overall_rc + 绑定 SHA)、`layers/L*.json`(每层独立 JSON)、
    `fragments/*.frag`(bash 侧原始键值, 可审计)、`logs/*.log`(完整日志, 不截断)、`artifacts/`
  - `/tmp` 是节点本地盘 → 作业结束自动回收至仓库 `logs/qa_matrix_<JOB>/`(gitignored)供审计
- 退出码 / Exit codes: `0`=所选层全部通过(含如实 SKIPPED); `1`=有层 FAILED; `2`=前置失败
- 层状态 / Status vocabulary: `PASS` / `PASS_WITH_SKIPS` / `SKIPPED` / `FAILED` / `NOT_RUN`
- `VIOLINSENSE_QA_LAYERS`(逗号列表)仅供开发 pilot 筛选; **正式验收必须全层**
  (筛选运行在 summary 中如实标注 `partial_run=true`)。
- 并发安全: 输出按 SLURM_JOB_ID 分桶; PG 实例/端口/口令按作业隔离, trap 销毁。

## 1. L1 — CPU 单元

| | |
| --- | --- |
| 命令 | `PYTHONPATH=. pytest backend/tests -q -rs` + `PYTHONPATH=. python -m unittest discover -s tests` + `cd web && npm test`(tsc 五文件 + esbuild bundle ×3 + node --test ×4) |
| 通过标准 | 三条子链 rc 全 0; skip 仅允许 "无 DSN → workspace PG 层测试"(由 L2 真跑覆盖) |
| 当前证据 | job 51481710 @ d9eb296: L1a **471 passed / 0 failed / 25 honest skip**(workspace PG 层由 L2 真跑覆盖); L1b **24/24 OK**; L1c(web npm test)rc=0(93/93, 见 fe_install 51476119 与 51476281) |
| 已知限制 | pytest 计数含 parameterize 展开数(269 个测试函数); web `npm test` 产物落 `web/.test-tmp/`(gitignored) |

## 2. L2 — PostgreSQL 集成

| | |
| --- | --- |
| 命令 | 有 `VIOLINSENSE_QA_PG_DSN` → 直接注入; 否则作业内自起 job-private PG(`initdb` + `createdb`, 端口 `30500+JOB%4000`, md5 随机口令) → `PYTHONPATH=. pytest backend/tests/test_workspace.py -q -rs`(注入 `DATABASE_URL` + `WORKSPACE_TEST_DATABASE_URL`) |
| 通过标准 | PG 真跑全绿(含 workspace 全生命周期 + 真实 0003 迁移源执行 + alembic 0001→0002→0003 升降级往返); 无 PG 能力时如实 `SKIPPED`(逐条计数 + 原因), **绝不降级 SQLite/内存冒充** |
| 当前证据 | job 51481710 @ d9eb296: **32/32 passed, 0 skipped**(mode=job-private-pg 全真跑; Round 5 版本链/七类资产/搜索/consent 全覆盖) |
| 已知限制 | 外部 DSN 模式假设指向 scratch 库(测试自建迁移链); 集群无 docker/systemd PG, 实例随作业销毁 — 生产部署形态由 deploy compose 承担(见 §10) |

## 3. L3 — 前端构建

| | |
| --- | --- |
| 命令 | `cd web && npm run build`(= `tsc --noEmit && vite build`, 当前源码强制构建 — 禁止复用旧 dist) |
| 通过标准 | rc=0 且 `web/dist/index.html` 存在 + assets 非空; 产物打 marker 供 L4 判定同作业构建 |
| 当前证据 | job 51481710 @ d9eb296: dist **13 files** + index.html ✓(tsc --noEmit 零错误) |
| 已知限制 | node_modules 首跑需 `npm ci --prefer-offline`(走本地 npm 缓存; 计算节点无外网时依赖缓存命中) |

## 4. L4 — 浏览器 E2E(内联 ae_e2e_ensemble 逻辑)

| | |
| --- | --- |
| 命令 | loopback uvicorn(端口 `19400+JOB%500`, `VIOLINSENSE_SOUNDFONT_PATH` + `LD_LIBRARY_PATH` 与 ae_e2e 同约定) → **L4a** SPA/路由/静态/UI 冒烟 6 项(首页 doctype+root 挂载、深链 `/ensemble` fallback、hashed asset 200、`/api/*` 未匹配保持 JSON 404、`/../../etc/passwd` 无泄漏、headless chromium DOM 渲染) + **L4b** `web/tests/e2e/adaptive-ensemble.mjs`(playwright + 缓存 chromium, 九音自适应合奏全流程: committed 单调/9 音无重触/零残留/零页面异常) |
| 通过标准 | L4a 6 项全 PASS 且 L4b rc=0; 任一子链失败即层失败, 诊断帧/截屏落 logs |
| 当前证据 | job 51481710 @ d9eb296: L4a **6/6 PASS**; L4b **AE_E2E_PASS — 9/9 音符, committed 单调, 零残留, 零页面异常**(rc=0)。**专项 E2E**: Score Studio A/B/C + Transkun 真实推理全过(job 51481525 rc=0); Workspace 资产互通 10 项冒烟 ALL_OK(job 51481526 rc=0) |
| 已知限制 | chromium 为 `~/.cache/ms-playwright` 缓存二进制(非 Playwright 官方安装流程); 麦克风输入以合成音频替代(真实麦克风在环未验证, 见 §10) |

## 5. L5 — 音频输出

| | |
| --- | --- |
| 命令 | `render_to_wav`(`backend/tests/fixtures/ensemble_demo_piece.json` 三声部 19 音, 真 FluidSynth + GeneralUser-GS.sf2) |
| 通过标准 | 16-bit/2ch/22050; 时长 ≥ 乐谱末音符(8.75s); **PCM 非静音: peak>500 且 RMS>100**(与既有 `test_fluidsynth_adapter` 阈值纪律一致, 不放宽); 同输入逐字节确定性 |
| 当前证据 | job 51481710 @ d9eb296: 真实 FluidSynth 渲染 peak/RMS/时长/确定性断言全过(rc=0) |
| 已知限制 | 每音符独立捕获后缓冲叠加, 尾音截断于 release(适配器诚实边界声明); 非实时渲染路径 |

## 6. L6 — 自托管配置

| | |
| --- | --- |
| 命令 | `pytest backend/tests/test_deploy_config.py`(deploy/.env.example ↔ backend 真实 env 读取面双向对照 + compose/Dockerfile 结构契约, 14 项) + `yaml.safe_load` 双 compose 互证 + `bash -n deploy/smoke.sh` |
| 通过标准 | 全绿; docker 实跑缺失如实记 `UNVERIFIED`(不是 skip 借口而是显式标注) |
| 当前证据 | job 51481710 @ d9eb296: **14/14 passed** + compose YAML 双证 + smoke.sh 语法 ✓, docker absent 如实标注 |
| 已知阻塞 | **docker compose up 容器实跑/健康检查未验证** — 集群无 docker(见 §10) |

## 7. L7 — 安全路径(复用既有安全测试)

| | |
| --- | --- |
| 命令 | `pytest backend/tests -q -rs -k "traversal or escape or symlink or outside or similar_prefix or wrong_job_type or disallowed or magic_mismatch or oversized or empty_upload or corrupt or too_short or short_audio or bad_extension or invalid_note or missing_target or invalid_payload or invalid_series or whitelist or bad_args or 422 or 50mb"` |
| 通过标准 | rc=0 且选中数 ≥1(**空选择不算通过**); 选中清单落 `artifacts/l7_selected_tests.txt` 供审计 |
| 当前证据 | job 51481710 @ d9eb296: **50 passed / 0 failed**(selected=50 security-keyword) |
| 覆盖面 | 路径穿越(audiotools/omr/workspace)、symlink 逃逸与目录前缀兄弟(transcribe/musicgen)、越界下载拒绝、魔法字节不匹配、超限上传、422/404/400 语义、maestro 工具白名单 |
| 已知限制 | 关键字选择器对齐既有命名; 新安全测试命名含上述关键字即自动纳入, 否则需人工补层 |

## 8. L8 — 仓库卫生

| | |
| --- | --- |
| 命令 | `git ls-files` 禁入清单核对(node_modules/dist/日志/缓存/权重/密钥/压缩包等段级+后缀级匹配) + 未跟踪非忽略盘点 + 磁盘 inode 盘点(工作区 vs .git 分列, node_modules 类膨胀防走飞) |
| 通过标准 | **跟踪文件禁入零命中(硬失败)**; 未跟踪文件与 inode 计数为信息项(服务 AGENTS.md 文件卫生与 GPFS inode 配额纪律) |
| 当前证据 | job 51481710 @ d9eb296: 禁入命中=0, 卫生 rc=0(tracked junk 零; inode/缓存盘点为信息项) |

## 9. 发现的真实缺陷与处置 (2026-12-16, 矩阵首批试点实证)

| ID | 层 | 现象 | 根因 | 处置 | 锁定 |
| --- | --- | --- | --- | --- | --- |
| D1 | L1a/L5 | 10 项渲染测试 `ImportError: Couldn't find the FluidSynth library` | pyfluidsynth 顶层 import 走 `ctypes.util.find_library`, 用户级 `~/.local/lib64` 不在 ldconfig 缓存; 文档裸命令 `pytest backend/tests` 无 LD_LIBRARY_PATH 必挂 | `fluidsynth_adapter._ensure_lib` CDLL 预载后补 LD_LIBRARY_PATH 并重试 import(计算节点三 CASE 探针实证); 矩阵 prereq 同步 export(与 ae_e2e/fluidsynth_* 脚本同约定) | 既有渲染/合奏测试全绿(51475481 L5 试点 + 51475712 L1a/L5 终验) |
| D2 | L1b | `test_job_queue_lease_retry_and_complete` 失败 | V1.0 租约所有权模型(claim 铸造 lease_token, heartbeat/fail/complete 严格校验)上线后旧测试未带凭证 | 测试改用 claim 返回的 token; **新增 token-less / forged 拒绝断言**(安全语义锁定, 只加强不放宽) | `tests/test_v03_engines.py` |
| D3 | L1c | `npm test`: parser 测试 `ERR_MODULE_NOT_FOUND`; workspaceClient 测试同病 | tsc 多文件输入按共同根 `src/` 落盘 `.test-tmp/data|lib/`, 测试按平铺路径 import; af507ea 把 workspaceClient 测试接入 node --test 却未接入其文档化的 esbuild 构建步 | `web/package.json` test 脚本补两步 esbuild bundle(parser→`.test-tmp/transcriptionParser.js`; workspaceClient+workspaceLocalStore→`--outdir .test-tmp`), 即测试头部既定契约的实现 | node --test 四文件 57/57(51475355) |
| D4 | L1a | `test_spa_fallback_security_contract` 裸仓库必挂(404≠200) | SPA 路由仅 `web/dist` 构建后由 main.py 挂载, 测试无前置声明 — 依赖环境残留 dist 的隐式假设 | `skipif(dist 缺失)` 如实声明前置并指路 L4a; 构建态契约由 L4a 真浏览器 6 项覆盖 | L4a 冒烟 |
| D5 | L1b | 24 项引擎回归 2.9s → 291.6s + ftp 下载 40MB soundfont | `engines/adapters/registry._pkg_version` 用 `__import__("partitura")` 探版本 → 执行包 `__init__` → partitura.utils.fluidsynth 在 fluidsynth 可导入时于导入期 ftp 下载 MuseScore_General.sf3(score_studio.py 对此早有警示) | 改 `importlib.metadata.version` 只读 dist 元数据, 零副作用; 元数据缺失时回退 `find_spec` 判可用(不导入模块) | `test_model_gateway_and_adapters_are_honest` 全绿 + 单测时长回 3s 量级 |
| D6 | L1c | `npm test` 57 项"全绿"实为脏 `.test-tmp` 假绿: scoreEditor 测试导入的 `scoreEditor.bundle.js` 从未被测试管线生成 | 历史某次手动构建的遗留产物撑住了 import; `rm -rf .test-tmp` 后立即 ERR_MODULE_NOT_FOUND(作业 51476067 如实 FAILED) | 测试管线显式 esbuild 打包 scoreEditor + `rm -rf .test-tmp` 前置; npmtest_verify.sbatch 退出码传递(旧版 echo 吞码作业恒 COMPLETED) | 93/93 真绿(51476119) |
| D7 | L3(交付漏验) | Y 交付 ResizableSplit 声明的 `<1280px 堆叠`不存在且页面传入的 `responsive` prop 未在类型声明(tsc TS2322 ×2, 集成作业 51477216) | 子代理验收"build OK"不可靠 — 集成侧独立 tsc 复跑抓出 | 声明 prop + matchMedia 真实堆叠(552b92a); 教训: 交付侧结论必须集成侧独立复验 | 93/93 + 24/24 路由验收 |
| D8 | L2 | score-studio-ext 入队 `piano_transcription` 触发 CheckViolation → E2E A/B/C 全败(51478382) | X 交付遗漏 schema 变更与迁移(其分支 A 段走既有 transcription 通道未暴露) | schema CHECK 扩充 omr/piano_transcription + alembic 0004 幂等迁移(90af276) | 矩阵 L2 + ss E2E 全绿 |
| D9 | L2 | workspace 版本链 3 项 PG 测试失败(环误判 + 软删幂等语义分歧) | Z 交付的环防御用全连通分量判定(合法分支误拒); 软删幂等测试语义改动为"改测试凑实现"(违 rule.md 禁弱化测试) | 采 ancestor_ids 严格上行 CTE; 拒收测试改动, 实现动态复查语义(引用仍在→幂等 soft; 解除→升级 hard, 与 0005 FK SET NULL 自洽) | 32/32(51481307 + 矩阵 51481710 L2) |
| D10 | L4(验收基建) | 并发浏览器作业共享 `web/dist`: 后完成者构建(VITE 各异)污染先完成者页面 → 请求错误端口 CONNECTION_REFUSED(51481330) | PI R5 预警的"验收作业共享可变构建目录"实证 | main.py SPA 目录支持 VIOLINSENSE_DIST_DIR 覆盖; 两 E2E 脚本逐作业独立 dist(774eaf1); QA_ROOT 同步移 GPFS(节点本地日志搁浅实证) | 并发重跑双绿(51481525/51481526) |

## 10. 已知阻塞与未验证层(如实)

以下能力在本集群环境**无法验证**, 矩阵如实记录而不冒充通过; 均为部署侧/硬件侧,
不属于集群可执行验收面:

1. **实机 docker 部署**: `deploy/docker-compose.yml`(backend/frontend/worker/postgres)与
   `docker-compose.gpu.yml` 的 `compose up` + 容器健康检查未验证 — 集群无 docker。
   已验证的是: compose YAML 结构、.env ↔ 真实读取面双向对照(L6)、镜像构建契约(测试层)。
2. **实体 MIDI 硬件在环**: WebMIDI 路径仅 UI 冒烟(webMidi.ts 无设备单测), 集群无 MIDI 设备。
3. **真实麦克风采集在环**: L4b E2E 走合成音频; micCapture 仅状态机 + 合成注入单测;
   真实麦克风链路(浏览器 getUserMedia → AudioWorklet)未在环验证。
4. **GPU 推理路径**: ACE-Step / Qwen2.5-Omni / Transkun / OMR 真权重推理未在本矩阵 —
   由 `gpu_smoke_ace.sbatch` / `gpu_smoke_omni.sbatch` / `integration_transcribe.sbatch`
   单独作业承担(a100 分区, 排队中, 见 docs/TESTING.md §4)。
5. **生产 PG 部署形态**: L2 用作业私有 PG 实例验证队列语义/迁移链, 非自托管 compose 里
   postgres 服务的长期运行形态(同属 §10.1 docker 阻塞)。

## 11. 重跑手册 / How to re-run

```bash
sbatch scripts/qa_matrix.sbatch                                  # 正式全矩阵(八层)
VIOLINSENSE_QA_LAYERS=L1 sbatch scripts/qa_matrix.sbatch         # 开发 pilot(单层)
VIOLINSENSE_QA_PG_DSN=postgres://user:pw@host/scratch_db \
  sbatch scripts/qa_matrix.sbatch                                # 外部 scratch PG 跑 L2
sbatch scripts/preview_verify.sbatch                             # R6 发布双形态核验
```

证据回收: 作业结束后读 `logs/qa_matrix_<JOB>/summary.json`(仓库内)或
`$VIOLINSENSE_QA_OUT/<JOB>/summary.json`(若在同节点);preview 核验读
`logs/preview_verify_<JOB>/summary.json`。
验收判据: `overall_rc=0` 且八层 enabled 全过(允许 L2 在无 PG 环境如实 SKIPPED)。

## 12. R6 发布验收(2026-12-17, Agent D: P3 网站产物 + P5 文档定版)

- 绑定 / Bound tree: 基线 `integration/v04-verified` @ **`3213567`**,
  发布分支 `r6-agent-d-p3p5`(最终合入 SHA 由主代理绑定)。

### 12.1 发布双形态核验(P3)

| | |
| --- | --- |
| 入口 | `sbatch scripts/preview_verify.sbatch`(构建 → dist 完整性/安全扫描 → vite preview 形态 → uvicorn 形态 → skip 审计, 单作业) |
| 证据 | job **51496843** @ `3213567`: **overall_rc=0** |
| 形态 A(vite preview = Cloudflare Pages 同构纯静态) | 九路由(`/` `/ensemble` `/workspace` `/scores` `/maestro` `/models` `/practice` `/studio-music` `/upload`)curl 全 200 `text/html` + chromium 全渲染非空(1396–3654 字符)、**零 pageerror**;首页如实 **Browser Local Mode**;服务端专属页自托管文案在位(Maestro/Studio-music/Upload/Scores;Ensemble/Practice 本就纯本地, 无需文案) |
| 形态 B(loopback uvicorn, 零环境变量, 无 PG) | `/api/v1/workspace/assets` 返回 **503** + 机读 `detail.reason=database_unavailable`;同源 SPA 深链 200;chromium Workspace 页如实显示 "503 database_unavailable → 降级为浏览器本地存储"(degraded503=true)、零 pageerror、不白屏 |
| dist 完整性 | 13 files;`index.html` 资源引用全部解析;`web/public/_redirects` 进入 dist(`/* /index.html 200`);产物内集群路径/凭证样式串零命中 |
| 发现(如实) | vite preview 的 SPA 回退对 `/api/v1/health`(非 HTML Accept)同样回 index.html 200 — 与 Pages `_redirects` 行为一致;前端探测契约(非 JSON → null → 本地模式)实测成立 |

### 12.2 Pages 部署状态(如实)

- 配置文档 `docs/DEPLOY.md`;构建命令 `cd web && npm ci && npm run build`,
  输出目录 `web/dist`,NODE_VERSION=20,`VITE_API_BASE_URL` 公开版留空。
- **线上实测(2026-12-18, 登录节点 curl)**:violinsense-ai-studio.pages.dev
  在线,`/` 与 `/ensemble` 均 200 text/html(`_redirects` SPA 回退生效),
  但服务的是**旧 V0 构建**(title `ViolinSense AI — Precision Acoustic
  Analysis`, 资产 `index-zuUgfDkf.js`)→ 状态 **`PENDING_PI(重部署)`**:
  需 PI 按配置从当前树重新部署;验收清单见 DEPLOY.md §4。
- 仓库内无 Cloudflare 凭证/wrangler 配置;配置校验/产物/SPA 行为三层已过,
  第 4 层(实机重部署)未冒充通过。

### 12.3 安全边界审计(P3)

- 范围: 运行时代码(web/src, web/public, 构建产物)+ 全部文档。
- 模式: `/dssg`、`cyrus.liu`、`pi.sjtu`、`sjtu.edu`、`nodeNNN` 主机、`.ssh`/
  私钥头、password 样式串。运行时与文档**零命中**。
- 修复(命中即修): `benchmarks/` 历史 9 处集群绝对路径 → home 相对形式脱敏
  (4 个证据 JSON;`align_benchmark_v3_real.py` 默认数据目录改 `$HOME` 约定
  布局, `VIOLINSENSE_MM_DATA` 覆盖语义不变;JSON 逐一 jq 校验通过)。
- 豁免(如实): `scripts/*.sbatch` 内 venv/工具绝对路径属集群运维配置,
  按既有 release-check 硬编码扫描约定(web/src + backend/app + engines +
  deploy + docs)不属运行时暴露面;`test_transcribe_api.py` 的 `/dssg` 为
  禁出字符串断言本体(安全测试), 保留。

### 12.4 Skip 台账与测试定版(P5)

- 25 项 skip 逐条归类: `docs/TESTING.md §6`(23 PG 环境依赖 + 2 OMR opt-in;
  0 项失败伪装;独立复跑 job 51496843 stage E: 471 passed / 25 skipped @
  `3213567`)。

### 12.5 R6.4 双模型能力矩阵(F/G 线输入, 如实写入)

| Provider | 路径 | 状态 | 证据 |
| --- | --- | --- | --- |
| ACE-Step 1.5 | GPU(A100) | **验收进行中** — 51540608/51536069 排队终态为准(历史轮 51499198 sacct FAILED, 数字撤引用) | GPU 验收 job **51540608** |
| ACE-Step 1.5 | CPU | **Functional-async** — RTF 3.15–5.30(六轮交叉验证) | CPU pilot job **51539503** |
| Qwen2.5-Omni | CPU | **Functional** — 音频理解中文输出实证;Thinker 路径;Talker 暂禁(CPU 反量化绕开 AWQ 加载) | R6.4 F 线 |
| Qwen2.5-Omni | GPU(AWQ) | **Blocked** — AWQ 加载断言失败(CPU 反量化为绕行路径, 非 GPU 修复) | R6.4 |

- 全链接线: `415ce40`(musicgen worker 真实 ACE 推理;env 契约
  `VIOLINSENSE_ACE_REPO` + `ACE_STEP_MODEL_PATH` + `MUSICGEN_DEVICE`;
  缺失即诚实 RuntimeError;输出验收 = 有限值 + 非静音)。
- 该 commit 当前在 F/G 线分支(合入 integration 由主代理执行);本文件基线
  仍绑 `3213567`,能力事实按 R6.4 实证写入,不受合入顺序影响。

### 12.6 待主代理后补 / Pending (main agent)

- ACE 真实 E2E(GPU 作业排到后)与 P0/P2 收尾线结果。
- 最终合入 SHA 绑定(本文件 §12.1 的分支 → 主线 SHA)。
