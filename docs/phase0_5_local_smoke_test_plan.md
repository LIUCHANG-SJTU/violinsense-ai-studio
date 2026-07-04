# Phase 0.5 · 本地可行性验证报告（Smoke Test 准备）

> 时间：2026-07-04
> 阶段：Phase 0.5，**只做环境检查与计划，不下载大模型、不 clone 大仓库、不安装大量依赖、不启动长任务、不 commit、不 push。**

---

## 0. 本报告的一句话结论

> 这台机器（RTX 5060 / 8GB / Python 3.13 / 已装 librosa+torch）**能跑 ViolinSense 声学分析（CPU，现在就能开始）**，也**有条件跑 ACE-Step 1.5（降配 + 先排两个环境雷）**。
> 按"我们只针对小提琴做自己的、不必最好"的原则，**建议 ViolinSense 线先行，ACE-Step 线并行排雷。**

---

## 1. 实测环境

| 项 | 实测值 | 备注 |
|---|---|---|
| GPU | NVIDIA GeForce RTX 5060 | **Blackwell 新架构（sm_120）**，显存 8151 MiB ≈ 8GB |
| GPU 现占 | 994 MiB（Xwayland） | 可用约 7GB |
| CUDA Driver | 13.1（nvidia-smi） | 仅为驱动版本 |
| nvcc | 未安装 | 不影响推理；PyTorch 自带 CUDA runtime |
| 已装 torch | **2.12.0+cu130，`cuda=True`** | ✅ 已原生支持 5060 Blackwell |
| 已装 librosa | 0.11.0 | ✅ 可做 pyin / F0 分析 |
| 已装 soundfile | 0.14.0 | ✅ 可读写 wav |
| 已装 numpy | 2.4.6 | ✅ |
| Python | **3.13.11** | ⚠️ ACE-Step 官方要求 3.11–3.12 |
| venv | `/home/liuchang/venv`（含以上库） | ViolinSense 可直接复用 |
| Node / npm | v24.16.0 / 11.13.0 | ✅ 远超 ACE-Step UI 的 ≥18 要求 |
| ffmpeg | 6.1.1 | ✅ |
| git | 2.43.0 | ✅ |
| conda | 26.1.1 | ✅ 可建 3.11/3.12 隔离环境 |
| uv | 未安装 | 需安装，或用 conda 替代 |
| CPU | i7-12700KF，20 线程 | 声学分析绰绰有余 |
| 内存 | 15GB（可用 ~12GB） | 声学分析够；ACE-Step CPU offload 时偏紧 |
| 磁盘 | `/` 可用 866GB | ✅ 模型 5–10GB 完全够 |

---

## 2. 能力判定

### 2.1 ACE-Step 1.5：能跑，但降配 + 先排雷

| 维度 | 判定 |
|---|---|
| 显存够不够 | ✅ 8GB 落在 `2B turbo + 0.6B LM, pt backend` 档；DiT-only 更稳 |
| torch 是否支持 5060 | ✅ 当前全局 torch 2.12+cu130 支持；但 ACE-Step 自带依赖可能装旧 torch，**需验证** |
| Python 版本 | ⚠️ 3.13 偏新，ACE-Step 要 3.11/3.12，**建议另建 conda 3.12 环境** |
| 是否能跑 vLLM/XL/Thinking | ❌ 8GB 不建议；这些需要 12GB+ |

**结论**：能跑，但必须降配，且有两个环境风险要先处理（见 §3）。

### 2.2 ACE-Step UI：能跑（前端层面无障碍）

- Node 24 / npm 11 远超要求，前端依赖安装无压力。
- 但它依赖 ACE-Step API 在 8001 端口运行，所以**前置条件是先把 ACE-Step 1.5 跑起来**。
- 建议：ACE-Step 1.5 smoke test 通过后，再装 ACE-Step UI。

### 2.3 ViolinSense 声学分析：现在就能跑（CPU，零额外安装）

- librosa 0.11 / soundfile / numpy / torch 全部已在 `/home/liuchang/venv`。
- pyin 在 CPU 上跑 30 秒音频 < 1 秒。
- **不需要 GPU，不需要下载模型，不需要 clone。**
- 这条线风险最低、最贴学生小提琴背景、作品集叙事最强。

---

## 3. ACE-Step 线的两个必须先排的雷

### 雷 1：Python 3.13 vs ACE-Step 要求 3.11/3.12

- 当前系统 Python 3.13.11，ACE-Step 官方推荐 3.11–3.12。
- 直接在 3.13 上 `uv sync` 可能出现某些 native 依赖编译失败。
- **对策**：用 conda 建一个独立环境。
  ```bash
  conda create -n acestep python=3.12 -y
  conda activate acestep
  ```
  （此为计划，本次未执行。）

### 雷 2：ACE-Step 自带 torch 是否支持 5060 Blackwell

- 5060 是 Blackwell（sm_120），**需要 torch 的 CUDA 12.8+（cu128/cu130）构建**。
- 当前全局 torch 2.12+cu130 ✅ 支持。
- 但 ACE-Step 的 `pyproject.toml` 若 pin 了旧 torch（如 cu121），`uv sync` 装出来的 torch 在 5060 上会报 "no kernel image" 或 CUDA 错误。
- **对策**：装完后先跑 `python -c "import torch; print(torch.cuda.is_available(), torch.cuda.get_device_name(0))"`，确认能识别 5060 再继续。如果不识别，手动覆盖安装 `torch==2.12+cu130`。

---

## 4. 推荐 ACE-Step Smoke Test 参数（首次只跑最小）

| 参数 | 推荐值 | 原因 |
|---|---|---|
| 模式 | **Instrumental** | 先不碰歌词，最简单 |
| DiT | 2B turbo | 8GB 最稳 |
| LM | 0.6B（或 DiT-only） | 省显存 |
| Backend | **pt** | vllm 在 8GB 太重 |
| Duration | **15–30s** | 短，快，省显存 |
| Batch size | **1** | 8GB 必须为 1 |
| Thinking Mode | **OFF** | 需 12GB+ |
| AI Enhance | **OFF** | 首次最小化变量 |
| Repainting / Cover / Stems / Video | **全不碰** | 超出 smoke test 范围 |

只回答三个问题：① 能不能启动；② 能不能出 15–30s 音频；③ 耗时 / 峰值显存 / 主观质量。

---

## 5. 两条线计划

### A 线：ViolinSense 声学分析（建议先行）

理由：零环境风险、零下载、最贴学生背景、符合"针对小提琴做自己的、不必最好"。

| 步骤 | 内容 | 风险 |
|---|---|---|
| A0 | 生成 A4 正弦波 wav（numpy，本地） | 无 |
| A1 | 用 `/home/liuchang/venv` 的 librosa.pyin 跑 F0 | 无 |
| A2 | 计算 mean f0 / cents error / voiced ratio | 无 |
| A3 | 命令行打印结果，确认 A4 误差在 ±10 cents 内 | 无 |
| A4 | （后续）搭最小 FastAPI + 一个上传页 | 低 |

A0–A3 可以在一条命令里完成，几乎瞬时。**本次按约束未执行，等待批准。**

### B 线：ACE-Step 本地生成（并行排雷）

| 步骤 | 内容 | 风险 |
|---|---|---|
| B0 | 装 uv（一条命令，轻量） | 低 |
| B1 | conda 建 python=3.12 环境 | 低 |
| B2 | clone ACE-Step-1.5（仓库小，模型首运行才下 ~5GB） | 中（下载大） |
| B3 | `uv sync` 装依赖 | 中（可能装到旧 torch） |
| B4 | 验证 `torch.cuda.is_available()` 识别 5060 | 中（雷 2） |
| B5 | 启动 API，跑 15–30s instrumental | 中（显存/兼容） |
| B6 | 记录耗时 / 峰值显存 / 输出文件 | 低 |

B 线每一步都可能卡，**不要一口气全跑**，逐步推进，卡住就停下来汇报。

---

## 6. 命令安全分级

### ✅ 现在就可以安全执行（轻量、只读或瞬时）

- 环境检查类（本次已完成）
- ViolinSense A0–A3（生成正弦波 + librosa 分析，秒级，无下载）
- 装 uv（`curl ... | sh`，轻量）

### ⏸️ 需要你点头再执行

- clone ACE-Step-1.5（仓库不大，但首运行下载模型 ~5GB）
- conda 建 3.12 环境（占空间但不重）
- `uv sync`（可能拉大量依赖）
- 启动 ACE-Step API / UI（长任务）

### ❌ 本次明确不做

- 下载 ACE-Step XL / 4B 模型
- 跑 vLLM 后端
- 开 Thinking Mode
- clone ACE-Step UI（等 ACE-Step 跑通再说）
- 写正式产品代码
- commit / push

---

## 7. 建议的下一步顺序

```
1. 批准后先跑 ViolinSense A0–A3（一条命令，秒级）
   → 拿到第一个真实材料：A4 正弦波的 cents error
   → 这就能成为 EvidenceWall 05 的第一个"真实分析样例"

2. 并行：装 uv + conda 建 3.12 环境（轻量）

3. 再决定是否进入 ACE-Step B 线
   → 如果 B 线排雷顺利，AI 伴奏生成作为辅助亮点接入
   → 如果 B 线卡住，也不影响主线，ViolinSense 照常推进
```

---

## 8. 与项目战略的对齐

- 错题系统：P1 Freeze（只修 bug）。
- 主站 EvidenceWall：已更新，等 push。
- AI 音乐方向 Phase 0：规划包完成。
- **AI 音乐方向 Phase 0.5（本报告）：环境确认完成，ViolinSense 可立即开工，ACE-Step 有条件可跑。**
- 下一步：等你批准 A 线（ViolinSense 秒级验证）或 B 线（ACE-Step 排雷）。
