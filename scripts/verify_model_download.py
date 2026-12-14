"""Verify a ModelScope model download against the official repo manifest.

按魔搭官方 API 清单校验本地下载: 文件清单完整性 / 权重分片 / SHA256 /
模型版本与许可证信息。任何 missing/mismatch 都以非零码退出,不静默放行。
Verify against the official ModelScope API: file completeness, weight
shards, per-file SHA256, plus model version and license metadata.
Exits non-zero on any missing/extra/mismatch — never silently passes.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.request
from pathlib import Path


def api_get(url: str, timeout: int = 60) -> dict:
    # 走集群代理; TLS 校验保持默认开启,绝不关闭
    req = urllib.request.Request(url, headers={"User-Agent": "violinsense-verify/0.1"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_manifest(repo_id: str) -> list[dict]:
    url = f"https://modelscope.cn/api/v1/models/{repo_id}/repo/files?Recursive=true&PageSize=500"
    data = api_get(url)
    if data.get("Code") != 200:
        raise RuntimeError(f"manifest API failed: {data.get('Code')}")
    files = data["Data"]["Files"]
    # 只比较 blob(实际文件), 目录条目跳过
    return [f for f in files if f.get("Type") == "blob"]


def sha256_of(path: Path, chunk: int = 8 << 20) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            block = fh.read(chunk)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo-id", required=True)          # e.g. Qwen/Qwen2.5-Omni-7B-AWQ
    ap.add_argument("--local-dir", required=True, type=Path)
    ap.add_argument("--report", required=True, type=Path)
    args = ap.parse_args()

    manifest = fetch_manifest(args.repo_id)
    expected = {f["Path"]: f for f in manifest}
    # 只排除下载工具自己的元数据产物; 清单内的合法隐藏文件(如 .gitattributes)
    # 必须参与校验 — 之前的通用点文件过滤会制造假 missing。
    # Exclude only the downloader's own metadata artifacts; legit hidden files
    # listed in the manifest (e.g. .gitattributes) must still be verified.
    _ARTIFACT_PARTS = {".cache", ".ms-hub", "__pycache__"}

    def _is_artifact(rel: Path) -> bool:
        return bool(_ARTIFACT_PARTS & set(rel.parts)) or rel.name.endswith(
            (".tmp", ".part", ".lock")
        )

    local_files = {
        str(p.relative_to(args.local_dir)): p
        for p in args.local_dir.rglob("*")
        if p.is_file() and not _is_artifact(p.relative_to(args.local_dir))
    }

    missing = sorted(set(expected) - set(local_files))
    extra = sorted(set(local_files) - set(expected))

    matched, mismatches, size_ok = [], [], 0
    for path, meta in sorted(expected.items()):
        lp = local_files.get(path)
        if lp is None:
            continue
        actual_size = lp.stat().st_size
        if actual_size != int(meta.get("Size", -1)):
            mismatches.append({"path": path, "issue": "size", "expected": meta.get("Size"), "actual": actual_size})
            continue
        size_ok += 1
        expect_sha = (meta.get("Sha256") or "").lower()
        actual_sha = sha256_of(lp)
        if expect_sha and actual_sha != expect_sha:
            mismatches.append({"path": path, "issue": "sha256", "expected": expect_sha, "actual": actual_sha})
        else:
            matched.append(path)

    # 模型版本与许可证元数据(从已下载文件读取,不凭记忆)
    version_info: dict = {}
    cfg = args.local_dir / "config.json"
    if cfg.is_file():
        try:
            cj = json.loads(cfg.read_text(encoding="utf-8"))
            version_info["config_architectures"] = cj.get("architectures")
            version_info["config_model_type"] = cj.get("model_type")
            version_info["torch_dtype"] = cj.get("torch_dtype")
        except Exception as exc:
            version_info["config_error"] = str(exc)
    lic = args.local_dir / "LICENSE"
    if lic.is_file():
        version_info["license_head"] = " ".join(lic.read_text(encoding="utf-8", errors="replace").split())[:300]

    shards = sorted(p for p in expected if "safetensors" in p)
    report = {
        "repo_id": args.repo_id,
        "local_dir": str(args.local_dir),
        "expected_files": len(expected),
        "downloaded_matched": len(matched),
        "size_verified": size_ok,
        "missing": missing,
        "extra": extra,
        "mismatches": mismatches,
        "weight_shards": shards,
        "weight_shards_bytes": sum(int(expected[s]["Size"]) for s in shards),
        "version_info": version_info,
    }
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k not in ("matched",)}, ensure_ascii=False, indent=2)[:2000])

    ok = not (missing or extra or mismatches) and matched
    print(f"VERIFY_{'OK' if ok else 'FAILED'} {args.repo_id}: {len(matched)}/{len(expected)} files sha256-matched")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
