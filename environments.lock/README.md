# 环境依赖锁定 / Environment version locks

四个独立运行环境的 `pip freeze` 快照(2026-12-14 生成)。**禁止后续 pip 安装
意外升级 PyTorch 族** — 安装任何新包时必须带约束:

Four independent runtime environments, frozen 2026-12-14. **Never let a pip
install upgrade the torch family** — always install with the constraint:

```bash
pip install <pkg> -c environments.lock/<env>.txt
```

| 文件 | 环境 | 用途 | 关键锁定 |
| --- | --- | --- | --- |
| `vsai.txt` | vsai (py3.12) | FastAPI 后端 + PostgreSQL + CPU 声学 | numpy/librosa/psycopg |
| `vsomni.txt` | vsomni (py3.10) | Qwen2.5-Omni-7B-AWQ 推理 | torch==2.5.1+cu121, transformers==4.57.1 |
| `vsace.txt` | vsace (py3.11) | ACE-Step 1.5 推理(完全隔离) | torch==2.5.1+cu121, torchvision==0.20.1+cu121, transformers==4.57.1, accelerate==1.3.0 |
| `vsdl.txt` | vsdl (py3.12) | 模型下载工具(ms-hub) | modelscope-hub |

约束背景(勿改):
- 集群驱动 545.23.08 → CUDA 运行时上限 12.3, cu126/cu128 轮子不可用
- ACE 官方要求 transformers>=4.51,<4.58; accelerate≥1.4 需要 torch≥2.6, 故锁 1.3.0
- transformers 4.57.1 同时满足 Qwen2.5-Omni(≥4.52)与 ACE-Step(<4.58)

## CUDA 轮子来源与重建命令 / Wheel source & rebuild commands

torch 族轮子**只来自 PyTorch 官方 cu121 索引**(不是 PyPI 默认 — PyPI 默认是
cu124/cu128 fat wheel, 与驱动 545 不兼容)。重建任一环境:

```bash
# 1) 建空 venv(绝不带 --system-site-packages — 会泄漏底座环境的 cu126 nvidia 库)
<base-python> -m venv ~/venvs/<name>
# 2) torch 族从 cu121 索引(自动带齐 nvidia-* 依赖)
~/venvs/<name>/bin/pip install torch==2.5.1+cu121 torchaudio==2.5.1+cu121 \
    --index-url https://download.pytorch.org/whl/cu121
# 3) 其余依赖带约束安装
~/venvs/<name>/bin/pip install -r environments.lock/<name>.txt \
    -c environments.lock/<name>.txt --no-deps   # 或逐包装
# 4) 验证
~/venvs/<name>/bin/pip check && ~/venvs/<name>/bin/python -c "import torch; print(torch.__version__)"
```

## 已知无害抱怨 / Known benign pip-check complaints

- vsomni(继承 MLgpu 底座): python-pptx 缺 lxml、huggingface-hub 版本抱怨 —
  均为底座历史遗留, 与 torch 推理栈无关, 不在本项目修复范围(不污染其他项目环境)。
- vsai: `setuptools==80.10.2`(<81)为 basic-pitch 的 `pkg_resources` 所需, 锁定勿升。

