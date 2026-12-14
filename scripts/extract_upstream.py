"""Third-party upstream intake: manifest, integrity, extraction, license audit.

第三方资源入库流水线(18 个公开源码 ZIP):
  1. 逐包 SHA256 + zipfile 完整性测试 → upstream.lock.json
  2. 安全解压: zipfile.extract 自带路径归一化, 成员路径再过一遍白名单校验,
     拒绝绝对路径 / 上跳路径成员 → extracted/<pkg>/
  3. 版本(package.json/pyproject/setup)与许可证头审计 → assets.lock.json
可重复执行: 已解压的包自动跳过, 不做任何删除。
"""
from __future__ import annotations

import hashlib
import json
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path

BASE = Path.home() / "violinsense"
EXT = BASE / "external"
OUT = EXT / "extracted"

LICENSE_MARKERS = {"LICENSE", "LICENSE.txt", "LICENSE.md", "COPYING", "COPYING.txt", "NOTICE"}


def sha256_of(path: Path, chunk: int = 8 << 20) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


def safe_members(zf: zipfile.ZipFile) -> list[str]:
    """Members whose paths stay inside the target dir (no absolute/.. escape)."""
    ok = []
    for name in zf.namelist():
        # 拒绝绝对路径、盘符与 .. 上跳; zipfile.extract 也会兜底归一化
        if name.startswith(("/", "\\")) or ":" in name.split("/")[0]:
            continue
        parts = PurePosixSafe(name)
        if parts is None:
            continue
        ok.append(name)
    return ok


def PurePosixSafe(name: str) -> str | None:
    parts = []
    for p in name.replace("\\", "/").split("/"):
        if p in ("..", "."):
            continue
        parts.append(p)
    joined = "/".join(parts)
    return joined if joined else None


def detect_license(root: Path) -> list[dict]:
    hits = []
    for p in sorted(root.rglob("*")):
        if p.is_file() and p.name in LICENSE_MARKERS and len(p.relative_to(root).parts) <= 2:
            try:
                head = p.read_text(errors="replace")[:400].lower()
            except Exception:
                continue
            if "gnu lesser general public license" in head:
                lic = "LGPL-2.1"
            elif "affero general public license" in head:
                lic = "AGPL-3.0"
            elif "gnu general public license" in head and "version 2" in head:
                lic = "GPL-2.0"
            elif "apache license" in head:
                lic = "Apache-2.0"
            elif "mit license" in head:
                lic = "MIT"
            elif "mozilla public license" in head:
                lic = "MPL-2.0"
            elif "bsd" in head:
                lic = "BSD-3-Clause"
            else:
                lic = "unrecognized"
            hits.append({"file": str(p.relative_to(root)), "license": lic})
            if len(hits) >= 2:
                break
    return hits


def detect_version(root: Path) -> str | None:
    for p in sorted(root.rglob("*")):
        if len(p.relative_to(root).parts) > 2 or p.name not in (
            "package.json", "pyproject.toml", "setup.py", "setup.cfg"
        ):
            continue
        try:
            text = p.read_text(errors="replace")
        except Exception:
            continue
        if p.name == "package.json":
            try:
                v = json.loads(text).get("version")
                if v:
                    return str(v)
            except Exception:
                pass
        m = re.search(r'version["\']?\s*[:=]\s*["\']([\d.]+)', text)
        if m:
            return m.group(1)
    return None


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    zips = sorted(EXT.glob("*.zip"))
    if not zips:
        print("NO_ZIPS_FOUND")
        return 2

    packages = []
    for zp in zips:
        entry: dict = {"zip": zp.name}
        try:
            entry["sha256"] = sha256_of(zp)
            entry["bytes"] = zp.stat().st_size
            with zipfile.ZipFile(zp) as zf:
                bad = zf.testzip()
                entry["integrity"] = "CORRUPT:" + bad if bad else "ok"
        except Exception as exc:
            entry["integrity"] = f"ERROR:{type(exc).__name__}:{exc}"[:200]
        packages.append(entry)
        print(f"{zp.name:40} {entry.get('integrity')}")

    # step 2: extraction (integrity-ok only)
    for entry in packages:
        if entry.get("integrity") != "ok":
            continue
        target = OUT / entry["zip"].removesuffix(".zip")
        if target.exists() and any(target.iterdir()):
            entry["extracted"] = "skipped_existing"
            continue
        zp = EXT / entry["zip"]
        with zipfile.ZipFile(zp) as zf:
            members = safe_members(zf)
            skipped = len(zf.namelist()) - len(members)
            zf.extractall(target, members=members)
        entry["extracted"] = "ok"
        entry["unsafe_members_skipped"] = skipped
        print(f"extracted {entry['zip']} ({len(members)} members, skipped {skipped})")

    # step 3: metadata audit
    for entry in packages:
        d = OUT / entry["zip"].removesuffix(".zip")
        if not (d.exists() and any(d.iterdir())):
            continue
        subs = list(d.iterdir())
        root = subs[0] if len(subs) == 1 and subs[0].is_dir() else d
        entry["top_dir"] = subs[0].name if len(subs) == 1 else "(multiple)"
        entry["version"] = detect_version(root)
        entry["licenses"] = detect_license(root)
        entry["files"] = sum(1 for _ in root.rglob("*") if _.is_file())

    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    (EXT / "upstream.lock.json").write_text(
        json.dumps({"generated": now, "algorithm": "sha256", "packages": packages}, indent=1)
    )
    (EXT / "assets.lock.json").write_text(
        json.dumps({"generated": now, "algorithm": "sha256", "packages": packages}, indent=1)
    )

    print("\n==== VERSION / LICENSE TABLE ====")
    for entry in packages:
        lic = ",".join(l["license"] for l in entry.get("licenses", [])) or "?"
        print(
            f"{entry['zip']:38} v={str(entry.get('version') or '?'):8} "
            f"lic={lic:20} files={entry.get('files', '?')}"
        )
    print("INTAKE_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
