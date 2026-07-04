# ViolinSense AI · MVP 产品规划

> 面向高水平小提琴学生的 AI 声学分析与练习反馈平台。
> 当前阶段：规划，不写正式产品代码。

---

## 1. MVP 功能范围

### 1.1 做哪些

| 功能 | 说明 | 优先级 |
|------|------|--------|
| 上传小提琴录音 | 支持 WAV / MP3 / M4A，≤30 秒，单声部 | P0 |
| 录音参数选择 | 选择目标音高/把位/练习片段 | P0 |
| 音高曲线分析 | 使用 librosa.pyin 提取 F0 | P0 |
| cents error 计算 | 与目标频率比较 | P0 |
| 音准稳定性 | stable frames ratio | P0 |
| voiced ratio | 有效发声帧比例 | P0 |
| 规则化反馈 | 偏高/偏低/稳定/嘈杂等文字建议 | P0 |
| 可视化图表 | pitch curve、目标线、cents error | P0 |
| 练习历史 | 本地 SQLite 存储录音元数据与结果 | P1 |
| 项目故事页 | 作品集叙事：动机、方法、结果、局限 | P1 |
| 本地 AI 伴奏生成 | 调用 ACE-Step 1.5 生成练习伴奏（可选） | P2 |

### 1.2 不做哪些

| 不做 | 原因 |
|------|------|
| 实时录音分析 | 增加延迟和浏览器音频处理复杂度 |
| 多声部/双音分析 | 超出 MVP 技术范围 |
| 真实 AI 模型训练 | 使用现有 MIR 方法即可 |
| 云端同步 / 账号体系 | 增加合规与成本 |
| 付费系统 | 非商业项目 |
| 完整 DAW 功能 | 不是音乐工作站 |
| 视频生成 | 超出范围 |
| Stem 分离 | 可后续扩展 |

---

## 2. 页面列表

| 页面 | 用途 | 核心组件 |
|------|------|---------|
| **Landing** | 介绍 ViolinSense AI | Hero、价值卡片、开始按钮 |
| **Upload** | 上传/录制小提琴音频 | 拖拽上传、录音按钮、目标音选择 |
| **Analysis Loading** | 分析中状态 | 进度指示、步骤标签 |
| **Dashboard** | 分析结果 | Waveform、PitchCurve、MetricCards、FeedbackPanel |
| **History** | 练习历史 | 录音列表、趋势图、导出按钮 |
| **Physics** | 物理解释 | 频率、波长、振幅、共振卡片 |
| **Story** | 作品集故事 | 动机、方法、结果、局限、下一步 |
| **Teacher Review** | 老师查看（可选） | 录音列表、评论、评分 |
| **AI Music Studio** | 本地伴奏生成 | Prompt 输入、参数面板、生成队列 |
| **Settings** | 本地设置 | 数据导出/清除、模型配置 |

---

## 3. 后端分析方法

### 3.1 技术栈

| 层级 | 选择 | 原因 |
|------|------|------|
| 后端框架 | FastAPI | Python 音频生态好、UploadFile 文档完善 |
| 音频分析 | librosa.pyin | 可解释、可控、有文档 |
| 音频转 MIDI（可选） | Spotify Basic Pitch | 更好的音符事件展示 |
| 浏览器端特征（可选） | Meyda | RMS、spectral centroid、brightness |
| 存储 | SQLite + 本地磁盘 | MVP 最简单 |
| 数据库 | SQLite | 练习历史 |

### 3.2 核心指标

| 指标 | 公式/方法 | 学生解释 |
|------|----------|---------|
| F0（基频） | librosa.pyin | 音高随时间变化 |
| Cents error | `1200 * log2(f_measured / f_target)` | 正 = 偏高，负 = 偏低 |
| Voiced ratio | voiced frames / total frames | 有效发声比例 |
| Stable frames ratio | frames within ±X cents / voiced frames | 音准稳定性 |
| Loudness | RMS energy | 响度 |
| Brightness | Spectral centroid | 音色亮度 |

### 3.3 API 契约（MVP）

```http
POST /api/analyze
Content-Type: multipart/form-data

file: <audio file>
target_note: "A4"   # optional
```

```json
{
  "recording_id": "rec_20260704_001",
  "duration_sec": 12.5,
  "sample_rate": 22050,
  "engine": "librosa.pyin",
  "target_reference": "A4=440Hz",
  "summary": {
    "mean_f0_hz": 441.2,
    "mean_cents_error": 4.7,
    "median_cents_error": 3.1,
    "voiced_ratio": 0.91,
    "stable_frames_ratio": 0.74
  },
  "pitch_curve": [
    {"time": 0.0, "f0": 438.5, "cents": -5.9},
    {"time": 0.05, "f0": 441.0, "cents": 0.0}
  ],
  "feedback": [
    "Your average pitch was close to the target.",
    "The middle of the phrase was more stable than the beginning.",
    "Try a slower bow start for the first two notes."
  ]
}
```

---

## 4. 本地 GPU / CPU 能做什么

### 4.1 小提琴声学分析

| 环境 | 能力 |
|------|------|
| CPU | 完全可以跑 librosa.pyin，30 秒音频 < 1 秒 |
| GPU | 不是必须 |

### 4.2 AI 音乐生成

| 环境 | 能力 |
|------|------|
| CPU | 极慢，不推荐 |
| 4–6 GB GPU | ACE-Step 1.5 DiT-only，可生成短器乐 |
| 8–12 GB GPU | ACE-Step 1.5 + 0.6B/1.7B LM，可生成带歌词歌曲 |
| 16–24 GB GPU | 可开 Thinking Mode、XL 模型 |

### 4.3 推荐本地验证配置

- **最低**：NVIDIA GTX 1060 6GB + CUDA 12.x
- **舒适**：NVIDIA RTX 3060 12GB / 4060 8GB
- **理想**：NVIDIA RTX 3090/4090 24GB

---

## 5. 4 周 Roadmap

### Week 1：研究与静态 UI

| 任务 | 输出 |
|------|------|
| 确认 ACE-Step 1.5 本地可跑 | 环境检查报告 |
| 用 Google Stitch 出 3 个视觉方向 | UI moodboard |
| 确定设计系统 | color/tokens/typography |
| 搭建前端脚手架 | React + Vite + Tailwind |
| 实现静态页面壳 | Landing、Upload、Dashboard、History、Story |

### Week 2：后端分析与连接

| 任务 | 输出 |
|------|------|
| 搭建 FastAPI 后端 | `/api/health`、`/api/analyze` |
| 实现 librosa.pyin 分析 | 返回 pitch curve 与 summary |
| 前端上传并展示结果 | 文件选择、加载状态、结果页 |
| 添加规则化反馈 | sharp/flat/stable/noisy |
| 写单元测试 | sine wave A4 测试通过 |

### Week 3：历史与可视化

| 任务 | 输出 |
|------|------|
| SQLite 本地存储 | 录音元数据 + 结果 JSON |
| Practice History 页面 | 列表、趋势图 |
| 图表组件 | PitchCurve、CentsError histogram |
| Physics Explanation 页面 | 频率/振幅/共振卡片 |
| Story 页面 | 作品集叙事 |

### Week 4：AI 伴奏生成与包装

| 任务 | 输出 |
|------|------|
| 接入 ACE-Step 1.5 本地 API | Prompt → Instrumental |
| AI Music Studio 页面 | 风格、BPM、Key、Duration、生成队列 |
| 生成练习伴奏示例 | 3–5 个本地 sample |
| 录制 demo 视频 | 学生出镜讲解 |
| 准备海报与 README | 无密钥、可本地运行 |

---

## 6. 数据 Schema（MVP）

### 6.1 recordings 表

```sql
CREATE TABLE recordings (
  id TEXT PRIMARY KEY,
  student_id TEXT,
  piece TEXT,
  target_note TEXT,
  duration_sec REAL,
  sample_rate INTEGER,
  file_path TEXT,
  created_at TEXT,
  mean_f0_hz REAL,
  mean_cents_error REAL,
  median_cents_error REAL,
  voiced_ratio REAL,
  stable_frames_ratio REAL,
  feedback TEXT  -- JSON array
);
```

### 6.2 generated_tracks 表（AI Music Studio）

```sql
CREATE TABLE generated_tracks (
  id TEXT PRIMARY KEY,
  prompt TEXT,
  style TEXT,
  bpm INTEGER,
  key_signature TEXT,
  duration INTEGER,
  status TEXT,  -- pending / done / failed
  output_path TEXT,
  created_at TEXT
);
```

---

## 7. 安全与隐私约束

- 学生录音不上传公共云。
- 云存储仅在后端使用临时凭证或签名 URL。
- 不将 AccessKey / SecretKey 写进前端或仓库。
- 公开 demo 使用学生授权后的样例录音。
- 生成音乐不用于商业发布。

---

## 8. 成功标准

- [ ] 本地前端 + 后端可运行。
- [ ] 上传 WAV 后 3 秒内返回分析结果。
- [ ] A4 sine wave 的 cents error 在 ±10 cents 内。
- [ ] 真实小提琴录音能显示合理 pitch curve。
- [ ] 练习历史页面能列出多次录音。
- [ ] 能生成至少一个 30 秒本地 AI 伴奏。
- [ ] README 能让外部老师/顾问复现。
- [ ] 仓库无密钥、无大文件、无敏感录音。

---

## 9. 下一步

进入 `docs/ai-music-next-commands.md` 查看本地验证命令清单。
