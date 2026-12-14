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
