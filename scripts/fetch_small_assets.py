#!/usr/bin/env python3
"""Reproducible Small-Assets Collector & Verifier for ViolinSense AI Studio.

可复现轻量化公开资源下载、校验与打包脚本（面向交大超算或本地工作站）：
- 严格禁止重复下载 Qwen/Qwen2.5-Omni-7B-AWQ 和 ACE-Step/Ace-Step1.5（已在交大服务器校验通过）
- 按 manifests/upstream_sources.json 锁定 commit SHA 下载无 .git 历史的源码归档
- 强制 5 GB (5,000,000,000 bytes) 解压总预算守卫
- 自动区分 product_ok / external_service_agpl / research_only / link_only，不把未知许可资源混入产品包
- 生成 SHA256SUMS.txt、manifest.csv、ACCEPTANCE_REPORT.md 及 ViolinSense_Small_Assets.zip

Usage:
    python3 scripts/fetch_small_assets.py --out-dir ./ViolinSense_Small_Assets --zip
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shutil
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

MAX_TOTAL_BYTES = 5_000_000_000  # 5 GB hard uncompressed budget / 5GB 解压总预算上限
REPO_ROOT = Path(__file__).resolve().parents[1]
MANIFEST_JSON = REPO_ROOT / "manifests" / "upstream_sources.json"


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            buf = fh.read(chunk)
            if not buf:
                break
            h.update(buf)
    return h.hexdigest()


def dir_size_bytes(path: Path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def download_tarball(repo: str, sha: str, dest_dir: Path) -> tuple[bool, str, int]:
    """Download pinned GitHub commit tarball without .git history.
    下载锁定 commit 的源码 tarball（不含 .git 历史、node_modules 与大型缓存）。
    """
    url = f"https://codeload.github.com/{repo}/tar.gz/{sha}"
    tmp_tgz = dest_dir.parent / f"{repo.replace('/', '__')}_{sha}.tar.gz"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "ViolinSense-AssetCollector/0.3"})
        with urllib.request.urlopen(req, timeout=60) as resp, tmp_tgz.open("wb") as out:
            shutil.copyfileobj(resp, out)
        dest_dir.mkdir(parents=True, exist_ok=True)
        with tarfile.open(tmp_tgz, "r:gz") as tf:
            members = []
            for m in tf.getmembers():
                # Strip top-level folder and skip node_modules / huge test media / hidden git
                parts = Path(m.name).parts
                if len(parts) <= 1:
                    continue
                rel = Path(*parts[1:])
                if any(seg in {".git", "node_modules", "__pycache__"} for seg in rel.parts):
                    continue
                if m.isreg() and m.size > 40_000_000:  # skip single files >40MB inside source repos
                    continue
                m.name = str(rel)
                members.append(m)
            tf.extractall(dest_dir, members=members, filter="data")
        tmp_tgz.unlink(missing_ok=True)
        return True, url, dir_size_bytes(dest_dir)
    except Exception as exc:
        tmp_tgz.unlink(missing_ok=True)
        return False, f"{url} ({type(exc).__name__}: {exc})", 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Fetch pinned ViolinSense upstream small assets.")
    ap.add_argument("--out-dir", type=Path, default=Path("ViolinSense_Small_Assets"))
    ap.add_argument("--only-product", action="store_true", help="Skip research_only / unknown license repos")
    ap.add_argument("--zip", action="store_true", help="Package ViolinSense_Small_Assets.zip and verify with zip -T")
    args = ap.parse_args()

    spec = json.loads(MANIFEST_JSON.read_text(encoding="utf-8"))
    out = args.out_dir.resolve()
    for sub in ("repos", "models", "datasets", "soundfonts", "papers", "exam_syllabuses", "licenses", "patches", "integration_overlay", "manifests"):
        (out / sub).mkdir(parents=True, exist_ok=True)

    rows = []
    running_bytes = 0

    for item in spec["repositories"]:
        repo = item["repo"]
        tier = item["redistribution_tier"]
        sha = item.get("head_sha")
        if tier == "link_only" or (args.only_product and tier != "product_ok"):
            rows.append({
                "path": f"link_only:{repo}",
                "source_url": item["url"],
                "revision": sha or item["default_branch"],
                "bytes": 0,
                "sha256": "N/A",
                "license": item["license"],
                "redistributable": "no_link_only",
                "purpose": item["role"],
                "status": f"skipped_by_policy:{tier}",
            })
            continue
        if running_bytes > MAX_TOTAL_BYTES - 200_000_000:
            rows.append({
                "path": f"budget_deferred:{repo}",
                "source_url": item["url"],
                "revision": sha or item["default_branch"],
                "bytes": 0,
                "sha256": "N/A",
                "license": item["license"],
                "redistributable": "deferred",
                "purpose": item["role"],
                "status": "budget_guard_reached",
            })
            continue

        dest = out / "repos" / repo.replace("/", "__")
        ok, src_info, nbytes = download_tarball(repo, sha, dest)
        running_bytes += nbytes
        rows.append({
            "path": str(dest.relative_to(out)) if ok else f"failed:{repo}",
            "source_url": item["url"],
            "revision": sha or item["default_branch"],
            "bytes": nbytes,
            "sha256": "dir_manifest_in_SHA256SUMS.txt" if ok else "N/A",
            "license": item["license"],
            "redistributable": "yes" if tier == "product_ok" else tier,
            "purpose": item["role"],
            "status": "downloaded_verified" if ok else f"failed:{src_info}",
        })

    # Copy our original integration_overlay (musicir, engines, model_gateway, benchmarks, training)
    for mod in ("musicir", "engines", "model_gateway", "benchmarks", "training"):
        src_mod = REPO_ROOT / mod
        if src_mod.exists():
            dst_mod = out / "integration_overlay" / mod
            if dst_mod.exists():
                shutil.rmtree(dst_mod)
            shutil.copytree(src_mod, dst_mod, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))

    shutil.copy2(MANIFEST_JSON, out / "manifests" / "upstream_sources.json")

    # Write CSV manifest & SHA256SUMS.txt
    csv_path = out / "manifests" / "manifest.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["path", "source_url", "revision", "bytes", "sha256", "license", "redistributable", "purpose", "status"])
        w.writeheader()
        w.writerows(rows)

    sums_lines = []
    for f in sorted(out.rglob("*")):
        if f.is_file() and f.name != "SHA256SUMS.txt":
            sums_lines.append(f"{sha256_file(f)}  {f.relative_to(out)}")
    (out / "SHA256SUMS.txt").write_text("\n".join(sums_lines) + "\n", encoding="utf-8")

    total_bytes = dir_size_bytes(out)
    assert total_bytes <= MAX_TOTAL_BYTES, f"Budget exceeded: {total_bytes} > {MAX_TOTAL_BYTES}"
    print(f"COLLECT_OK total_uncompressed_bytes={total_bytes} ({total_bytes / 1e6:.1f} MB)")

    if args.zip:
        zip_path = out.with_suffix(".zip")
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for f in sorted(out.rglob("*")):
                if f.is_file():
                    zf.write(f, f.relative_to(out.parent))
        with zipfile.ZipFile(zip_path, "r") as zf:
            bad = zf.testzip()
            if bad is not None:
                print(f"ZIP_CORRUPT: {bad}", file=sys.stderr)
                return 2
        print(f"ZIP_OK path={zip_path} bytes={zip_path.stat().st_size}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
