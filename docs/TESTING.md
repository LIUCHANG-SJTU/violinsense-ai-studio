# Testing & Verification Guide

统一测试入口与当前已验证状态。历史报告(TEST_REPORT_V04 等)已被本文件取代;
过期的阶段性结论以本页为准。所有退出码由 sbatch 包装真实传播(见 §0)。

## 0. 退出码纪律(所有包装脚本的统一模式)

```bash
set -uo pipefail
python -u "$SCRIPT" 2>&1 | tee "$LOGFILE"   # 完整日志落盘, 不截断
rc=${PIPESTATUS[0]}
echo "PROGRAM_EXIT=$rc"
exit "$rc"                                   # Slurm 退出码 = 程序退出码
```

禁止 `echo $?` 后继续执行其他命令、禁止 `| tail` 截断原始日志、禁止以
清理命令的退出码结束作业。

## 1. 单元与契约测试(CPU, 数秒)

```bash
PYTHONPATH=. pytest backend/tests -q            # 声学引擎 + API 契约 + Worker 控制流
PYTHONPATH=. python -m unittest discover -s tests -v   # V0.3/V0.4 引擎回归(24 项)
```

当前状态(2026-12-17, V1.0-R6):
- backend/tests: **471 passed / 25 honest skip**(计数含 parameterize 展开, 269 个测试
  函数);独立复现 job **51496843** @ `3213567`(R5 终验 job 51481710 同数)。25 条 skip
  逐条归档见 §6(skip 台账), 无一例"因失败而 skip"。
- tests/ 24 项纯 stdlib 引擎回归: 全绿
- web `npm test`: 93/93 真绿(脏 `.test-tmp` 假绿已根除, 见 ACCEPTANCE.md D6)

## 2. 数据库与迁移(CPU sbatch)

```bash
sbatch scripts/pg_verify.sbatch   # 真 PG: 12 项队列语义 + alembic + 旧库增量迁移
```

- 按 SLURM_JOB_ID 隔离实例(md5 随机口令), trap 销毁, 不触碰正式库
- 最近证据: PG_VERIFY_OK / ALEMBIC_RC=0 / MIGRATION_LEGACY_RC=0

## 3. 全链路集成(CPU sbatch)

```bash
sbatch scripts/integration_cpu.sbatch         # 18 项: health/models/analysis/幂等/maestro
sbatch scripts/integration_transcribe.sbatch  # 转录闭环: 上传→Worker→MIDI 下载
```

- 最近证据: INTEGRATION_OK(18/18); 转录闭环 succeeded + 真实 MIDI 下载

## 4. 专业引擎与模型(CPU/GPU sbatch)

| 入口 | 内容 | 最近证据 |
| --- | --- | --- |
| `sbatch scripts/basic_pitch_adapter.sbatch` | ONNX 转录 + P/R/F1 指标 | 6/6; P=0.5/R=1.0/F1=0.667(谐波伪影=P2-A 基线) |
| `sbatch scripts/pitch_baselines.sbatch` | YIN/pYIN/torchcrepe 三方对比 | 12/12 门槛通过 |
| `scripts/preflight_vsace.py` | ACE-Step CPU 预验证 | 8/8 |
| `sbatch scripts/preflight_vsomni.sbatch` | Qwen CPU 预验证 | REQUIRED 4/4(Processor/音频/图片预处理) |
| Matchmaker | 官方示例复现 | 107 帧/五档 1.0/RTF=0.084(合成演奏基线) |
| `sbatch scripts/gpu_smoke_omni.sbatch` | Qwen GPU 七项能力 | 排队中 |
| `sbatch scripts/gpu_smoke_ace.sbatch` | ACE-Step GPU 生成 | 排队中 |

## 5. 诚实标注约定

- 合成受控信号 ≠ 真实演奏泛化; 冒烟成功 ≠ 精度达标; HTTP 200 ≠ 浏览器验收
- GPU 作业排队/运行/终态用 `sacct -X -j <ids>` 查询(顶层作业, 避免子步骤重复)
- 精度数字(如 Basic Pitch F1=0.667)是当前真实水平, 作为原创算法研究的正式基线

## 6. Skip 台账(25 项逐条归类 / Skip ledger)

证据: job **51496843** stage E(`PYTHONPATH=. pytest backend/tests -q -rs`,
@ `3213567`, 2026-12-17);与 R5 终验 job 51481710 的 25 条逐一相同。
纪律: **任何"因失败/报错而 skip"必须修复或改名, 不许遮掩** — 本台账逐条核对,
25 条全部是**显式环境前置声明**(skipif 谓词), 无一例失败伪装。

### 6.1 workspace PG 集成层 — 23 项(分类: 环境依赖; 上层已真跑覆盖)

- 文件: `backend/tests/test_workspace.py`(行 426/465/482/529/553/579/630/695/712/
  737/763/790/805/844/861/884/947/986/1024/1040/1076/1200/1277)
- skip 原因(逐条原文): `workspace PG integration requires a real PostgreSQL
  (scripts/workspace_pg_test.sbatch injects it); honestly skipped:
  WORKSPACE_TEST_DATABASE_URL not set to a postgres DSN`
- 归类: **环境依赖** — 需要真实 PostgreSQL 实例(集群计算节点无常驻 PG)。
  裸跑(`pytest backend/tests`)无 DSN 时如实跳过, **绝不降级 SQLite/内存冒充**。
- 上层覆盖: **已被 L2 真跑覆盖** — QA 矩阵 L2 作业内自起 job-private PG 注入
  DSN 后全部真跑: **32/32 passed, 0 skipped**(job 51481710, 含 workspace 全
  生命周期/版本链/七类资产/consent + 真实迁移链)。即: 这 23 项不是"没人验",
  而是"验它需要 PG, 有 PG 时全绿"。
- 复跑入口: `sbatch scripts/workspace_pg_test.sbatch`(独立)或
  `sbatch scripts/qa_matrix.sbatch`(L2)。

### 6.2 OMR 真实推理 opt-in — 2 项(分类: 环境依赖 + 显式 opt-in 门控)

| 位置 | 原文原因 | 归类 | 真跑覆盖 |
| --- | --- | --- | --- |
| `backend/tests/test_omr.py:457` | `opt-in real inference (set VIOLINSENSE_TRANSKUN_REAL=1); standard regression must stay fast and node-independent` | **环境依赖(重权重 opt-in)**: Transkun 真权重推理慢且依赖权重目录, 常规回归保持快速与节点无关; 置 `VIOLINSENSE_TRANSKUN_REAL=1` 即真跑 | Score Studio E2E(job 51481525 rc=0, Transkun 真权重推理全链)+ `benchmarks/results/transkun_vs_basicpitch.json` 真实产物 |
| `backend/tests/test_omr.py:720` | `honest skip: audiveris available=True sample=unset (set VIOLINSENSE_OMR_SAMPLE)` | **环境依赖(样例未挂)**: Audiveris JVM 本体在则 `available=True`, 但真样例需显式指定; 置 `VIOLINSENSE_OMR_SAMPLE` 即真跑 | `scripts/audiveris_recognize_test.sbatch`(真实 OMR 产物链, benchmarks/results/audiveris_omr_real.json) |

### 6.3 结论

- 25 = 23(PG 层, L2 全覆盖)+ 2(OMR opt-in, 专项作业覆盖)。
- 0 项因断言失败/导入错误/超时而被 skip; 0 项以 skip 掩盖缺陷。
- 三类分布: 环境依赖 25 / 上层覆盖 23 / 硬件缺席 0(OMR JVM 属可选外部进程,
  未安装时同样机制如实跳过 — 见 `test_omr.py` skipif 谓词)。

### 6.4 发布验收双形态核验(scripts/preview_verify.sbatch)

| 入口 | 内容 | 最近证据 |
| --- | --- | --- |
| `sbatch scripts/preview_verify.sbatch` | vite preview(纯静态 = Cloudflare Pages 形态) + loopback uvicorn(零环境)双形态: Browser Local Mode / SPA 深链 / 自托管文案 / 503 诚实降级 + dist 完整性 + 产物安全扫描 + §6 skip 审计 | job **51496843** @ `3213567`(overall_rc=0) |

