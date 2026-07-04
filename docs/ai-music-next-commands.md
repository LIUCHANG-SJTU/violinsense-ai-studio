# AI 音乐方向 · 本地验证命令清单

> 不提交、不 push，只在本地做研究和验证。
> 运行前请确保：NVIDIA 显卡、CUDA 12.x、Python 3.11、Node.js 18+、uv、ffmpeg。

---

## 1. 环境基线检查

### 1.1 检查 GPU / CUDA

```bash
# NVIDIA GPU
nvidia-smi

# CUDA 版本
nvcc --version

# 检查 cudnn（可选）
python -c "import torch; print(torch.backends.cudnn.enabled)"
```

### 1.2 检查 Python / Node / uv / ffmpeg

```bash
python --version        # 3.11 或 3.12
node --version          # ≥ 18
npm --version
uv --version
ffmpeg -version
```

### 1.3 安装 uv（如果还没有）

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

---

## 2. ACE-Step 1.5 本地验证

### 2.1 克隆与安装

```bash
mkdir -p ~/ai-music-research
cd ~/ai-music-research

git clone https://github.com/ACE-Step/ACE-Step-1.5.git
cd ACE-Step-1.5
uv sync
```

### 2.2 启动 Gradio Web UI（本地浏览器可用）

```bash
uv run acestep
```

默认打开：http://localhost:7860

### 2.3 启动 REST API（ACE-Step UI 需要）

```bash
uv run acestep-api
```

默认地址：http://localhost:8001

### 2.4 仅做最小 smoke test

```bash
# 1. 启动 API
uv run acestep --port 8001 --enable-api --backend pt --server-name 127.0.0.1

# 2. 在另一个终端测试健康检查
curl http://localhost:8001/health

# 3. 查看 API 文档（如果提供）
open http://localhost:8001/docs
```

### 2.5 记录输出样例

```bash
mkdir -p ~/ai-music-research/ace-step-samples
```

在 Gradio UI 中：

1. 选择 **Instrumental** 模式。
2. Prompt 输入：`warm piano accompaniment, A major, 80 bpm, 30 seconds`
3. Duration 设为 30。
4. 点击生成。
5. 下载输出到 `~/ai-music-research/ace-step-samples/`。
6. 记录：GPU 型号、VRAM、生成耗时、输出文件名。

---

## 3. ACE-Step UI 本地验证

### 3.1 克隆与安装

```bash
cd ~/ai-music-research

git clone https://github.com/fspecii/ace-step-ui.git
cd ace-step-ui

# 安装前端依赖
npm install

# 安装后端依赖
cd server
npm install

# 复制环境配置
# Linux/macOS:
cp .env.example .env
# Windows:
# copy .env.example .env
```

### 3.2 修改后端 `.env`

```env
PORT=3001
ACESTEP_API_URL=http://localhost:8001
DATABASE_PATH=./data/acestep.db
# PEXELS_API_KEY=      # 留空，不用视频功能
```

### 3.3 启动

```bash
# 确保 ACE-Step API 已经在端口 8001 运行

# Linux / macOS
cd ~/ai-music-research/ace-step-ui
./start.sh

# Windows
# start.bat
```

访问：http://localhost:3000

### 3.4 Smoke Test 清单

- [ ] 前端能打开。
- [ ] 能进入 Create Music 页面。
- [ ] Instrumental 模式能提交生成。
- [ ] 生成完成后能在 Library 看到曲目。
- [ ] 底部播放器能播放。

---

## 4. ViolinSense 后端最小验证（可选提前验证）

### 4.1 创建虚拟环境

```bash
cd ~/ai-music-research
mkdir violinsense-ai
cd violinsense-ai
python -m venv .venv
source .venv/bin/activate
# Windows: .venv\Scripts\activate

pip install fastapi uvicorn python-multipart librosa soundfile pydantic
```

### 4.2 生成测试音频

```bash
python - <<'PY'
import numpy as np
import soundfile as sf

sr = 22050
t = np.linspace(0, 2, 2 * sr)
f0 = 440.0  # A4
x = 0.3 * np.sin(2 * np.pi * f0 * t)
sf.write("a4_sine.wav", x, sr)
print("generated a4_sine.wav")
PY
```

### 4.3 快速分析测试

```bash
python - <<'PY'
import librosa
import numpy as np

y, sr = librosa.load("a4_sine.wav", sr=22050)
f0, voiced_flag, voiced_prob = librosa.pyin(y, fmin=librosa.note_to_hz('C2'), fmax=librosa.note_to_hz('C7'))
valid = f0[~np.isnan(f0)]
print(f"mean f0: {np.mean(valid):.2f} Hz")
print(f"target A4: 440.0 Hz")
print(f"cents error: {1200 * np.log2(np.mean(valid) / 440.0):.2f}")
print(f"voiced ratio: {np.mean(voiced_flag):.2f}")
PY
```

---

## 5. 输出记录模板

每次本地验证后，请记录到 `~/ai-music-research/runs/YYYY-MM-DD/`：

```
runs/
  2026-07-04/
    ace-step-smoke-test.md
    sample-instrumental-01.wav
    sample-lyrics-01.wav
    gpu-info.txt
    timing.txt
```

### 5.1 记录内容

```markdown
# 2026-07-04 ACE-Step Smoke Test

## 环境
- GPU: NVIDIA RTX 3060 12GB
- CUDA: 12.8
- Python: 3.11
- Backend: pt

## 测试项
- Instrumental prompt: warm piano accompaniment, A major, 80 bpm, 30 seconds
- Duration: 30s

## 结果
- 生成耗时: 18s
- VRAM 峰值: 6.2GB
- 输出: sample-instrumental-01.wav
- 主观评价: 钢琴音色自然，节奏稳定

## 问题
- 无
```

---

## 6. 常见问题排查

| 问题 | 排查 |
|------|------|
| `uv: command not found` | 重新安装 uv，或检查 PATH |
| `CUDA out of memory` | 用 `--backend pt`，batch=1，关闭 Thinking Mode，缩短 duration |
| `ACE-Step not reachable` | 确认启动了 `--enable-api` |
| 生成结果 0:00 | 安装 ffmpeg 并加入 PATH |
| 前端连不上后端 | 检查 `server/.env` 的 `ACESTEP_API_URL` |
| 模型下载慢 | 第一次运行会自动下载 ~5GB，可提前准备 |

---

## 7. 安全提醒

- 不要将 API Key、云凭证写入 `.env` 后提交。
- 不要上传学生真实录音到公开仓库。
- 生成音乐仅用于本地实验和学生作品集，不对外商用。
- 运行结束后关闭 Gradio/API 服务，避免端口暴露。

---

## 8. 后续动作

1. 先跑通 ACE-Step 1.5 的 Instrumental smoke test。
2. 再跑 ACE-Step UI，记录可学习点和不可复用点。
3. 根据本地 GPU 实际情况，决定 ViolinSense AI 是否接入 AI 伴奏生成。
4. 汇报结果后再决定是否进入产品代码阶段。
