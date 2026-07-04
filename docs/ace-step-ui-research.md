# ACE-Step UI 与开源 AI 音乐生成方案调研

> 目标：为 AI 音乐生成 + 小提琴声学分析项目选择合适的技术路线。
> 时间：2026-07-04。

---

## 1. ACE-Step UI 概览

ACE-Step UI（GitHub: `fspecii/ace-step-ui`）是一个围绕 ACE-Step 1.5 模型构建的开源音乐生成 Web 界面，自称 **“The Ultimate Open Source Suno Alternative”**。

### 1.1 功能结构

| 模块 | 功能 |
|------|------|
| **AI Music Generation** | 完整歌曲生成、纯器乐模式、自定义模式、风格标签、批量生成、AI Enhance、Thinking Mode |
| **高级参数** | Reference Audio、Audio Cover、Repainting、Seed Control、Inference Steps |
| **歌词与提示词** | 歌词编辑器、格式助手、提示词模板、复用历史生成设置 |
| **专业界面** | Spotify 风格 UI、底部播放器、曲库管理、喜欢/播放列表、实时进度、局域网访问 |
| **内置工具** | 音频编辑器（AudioMass）、Stem 分离（Demucs）、视频生成（Pexels）、渐变封面 |

### 1.2 技术栈

| 层级 | 技术 |
|------|------|
| 前端 | React 18、TypeScript、TailwindCSS、Vite |
| 后端 | Express.js、SQLite、better-sqlite3 |
| AI 引擎 | ACE-Step 1.5（通过 Gradio API 调用） |
| 音频工具 | AudioMass、Demucs、FFmpeg |

### 1.3 本地运行要求

| 项目 | 要求 |
|------|------|
| Node.js | ≥ 18 |
| Python | 3.10+，推荐 3.11 |
| NVIDIA GPU | 4GB+ VRAM（无 LLM），12GB+ 推荐（启用 LLM） |
| CUDA | 12.8（Windows Portable Package） |
| FFmpeg | 音频处理 |
| uv | Python 包管理器（推荐） |

### 1.4 启动方式

```bash
# 1. 启动 ACE-Step 1.5 Gradio API（端口 8001）
cd /path/to/ACE-Step-1.5
uv run acestep --port 8001 --enable-api --backend pt --server-name 127.0.0.1

# 2. 启动 ACE-Step UI
cd ace-step-ui
./start.sh        # Linux / macOS
# 或 start.bat    # Windows
```

访问：http://localhost:3000

后端配置：`server/.env`

```env
PORT=3001
ACESTEP_API_URL=http://localhost:8001
DATABASE_PATH=./data/acestep.db
PEXELS_API_KEY=your_key_here   # 可选，视频背景
```

---

## 2. ACE-Step 1.5 模型概览

ACE-Step 1.5 是 ACE Studio 与 StepFun 联合开源的音乐生成模型，**MIT License**。

### 2.1 架构

- **Language Model（LM）**：Omni Planner，负责生成歌曲蓝图（风格、歌词、段落、元数据）。
- **Diffusion Transformer（DiT）**：合成最终 48kHz 立体声音频。

### 2.2 本地 GPU 要求

| GPU VRAM | 推荐 DiT | 推荐 LM | 后端 | 说明 |
|----------|---------|--------|------|------|
| ≤ 6 GB | 2B turbo | 无（DiT only） | — | LM 禁用，INT8 + CPU offload |
| 6–8 GB | 2B turbo | 0.6B LM | pt | 轻量 LM |
| 8–16 GB | 2B turbo/sft | 0.6B / 1.7B | vllm | 按需选择 |
| 16–20 GB | 2B sft / XL turbo | 1.7B | vllm | XL 可能需要 offload |
| 20–24 GB | XL turbo/sft | 1.7B | vllm | XL 可完整加载 |
| ≥ 24 GB | XL sft | 4B | vllm | 最佳质量 |

官方最低：**4 GB VRAM**（DiT-only 模式）。

### 2.3 启动方式

```bash
# Gradio Web UI
uv run acestep

# REST API
uv run acestep-api
```

| 服务 | 默认地址 |
|------|---------|
| Gradio UI | http://localhost:7860 |
| REST API | http://localhost:8001 |

---

## 3. 可直接复用 vs 不能直接复用

### 3.1 ACE-Step UI 可直接学习/参考的部分

| 可学习点 | 说明 |
|----------|------|
| 产品模式设计 | Simple / Custom / Instrumental / Lyrics 等模式划分 |
| 参数面板 | BPM、Key、Duration、Style Tags、Seed、Inference Steps |
| 生成队列与进度 | 实时进度条、队列位置 |
| 曲库管理 | SQLite 本地库、播放列表、喜欢 |
| 底部播放器 | 播放控制、波形展示 |
| 响应式暗色 UI | Spotify 风格，适合音乐产品 |
| 本地优先架构 | 前端 + Express + SQLite + 本地模型 |

### 3.2 不能直接复用的部分

| 风险点 | 说明 |
|--------|------|
| 品牌与文案 | “ACE-Step UI”“Open Source Suno Alternative”“Stop paying for Suno” 等不能直接照搬到我们的项目 |
| 完整功能耦合 | 它是为了替代 Suno 设计的，功能很重；我们只需要其中 2–3 个模式 |
| 第三方依赖 | Demucs、Pexels、AudioMass 等是否需要要看项目范围 |
| 版权暗示 | README 中 “You own everything”“No restrictions” 等表述过于绝对，需审慎 |

### 3.3 建议用法

> **把它当作“产品形态参考 + 本地运行验证基线”，而不是最终产品外壳。**

我们最终应该做一个**简化壳**：

- React 前端
- FastAPI / Node 后端 wrapper
- 只支持 3 个模式：
  1. Prompt → Instrumental
  2. Lyrics → Song
  3. Violin practice backing track
- 本地 output 文件夹 + SQLite 记录

---

## 4. 与 Suno / Udio / ACE Studio 的可学习点

### 4.1 商业产品参考

| 产品 | 类型 | 可学习点 | 不可用点 |
|------|------|---------|---------|
| **Suno** | 云端 text-to-song | 自然的人声、完整的歌曲结构、提示词到成品的快速路径 | 需付费才有商用权、云端不可控、诉讼风险 |
| **Udio** | 云端 text-to-music | 器乐质量高、inpainting / timeline 编辑、长音频 | 付费商用、下载/分轨曾受限、诉讼风险 |
| **ACE Studio** | AI 歌声合成 + 乐器 | 音符级控制、虚拟歌手、DAW 插件 | 不是一键生成，需要 MIDI/歌词，商业 license 需确认 |

### 4.2 对我们产品的启示

- **不要复刻 Suno**：那会让项目变成“工具使用”。
- **参考 ACE Studio 的精细控制思想**：学生可以理解音乐参数（BPM、Key、Style）。
- **参考 ACE-Step UI 的本地优先架构**：数据本地、模型本地、零订阅成本。

---

## 5. 开源替代方案对比

| 方案 | 类型 | 典型 VRAM | 输出长度 | 优势 | 劣势 | License |
|------|------|-----------|---------|------|------|---------|
| **ACE-Step 1.5** | Diffusion + LM | 4–24 GB | 最长 4 分钟+ | 全歌生成、歌词支持、本地快 | 社区较新、XL 需要大显存 | MIT |
| **DiffRhythm 2** | Flow-matching diffusion | ~8 GB | 全歌 | 开源、速度快 | 风格迁移轻、节奏可能不稳 | Apache 2.0 |
| **YuE 7B** | 自回归 LLM | 16–24+ GB | 3–4 分钟 | 歌词对齐好、结构完整 | 显存要求高 | Apache 2.0 |
| **MusicGen / AudioCraft** | 自回归 Transformer | 8–16 GB | ~30 秒（可链式） | 成熟、文档多、易部署 | 无歌声、CC-BY-NC 权重 | Code: MIT；Weights: CC-BY-NC |
| **Stable Audio Open 1.5** | Latent diffusion | 8–12 GB | ~47 秒 | 音色/纹理好 | 不适合完整歌曲、license 需审 | Stability AI Community License |
| **Amphion** | 音频/音乐/语音统一工具包 | 视任务 | 视任务 | 研究友好、统一框架 | 音乐生成仍 beta、门槛高 | Apache 2.0 |
| **HeartMuLa 3B** | Music foundation model | ~16 GB | 视任务 | 新兴方向 | 资料少、生态不成熟 | 需确认 |

### 5.1 选型建议

| 场景 | 推荐方案 |
|------|---------|
| 本地全歌生成 + 歌词 | **ACE-Step 1.5** |
| 纯器乐伴奏/短片段 | ACE-Step 1.5 或 MusicGen |
| 研究 baseline / 快速验证 | MusicGen / AudioCraft |
| 声音设计 / 采样 | Stable Audio Open |
| 跨语音/歌唱/音乐研究 | Amphion |
| 一键体验多模型 | portable-music-server（aivrar） |

---

## 6. License / Attribution / Commercial Use 风险

### 6.1 ACE-Step 1.5

- **License**：MIT（官方仓库确认）。
- **商用**：MIT 允许商用，但需注意：
  - 模型训练数据来源未完全透明，存在行业争议。
  - 生成内容的版权归属在不同司法管辖区仍不明确。
  - 下游 fine-tune checkpoint 可能有不同 license。

### 6.2 ACE-Step UI

- **License**：MIT。
- **注意**：README 中使用 “No restrictions”“You own everything” 等绝对化表述，但作为我们自己的项目对外时，应写得更审慎。

### 6.3 Suno / Udio

- **商用权利**：仅付费订阅用户可获得，且需在生成时就是付费状态。
- **版权免责声明**：平台不保证输出拥有版权。
- **诉讼风险**：2024 年 RIAA 对 Suno 和 Udio 提起版权诉讼，部分已和解，部分仍在进行。

### 6.4 对我们项目的建议

- 对外表述：**local AI music generation experiment / AI music education prototype**。
- 不承诺生成音乐可商用。
- 不在公开 demo 中提供他人受版权保护的歌词或旋律。
- 使用学生原创或公共领域素材作为输入示例。
- 隐私：学生录音不上传云端，本地处理优先。

---

## 7. 结论

- **第一优先级**：ACE-Step 1.5 + ACE-Step UI 作为本地跑通和产品形态参考。
- **备用方案**：MusicGen / AudioCraft 作为研究 baseline。
- **最终产品**：学习 ACE-Step UI 的结构，但做一个更轻量的壳，聚焦：
  - Prompt → Instrumental
  - Lyrics → Song
  - Violin Practice Backing Track
- **法律/版权**：不承诺商用，使用学生原创素材，本地优先。

---

## 参考来源

- [ACE-Step 1.5 GitHub](https://github.com/ace-step/ACE-Step-1.5)
- [ACE-Step 1.5 arXiv](https://arxiv.org/abs/2506.00045)
- [ACE-Step UI GitHub](https://github.com/fspecii/ace-step-ui)
- [ACE-Step 1.5 Review & Comparison 2026 - Heart MuLa](https://heart-mula.com/ace-step)
- [Deploy Open-Source AI Music Generation on GPU Cloud: YuE, ACE-Step, MusicGen, and Stable Audio Open Guide (2026)](https://www.spheron.network/blog/deploy-open-source-ai-music-generation-gpu-cloud-2026/)
- [Best Open-Source AI Music Generators 2026 | IT-JIM](https://www.it-jim.com/blog/best-open-source-ai-music-generator/)
- [Amphion arXiv](https://arxiv.org/pdf/2312.09911v1.pdf)
- [Suno Commercial Use 2026](https://techjacksolutions.com/ai-tools/suno/suno-commercial-use/)
- [Udio 2026 Terms of Service](https://musicmake.ai/blog/udio-terms-of-service-commercial-use-2026)
- [ACE Studio Review 2026](https://techvernia.com/pages/reviews/audio/ace-studio.html)
- [Suno vs Udio 2026](https://techjacksolutions.com/ai-tools/suno/suno-vs-udio/)
