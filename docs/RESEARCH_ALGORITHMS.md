# ViolinSense AI Studio — Original Research Algorithms (V0.4)

All core research engines are implemented as deterministic, pure-Python stdlib modules under `/engines/` with 1:1 TypeScript mirrors under `/web/src/lib/` for zero-latency Browser Local Mode.

---

## 1. Expressive Violin Pitch, Vibrato & Glissando Separation (`engines/violin/expressive_pitch.py`)

- **Problem**: Classical pitch-error metrics misclassify intentional violin vibrato (±15–45 cents at 4.5–7.5 Hz) as poor intonation or glissandi.
- **Method**:
  1. Computes robust median pitch center per sustained note.
  2. Detrends the cents contour and measures peak-to-peak extent (5th–95th percentile) and zero-crossing modulation rate.
  3. Distinguishes **periodic vibrato** from **monotonic glissando** by requiring a consistent monotonic slope across a 5-frame window and prioritizing confirmed periodic modulation.

---

## 2. Guitar Viterbi DP Fingering Optimizer (`engines/guitar/fingering.py`)

- **Problem**: Greedy lowest-fret assignment causes excessive longitudinal hand shifts and unplayable stretches.
- **Method**:
  - Formulates single-line fingering across `S = 6` strings and frets `0..max_fret` under configurable **Alternate Tunings** (`Standard`, `Drop D`, `DADGAD`, `Open G`) and **Capo (`0..12`)**.
  - Minimizes global unary (fret height / high-register penalty) + pairwise transition cost (fret distance, string crossing, stretch > 4 frets) via exact Viterbi Dynamic Programming.
  - Explicitly flags unreachable notes (`infeasible_indices`, `playable=False`) and outputs a `0..100` `playability_score`.

---

## 3. Causal Online Score Follower (`engines/score_following/online_align.py`)

- **Problem**: Live accompaniment must operate strictly causally (zero future lookahead) while tolerating human rubato, skips, wrong notes, and sudden pauses.
- **Method**:
  - Bounded local forward search (`cursor..cursor+5`) with octave-error tolerance and single-step backward recovery after wrong notes.
  - Exponentially smoothed tempo adaptation (`tempo_ratio` clamped to `[0.5, 1.8]`), live `beat_phase` `[0, 1]`, and alignment `uncertainty` `[0, 1]`.
  - **Safety Pause (`safety_pause`)**: Automatically silences accompaniment when `consecutive_wrong >= safety_pause_wrong_limit` until the player plays a valid re-lock pitch.

---

## 4. Exact ABRSM 150-Point Rubric Engine (`engines/accompaniment/exam_scoring.py`)

- Enforces strict bounds and exact integer addition:
  $$\text{Total} = \text{Piece A}_{[0,30]} + \text{Piece B}_{[0,30]} + \text{Piece C}_{[0,30]} + \text{Scales}_{[0,21]} + \text{SightReading}_{[0,21]} + \text{Aural}_{[0,18]} \in [0, 150]$$
- Returns `band = "incomplete"` whenever any component is `None`.

---

## 5. Undoable OMR Score Restoration Auditor (`musicir/restoration.py`)

- Audits MusicIR measures for beat underflow and physical instrument compass octave errors, emitting structured, reversible `RepairCandidate` patches with full Undo/Redo history.

---

## 6. 科研线四算法: 简述与复现入口 / Four research-line algorithms & reproduction entry points (R7.0)

协议纪律: DEV 冻结 → TEST 单次; **正负结果同等入档**(负结果不回滚、不重跑
到好看为止); 原始报告与冻结协议归档 `benchmarks/results/<算法>/`。
以下复现入口均为 sbatch 形态(研发集群纪律), benchmark 脚本本身可脱离集群
以 `PYTHONPATH=. python benchmarks/xxx.py` 复跑(数据 layout 见脚本头部)。

### 6.1 VS-Align V3 — 结构先验 + 自适应重定位 + 校准置信(对齐线)

- **简述**: 因果在线乐谱跟随的第三代(§3 引擎为共同内核)。真实 Matchmaker
  数据 BWV862: committed MAE **0.305 beats**(acc@0.5 0.858) vs V2.2 beam
  20.093。**负结果保留**: batik Mozart 两乐章 V3 0.88–1.30 显著差于 V2.2
  0.13–0.18(结构先验在重复音型段落"重访旧地" + HOLD 保守性, 消融在案)。
- **复现入口**:
  - 合成: `benchmarks/align_benchmark_v3.py` + `scripts/vs_align/bench_v3.sbatch`
  - 真实数据: `benchmarks/align_benchmark_v3_real.py` + `scripts/vs_align/bench_v3_real.sbatch`
  - 冒烟/全量回归: `scripts/vs_align/smoke.sbatch` / `scripts/align_regression.sbatch`
  - 证据: `benchmarks/results/vs_align/`; jobs 51477177(合成)/ 51477256(真实)

### 6.2 VAGI — 谐波竞争下的结构化音符联合推断(转录线)

- **简述**: 谐波图 + NNLS 模板拟合的多音音符推断(§4 协议)。两阶段协议下
  **TEST 为负结果(如实保留)**: onset F1 vagi_full 0.707 < bp_tuned 0.864,
  DEV 优势未迁移。当前定位 = 逐候选解释性与不确定性层, 不以精度为卖点;
  数据层为 FluidSynth 真实 SF2 渲染(合成音频, 如实标注), MAESTRO 真实层
  出口 BLOCKED(集群无外网)。
- **复现入口**:
  - 协议: `benchmarks/vagi_benchmark.py`(DEV 网格冻结 → TEST 单次)
  - sbatch: `scripts/vagi_preflight.sbatch` / `vagi_smoke.sbatch` /
    `vagi_bench_dev.sbatch` / `vagi_bench_test.sbatch`
  - 证据: `benchmarks/results/vagi/`; jobs 51476702(DEV)/ 51477025(TEST)

### 6.3 VS-Expression — 表现力分析: 揉弦/滑音分离(表现力线)

- **简述**: §1 引擎的基准线。7 处引擎根因修复(坐标系/SNR 地板/滑音窗/
  斜率符号/FFT 消偏/帧重叠方差/tracker 时间轴)后 35 项严格测试全绿;
  真实 MTG-Vibrato 层(AGPL, 外部数据不进 Git)DEV 揉弦 F1 0.80 →
  **TEST F1 0.909(P=1.0)**; 乐谱条件修正消除真实录音整八度陷阱
  (5.58 vs 1195.8 音分, 该陷阱历史如实留档)。
- **复现入口**:
  - 基准: `benchmarks/vs_expression_benchmark.py` + `scripts/vs_expression.sbatch`
  - 证据: `benchmarks/results/vs_expression/`; jobs 51480112(DEV)/ 51480181(TEST)

### 6.4 VS-Arrange — 多目标可演奏性编配(编配线)

- **简述**: 显式加权目标函数 + 组态求解器 + Pareto 输出 + 三格式导出
  (34 项严格测试)。429-run 基准 vs dp 基线: 可演奏性代价 **20.7 vs 41.1**、
  交错 0.128 vs 0.231、违规率 0.462 vs 0.513(违规全部来自构造性不可满足
  输入, 如实); 难度分 = heuristic 标签(非测量值, 如实标注)。
- **复现入口**:
  - 基准: `benchmarks/vs_arrange_benchmark.py` / `benchmarks/arrange_baselines.py`
  - sbatch: `scripts/vs_arrange.sbatch` / `scripts/arrange_h.sbatch`
  - 证据: `benchmarks/results/vs_arrange/`; job 51477287

