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

当前状态(2026-12-14):
- backend/tests 34 项 + worker 控制流 3 项: 全绿
- tests/ 24 项引擎回归: 全绿(独立复现过 Gemini 报告)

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
