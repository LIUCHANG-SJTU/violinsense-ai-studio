# CPU / GPU 推理性能矩阵(R7.0 A5)

基线: integration/v04-verified @ 07b4662。
规则: 只记录绑定 Slurm JobID + State + ExitCode 的实测; 无绑定数据的格子
如实标 NOT TESTED, 不估算不外推。输出质量维度 = 客观校验(有限值/非静音
RMS), 不含主观听感评分。

## ACE-Step 1.5(音乐生成)

| 维度 | Self-host CPU(64c512g, OMP=8) | Self-host GPU(a100) |
| --- | --- | --- |
| 端到端产品闭环 | ✅ PASS — job 51555381 COMPLETED, MUSICGEN_E2E_OK | ⏳ NOT TESTED — job 51540608 PD(排队中) |
| 15s 音乐生成耗时 | 200.7s(含推理; rtf=13.38) | ⏳ 待 51540608 |
| 10s 音乐生成耗时 | 121.7s(rtf=12.17, rms=0.088)— job 51547756 | ⏳ 待 51540608 |
| 模型加载 | 常驻缓存(R7.0 A6 改造): 每设备一次, 多任务复用 — 验证 job 51556460 | ⏳ 待 51540608 |
| 峰值内存 | job 51555381 作业内 MaxRSS(见 sacct) | ⏳(A100 历史记录 10.5GiB 无独立产物绑定, 不引用) |
| 输出质量校验 | finite + rms=0.110(15s)/0.088(10s) 非静音 | ⏳ 同上 |
| 种子复现 | — | ⏳ job 51536069 PD |

历史注记: 早期 A100 Functional 轮(job 51499198)sacct 终态 FAILED/1:0,
其 rtf 0.35-0.43 数字与本基线无产物绑定 — 本文档不引用, 以 51540608
终态为准。

## Qwen2.5-Omni 7B(音频理解, Thinker-only)

| 维度 | Self-host CPU(反量化 BF16) | Self-host GPU(AWQ 原生) |
| --- | --- | --- |
| 端到端产品闭环 | ✅ PASS — job 51555947 COMPLETED, OMNI_E2E_OK | ❌ 已知限制 — 定点诊断 job 51556416 |
| 440Hz 单频问答 | 54.3s, 回答 "440.0 Hz"(客观正确) | — |
| 复杂真实音乐 | ⏳ R7.0 D 线验证中 | — |
| 模型加载 | ~15s(GPFS 页缓存热; 冷缓存未测, 如实标注) | ⏳ 待诊断 |
| Talker 语音输出 | 禁用(PI R6.3 授权, 如实标注) | — |

## 常驻复用(R7.0 A6)

- 改造前: 每任务重建 AceStepHandler+LLMHandler(CPU 冷载每次重复)
- 改造后: `_SERVICES` 按设备缓存一次 — **实证 job 51556460 PASS**:
  服务加载恰 1 次(68s), 双任务复用直推(10s 音乐 45.9s rtf=4.59 →
  39.6s rtf=3.96), COMPLETED/4:00
- omni_worker 出生即常驻(模型仅载一次)

## CPU 耗时优化边界(A7 诚实声明)

ACE CPU rtf≈12-13 的主因是 DiT 扩散步数 × 单 batch CPU 算力。可做且不降
质的: 线程数标定(OMP 8/16/32)、复用免冷载(A6 已做)。**不以减少扩散步数
或降采样率换取速度** — 那是输出质量交换, 违反 PI A7 约束。
