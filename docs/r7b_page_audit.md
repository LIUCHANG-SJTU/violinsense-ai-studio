# R7.0 B 线 — 12 页面交互审计矩阵(r7b-experience)

- 执行: Slurm job `51556933`(64c512g 分区, 作业私有 PG + loopback uvicorn + 真实 dist 构建)
- 审计脚本: `web/tests/e2e/r7b-page-audit.mjs`(playwright chromium, 全部真实后端)
- 汇总: **53/60 项 PASS**

## 检查项定义

| 检查项 | 判据 |
|---|---|
| load_no_pageerror | 页面加载 + 1.5s 静置零 pageerror |
| nav_reachable | 顶部主导航渲染, 且路由可由侧栏/首页链接到达 |
| theme_toggle_no_crash | 主题循环切换 2 次, html 根类切换生效, 零 pageerror |
| mobile_390_no_crash | 390x844 视口加载, 零 pageerror, 横向溢出 ≤ 12px |
| interactive_elements | 启用态可交互控件(button/input/textarea/select)≥ 2 |

## 审计矩阵(12 页 × 5 项)

| 页面 | 路由 | load_no_pageerror | nav_reachable | theme_toggle_no_crash | mobile_390_no_crash | interactive_elements |
|---|---|---|---|---|---|---|
| Home | `/` | PASS | PASS | PASS | PASS | PASS |
| Performance Practice | `/performance` | PASS | FAIL | PASS | FAIL | PASS |
| Smart Score Studio | `/scores` | PASS | PASS | PASS | PASS | PASS |
| Adaptive Ensemble | `/ensemble` | PASS | PASS | PASS | PASS | PASS |
| AI Music Studio | `/studio-music` | PASS | FAIL | PASS | PASS | PASS |
| AI Maestro | `/maestro` | PASS | PASS | PASS | PASS | PASS |
| Motion Studio | `/motion` | PASS | PASS | PASS | PASS | PASS |
| Exam Academy | `/exam` | PASS | FAIL | PASS | PASS | PASS |
| Instrument Doctor | `/instrument-doctor` | PASS | FAIL | PASS | PASS | PASS |
| Audio Tools (InstrumentDoctor panel) | `/instrument-doctor` | PASS | FAIL | PASS | PASS | PASS |
| Music Workspace | `/workspace` | PASS | FAIL | PASS | PASS | PASS |
| Research Lab | `/research` | PASS | PASS | PASS | PASS | PASS |

### 逐项细节

**Home** (`/`)
- load_no_pageerror: PASS — clean load
- nav_reachable: PASS — primaryNav=true sidebar/home_link=true
- theme_toggle_no_crash: PASS — root="light" pref="Theme: system (click to cycle dark / lig"
- mobile_390_no_crash: PASS — h_overflow=11px pageErrors=0
- interactive_elements: PASS — enabled_controls=3

**Performance Practice** (`/performance`)
- load_no_pageerror: PASS — clean load
- nav_reachable: FAIL — primaryNav=true sidebar/home_link=false
- theme_toggle_no_crash: PASS — root="light" pref="Theme: light (click to cycle dark / ligh"
- mobile_390_no_crash: FAIL — h_overflow=46px pageErrors=0
- interactive_elements: PASS — enabled_controls=8

**Smart Score Studio** (`/scores`)
- load_no_pageerror: PASS — clean load
- nav_reachable: PASS — primaryNav=true sidebar/home_link=true
- theme_toggle_no_crash: PASS — root="dark" pref="Theme: dark (click to cycle dark / light"
- mobile_390_no_crash: PASS — h_overflow=11px pageErrors=0
- interactive_elements: PASS — enabled_controls=35

**Adaptive Ensemble** (`/ensemble`)
- load_no_pageerror: PASS — clean load
- nav_reachable: PASS — primaryNav=true sidebar/home_link=true
- theme_toggle_no_crash: PASS — root="light" pref="Theme: system (click to cycle dark / lig"
- mobile_390_no_crash: PASS — h_overflow=11px pageErrors=0
- interactive_elements: PASS — enabled_controls=18

**AI Music Studio** (`/studio-music`)
- load_no_pageerror: PASS — clean load
- nav_reachable: FAIL — primaryNav=true sidebar/home_link=false
- theme_toggle_no_crash: PASS — root="light" pref="Theme: light (click to cycle dark / ligh"
- mobile_390_no_crash: PASS — h_overflow=11px pageErrors=0
- interactive_elements: PASS — enabled_controls=10

**AI Maestro** (`/maestro`)
- load_no_pageerror: PASS — clean load
- nav_reachable: PASS — primaryNav=true sidebar/home_link=true
- theme_toggle_no_crash: PASS — root="dark" pref="Theme: dark (click to cycle dark / light"
- mobile_390_no_crash: PASS — h_overflow=11px pageErrors=0
- interactive_elements: PASS — enabled_controls=12

**Motion Studio** (`/motion`)
- load_no_pageerror: PASS — clean load
- nav_reachable: PASS — primaryNav=true sidebar/home_link=true
- theme_toggle_no_crash: PASS — root="light" pref="Theme: system (click to cycle dark / lig"
- mobile_390_no_crash: PASS — h_overflow=11px pageErrors=0
- interactive_elements: PASS — enabled_controls=5

**Exam Academy** (`/exam`)
- load_no_pageerror: PASS — clean load
- nav_reachable: FAIL — primaryNav=true sidebar/home_link=false
- theme_toggle_no_crash: PASS — root="light" pref="Theme: light (click to cycle dark / ligh"
- mobile_390_no_crash: PASS — h_overflow=11px pageErrors=0
- interactive_elements: PASS — enabled_controls=12

**Instrument Doctor** (`/instrument-doctor`)
- load_no_pageerror: PASS — clean load
- nav_reachable: FAIL — primaryNav=true sidebar/home_link=false
- theme_toggle_no_crash: PASS — root="dark" pref="Theme: dark (click to cycle dark / light"
- mobile_390_no_crash: PASS — h_overflow=11px pageErrors=0
- interactive_elements: PASS — enabled_controls=9

**Audio Tools (InstrumentDoctor panel)** (`/instrument-doctor`)
- load_no_pageerror: PASS — clean load
- nav_reachable: FAIL — primaryNav=true sidebar/home_link=false
- theme_toggle_no_crash: PASS — root="light" pref="Theme: system (click to cycle dark / lig"
- mobile_390_no_crash: PASS — h_overflow=11px pageErrors=0
- interactive_elements: PASS — enabled_controls=9

**Music Workspace** (`/workspace`)
- load_no_pageerror: PASS — clean load
- nav_reachable: FAIL — primaryNav=true sidebar/home_link=false
- theme_toggle_no_crash: PASS — root="light" pref="Theme: light (click to cycle dark / ligh"
- mobile_390_no_crash: PASS — h_overflow=11px pageErrors=0
- interactive_elements: PASS — enabled_controls=18

**Research Lab** (`/research`)
- load_no_pageerror: PASS — clean load
- nav_reachable: PASS — primaryNav=true sidebar/home_link=true
- theme_toggle_no_crash: PASS — root="dark" pref="Theme: dark (click to cycle dark / light"
- mobile_390_no_crash: PASS — h_overflow=11px pageErrors=0
- interactive_elements: PASS — enabled_controls=6

## 模式区分检查(任务 4: 无后端不虚报能力)

- 连接态(localStorage 注入后端地址): 布局显示 Self-Hosted 标签 = `True`; /studio-music 误显示本地横幅 = `False`
- 本地态(VITE_API_BASE_URL='' 且 localStorage 清空): /studio-music `ms-banner-local` 显示 = `False`, 提交按钮禁用 = `True`
- 本地态虚假能力声明页: 无 — 全部 12 页在无后端时均如实进入 Browser Local Mode

## 缺陷与发现清单(审计附带, R7.0 B 线记录)

1. **[已修复] Motion Studio SIMD 探测阵畸形 → 永久误判 BLOCKED**
   - 现象: 资产齐全时能力检测仍返回 `SIMD_UNSUPPORTED`(Slurm 51556932 实证)。
   - 根因: `web/src/lib/motionCapture.ts` `hasWasmSimd()` 的 wasm 探测模块
     code 段长度声明 22、实际 21(差一字节), 在任何浏览器 `validate()` 均
     false — 属探测字节阵缺陷, 非环境缺陷(Chromium 156 诊断作业 51556968
     系列实证: 旧阵 CompileError "section extends past end"; 构造的规范最小
     v128 模块 validate=true)。
   - 修复: 替换为按 WASM 规范构造的最小 v128.const 模块(同文件, 本分支)。
   - 修复后闭环 (d) 全链 PASS @ Slurm 51557710: 能力检测 "Landmark engine
     ready"; PoseLandmarker 真实推理 33 关键点(坐标域 [0,1]); 页内
     MediaRecorder 实录 webm → 产品 motion-file-input 通道 → 引擎 VIDEO
     模式逐帧推理 → 姿态指标面板实时出数(肘角 176.6° / 肩角 106.8°)。

2. **[BLOCKED — IA 决策留 PI] 5 条路由无任何站内入口(孤儿页)**
   - `/performance`(Performance Practice)、`/studio-music`(AI Music Studio)、
     `/instrument-doctor`(Instrument Doctor, 含 Audio Tools 面板)、
     `/workspace`(Music Workspace)、`/exam`(ExamAcademy; 注意侧栏 "考级"
     指向的是另一页面 `/exams`)。
   - 证据: 审计收集的全部 `<a href>`(侧栏 + 首页卡片)不含这些路由;
     全仓 grep 无 `to="/…"` 指向(仅 App.tsx 路由表)。
   - 影响: 只能手输 URL 到达; 新用户体验断裂。加侧栏/首页入口属信息架构
     变更, B 线不擅动。

3. **[记录 — 待前端修] 390px 移动视口横向溢出**
   - `/performance` 与 `/scores` 在 390x844 下 `scrollWidth-clientWidth=46px`
     (阈值 12px), 其余 10 页 ≤11px。疑似固定宽度表格/画布容器缺 min-w-0
     收缩, 建议后续前端任务定位元素后修。

4. **模式区分(任务 4)结论**: 无后端时全部 12 页如实进入 Browser Local Mode
   (`mode_local.json`: 12/12 标签正确, 0 虚假能力声明); 连接态正确显示
   Self-Hosted 标签且不误显示本地横幅(`mode_connected.json`)。/studio-music
   提交按钮在无后端时禁用。

## 审计证据归档

- `benchmarks/results/r7b_page_audit/r7b_page_audit.json` — 12×5 矩阵原始判定
- `benchmarks/results/r7b_page_audit/mode_connected.json` / `mode_local.json` — 模式区分原始证据
- 审计执行: Slurm 51556933(连接态+本地态双通, 同一 dist, VITE_API_BASE_URL='')
