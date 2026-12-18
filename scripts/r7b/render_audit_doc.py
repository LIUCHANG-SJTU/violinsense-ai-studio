#!/usr/bin/env python
"""R7.0 B 线: 由审计 JSON 汇总生成 docs/r7b_page_audit.md(矩阵文档)。

输入: AUDIT_OUT/r7b_page_audit.json + mode_connected.json + mode_local.json
输出: docs/r7b_page_audit.md — 每页 × 每检查项 × PASS/FAIL + 模式区分结论。

EN: Render the 12-page audit matrix document from the audit JSON artifacts.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

out_dir = Path(sys.argv[1])
doc_path = Path(sys.argv[2])
job_id = sys.argv[3] if len(sys.argv) > 3 else "n/a"

data = json.loads((out_dir / "r7b_page_audit.json").read_text())
mode_conn = json.loads((out_dir / "mode_connected.json").read_text())
mode_local = json.loads((out_dir / "mode_local.json").read_text())

checks = data["checks"]
pages = data["pages"]

lines: list[str] = []
lines.append("# R7.0 B 线 — 12 页面交互审计矩阵(r7b-experience)")
lines.append("")
lines.append(f"- 执行: Slurm job `{job_id}`(64c512g 分区, 作业私有 PG + loopback uvicorn + 真实 dist 构建)")
lines.append(f"- 审计脚本: `web/tests/e2e/r7b-page-audit.mjs`(playwright chromium, 全部真实后端)")
lines.append(f"- 汇总: **{sum(1 for p in pages.values() for c in checks if p['checks'][c]['pass'])}/"
             f"{len(pages) * len(checks)} 项 PASS**")
lines.append("")
lines.append("## 检查项定义")
lines.append("")
lines.append("| 检查项 | 判据 |")
lines.append("|---|---|")
lines.append("| load_no_pageerror | 页面加载 + 1.5s 静置零 pageerror |")
lines.append("| nav_reachable | 顶部主导航渲染, 且路由可由侧栏/首页链接到达 |")
lines.append("| theme_toggle_no_crash | 主题循环切换 2 次, html 根类切换生效, 零 pageerror |")
lines.append("| mobile_390_no_crash | 390x844 视口加载, 零 pageerror, 横向溢出 ≤ 12px |")
lines.append("| interactive_elements | 启用态可交互控件(button/input/textarea/select)≥ 2 |")
lines.append("")
lines.append("## 审计矩阵(12 页 × 5 项)")
lines.append("")
header = "| 页面 | 路由 | " + " | ".join(checks) + " |"
lines.append(header)
lines.append("|" + "---|" * (2 + len(checks)))
for key, row in pages.items():
    cells = ["PASS" if row["checks"][c]["pass"] else "FAIL" for c in checks]
    lines.append(f"| {row['name']} | `{row['route']}` | " + " | ".join(cells) + " |")
lines.append("")
lines.append("### 逐项细节")
lines.append("")
for key, row in pages.items():
    lines.append(f"**{row['name']}** (`{row['route']}`)")
    for c in checks:
        chk = row["checks"][c]
        lines.append(f"- {c}: {'PASS' if chk['pass'] else 'FAIL'} — {chk['detail']}")
    lines.append("")
lines.append("## 模式区分检查(任务 4: 无后端不虚报能力)")
lines.append("")
conn = (mode_conn.get("self_hosted_label"), mode_conn.get("local_banner_shown"))
lines.append(f"- 连接态(localStorage 注入后端地址): 布局显示 Self-Hosted 标签 = "
             f"`{mode_conn.get('self_hosted_label')}`; /studio-music 误显示本地横幅 = "
             f"`{mode_conn.get('local_banner_shown')}`")
sm = mode_local.get("studio_music", {})
lines.append(f"- 本地态(VITE_API_BASE_URL='' 且 localStorage 清空): /studio-music "
             f"`ms-banner-local` 显示 = `{sm.get('ms_banner_local')}`, 提交按钮禁用 = "
             f"`{sm.get('submit_disabled')}`")
bad = [k for k, v in mode_local.get("per_page", {}).items()
       if v.get("false_capability_claims") or not v.get("browser_local_label")]
lines.append(f"- 本地态虚假能力声明页: {bad if bad else '无 — 全部 12 页在无后端时均如实进入 Browser Local Mode'}")
lines.append("")

doc_path.parent.mkdir(parents=True, exist_ok=True)
doc_path.write_text("\n".join(lines), encoding="utf-8")
print(f"DOC_WRITTEN {doc_path} pages={len(pages)} checks_per_page={len(checks)}")
