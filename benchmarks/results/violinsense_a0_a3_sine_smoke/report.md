# ViolinSense A0–A3 Sine Smoke Test · 验证报告

> 时间：2026-07-04
> 环境：`/home/liuchang/venv`（librosa 0.11.0 / soundfile 0.14.0 / numpy 2.4.6 / torch 2.12.0+cu130）
> 机器：i7-12700KF CPU（本测试纯 CPU），未使用 GPU

---

## 1. 目标

验证本地 ViolinSense 声学分析 pipeline 是否能跑通：

```
生成 A4=440Hz 正弦波
→ librosa 提取 F0
→ 计算 mean_f0 / cents_error / voiced_ratio
→ 输出结果
```

不下载模型、不 clone、不安装重依赖、不启动长任务、不 commit、不 push。

---

## 2. 输入

| 项 | 值 |
|---|---|
| 波形 | 正弦波 |
| 目标频率 | 440 Hz（A4） |
| 采样率 | 22050 Hz |
| 时长 | 3.0 秒 |
| 振幅 | 0.2 |
| F0 搜索范围 | A3 (220 Hz) – A5 (880 Hz) |

---

## 3. 核心数值（result.json）

### 主引擎：librosa.pyin

| 指标 | 值 | 期望 | 判定 |
|---|---|---|---|
| mean_f0_hz | **440.000** | ≈ 440 | ✅ |
| median_f0_hz | **440.000** | ≈ 440 | ✅ |
| std_f0_hz | **0.000** | 越小越好 | ✅ |
| mean_cents_error | **0.000** | ≈ 0 | ✅ |
| median_cents_error | **0.000** | ≈ 0 | ✅ |
| voiced_ratio | **1.00** | 高 | ✅ |
| stable_frames_ratio（±10 cents） | **1.00** | 高 | ✅ |
| frames_total | 130 | — | — |
| frames_voiced | 130 | — | — |

### 备用引擎：librosa.yin（fallback）

| 指标 | 值 |
|---|---|
| mean_f0_hz | 440.366 |
| median_f0_hz | 440.364 |
| std_f0_hz | 0.108 |
| mean_cents_error | 1.440 |
| median_cents_error | 1.431 |
| voiced_ratio | 1.00 |
| stable_frames_ratio（±10 cents） | 1.00 |

> yin 有约 1.4 cents 的系统偏高，这是 yin 在正弦波上的已知行为；pyin 在本测试中无此偏差。真实小提琴录音建议以 **pyin 为主、yin 为辅**。

---

## 4. 验收结论

| 验收项 | 标准 | 实际 | 结果 |
|---|---|---|---|
| mean_f0 接近 440 | ±2 Hz | 440.000 | ✅ PASS |
| median_f0 接近 440 | ±2 Hz | 440.000 | ✅ PASS |
| mean_cents_error 接近 0 | ±5 cents | 0.000 | ✅ PASS |
| voiced_ratio 较高 | ≥ 0.9 | 1.00 | ✅ PASS |

**整体：✅ 通过。**

---

## 5. 生成文件

| 文件 | 路径 |
|---|---|
| 正弦波音频 | `runs/violinsense_a0_a3_sine_smoke/a4_440_sine.wav` |
| 结果 JSON | `runs/violinsense_a0_a3_sine_smoke/result.json` |
| 分析脚本 | `runs/violinsense_a0_a3_sine_smoke/analyze.py` |
| 本报告 | `runs/violinsense_a0_a3_sine_smoke/report.md` |

---

## 6. 这证明了什么

- 本地声学分析 pipeline **完全跑通**，纯 CPU、零下载、秒级（< 1 秒）。
- librosa.pyin 在干净单音上的 F0 估计**精度极高**（cents error = 0）。
- 这套 pipeline 可以直接迁移到真实小提琴录音，只是需要：
  - 放宽 F0 搜索范围（小提琴 G3 ≈ 196Hz 到 E7 ≈ 2637Hz）；
  - 处理揉弦、双音、起音瞬态带来的 voiced_ratio 下降；
  - 在结果中接受更大的 cents std（真人演奏不可能像正弦波一样 0 偏差）。

---

## 7. 下一步：是否可以换真实小提琴录音

**可以。** 建议采集三段样例，逐级提升难度：

| 样例 | 时长 | 用途 | 预期难度 |
|---|---|---|---|
| A4 单音 | 3–5 秒 | 最接近本测试，验证 pipeline 迁移 | 低 |
| A 大调音阶 | 10–20 秒 | 验证多音、换音、连续 F0 | 中 |
| 简单旋律片段 | 15–30 秒 | 验证真实练习场景 | 中高 |

采集要求：
- 安静环境、单声部、尽量 WAV；
- 知道每段对应的目标音高（用于 cents error 计算）；
- 录音文件放到 `runs/violinsense_a4_real_samples/`。

换真实录音后，验收标准应放宽（例如 mean_cents_error 在 ±15 cents 内即视为合理，voiced_ratio ≥ 0.7），因为真人演奏有揉弦和表情音高。

---

## 8. 约束遵守确认

- [x] 未下载模型
- [x] 未 clone 仓库
- [x] 未安装重依赖（仅用已有 venv）
- [x] 未启动长任务（全流程 < 1 秒）
- [x] 未接 FastAPI / 前端
- [x] 未碰 ACE-Step
- [x] 未 commit
- [x] 未 push
