# AGENTS.md — Engineering & Architecture Conventions

This repository is **ViolinSense AI Studio** (single product, single repository, unified architecture).

## Non-Negotiable Engineering Rules

1. **Zero Mandatory Env Vars**: The web app and Python pure-stdlib engines MUST start and pass tests with no `.env` file, no API keys, and no cloud services.
2. **No Fabricated Data or Scores**:
   - Never seed fake user practice history, fake exam totals, or fake GPU generation outputs.
   - Always label synthetic vs. real-world benchmarks, Browser Procedural Synth vs. ACE-Step GPU, and Platform Self-Checks vs. Official ABRSM Grades.
3. **Security & Secrets**:
   - API keys (optional BYOK) live strictly in server-side `.env` variables. Never expose secrets in `VITE_*`, browser storage, or Git.
   - Never hardcode private filesystem paths or server hostnames in tracked files.
4. **Database & Migrations**:
   - PostgreSQL is the primary self-hosted database (`backend/app/database/schema.sql`, `backend/alembic/`).
   - Browser Local Mode uses IndexedDB (`web/src/lib/mediaLibrary.ts`) for offline persistence.
5. **Exact Domain Math**:
   - ABRSM exam total MUST equal `piece_a (0..30) + piece_b (0..30) + piece_c (0..30) + scales_arpeggios (0..21) + sight_reading (0..21) + aural (0..18) = 150`.
   - Keep `engines/accompaniment/exam_scoring.py` and `web/src/lib/examScoring.ts` strictly synchronized.
6. **Styling & Themes**:
   - Use CSS-variable semantic tokens (`studio-surface`, `studio-inset`, `studio-input`, `text-on-surface`, `text-silver-meta`) so both Dark (Graphite) and Light (Warm Ivory) themes maintain high contrast.
7. **Verification Before Pushing**:
   - `PYTHONPATH=. python3 -m unittest discover -s tests -v`
   - `npm run build && npm run lint`

---

## Repository Governance & Storage Hygiene (V0.5+, 2026-12-14)

以下规则与 rule.md 配合执行; 违反同 weakness-test 同级处理。

### 文件卫生
- `runs/`、缓存、过程日志**不进 Git**; 结构化实验证据(小 JSON/指标表)归档 `benchmarks/results/`
- Slurm 日志每类保留最近 2 份; 已终态确认的旧日志直接删
- `scripts/cleanup_workspace.sh` 默认 **--dry-run**, `--apply` 才实际删除;
  删除前必须 `sacct/squeue` 核对作业终态; 正式库/模型/数据集/用户音频/Git 文件永久排除
- 服务器小文件(inode)与磁盘同样管理: 同类实验合并统一结果文件, 数据集用集中式格式

### 仓库结构
- 一个功能一个主要实现, 一个问题一份权威说明, 一个流程一个标准入口
- 新增脚本前检查 `scripts/` 是否已有同功能; 一次性探测脚本任务完成后删除
- runs/ 中的最小 fixture 移入 `backend/tests/fixtures/`
- 不提交: 模型权重/虚拟环境/第三方源码全集/大数据集/过程产物

### 研发效率
- 三振熔断严格执行: 断言失败先读完整源码与原始错误, 再改测试代码
- 禁止无新证据重复提交同类集群作业; 优先本地单元测试抓控制流错误
- 每阶段结束跑一次 cleanup + 归并, 不等用户提醒
