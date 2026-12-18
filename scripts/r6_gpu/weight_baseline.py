"""R6.2 P1.1 权重完整性基线(计算节点执行, 不加载 tensor, 不重下载):
  - 逐文件 SHA256 → 本地基线 manifest(诚实标注: 本地基线非上游哈希对账;
    ModelScope 清单哈希未持久化, 若上游可得再对账)
  - Safetensors 头/tensor metadata 解析(不读 tensor 数据体)
EN: content-level SHA256 baseline for both model weight dirs + safetensors
header metadata inspection (headers only — tensors never loaded to memory).
Output: weight_baseline_<model>.json (atomic).
"""
import hashlib
import json
import os
import sys
from pathlib import Path

INCOMING = Path.home() / "violinsense/incoming"
OUT_DIR = Path(os.environ.get("WEIGHT_BASELINE_OUT", "/tmp/weight_baseline"))
OUT_DIR.mkdir(parents=True, exist_ok=True)


def sha256_of(path: Path, chunk: int = 8 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def safetensors_header(path: Path) -> dict:
    """只读 8 字节长度 + 头部 JSON — tensor 数据体不进内存。"""
    import struct
    with open(path, "rb") as f:
        n = struct.unpack("<Q", f.read(8))[0]
        if n > 50 << 20:
            raise ValueError(f"header too large: {n}")
        hdr = json.loads(f.read(n))
    meta = hdr.pop("__metadata__", {})
    dtypes = {}
    for name, spec in hdr.items():
        dtypes[spec.get("dtype")] = dtypes.get(spec.get("dtype"), 0) + 1
    return {"tensors": len(hdr), "dtype_counts": dtypes, "metadata_keys": list(meta.keys())[:5]}


def baseline(model_dir: Path, out_name: str) -> dict:
    files = sorted(p for p in model_dir.rglob("*") if p.is_file() and p.stat().st_size > 0)
    entries = []
    for p in files:
        rel = str(p.relative_to(model_dir))
        e = {"file": rel, "bytes": p.stat().st_size}
        if p.suffix == ".safetensors" and p.name != "model.safetensors.index.json":
            try:
                e["safetensors_header"] = safetensors_header(p)
            except Exception as exc:  # noqa: BLE001 — 头解析失败如实记录
                e["safetensors_header_error"] = str(exc)[:120]
        e["sha256"] = sha256_of(p)
        entries.append(e)
    doc = {"model_dir": str(model_dir), "baseline_type": "local_sha256_baseline",
           "note": "本地内容基线 — 非上游哈希对账(ModelScope 清单哈希未持久化)",
           "n_files": len(entries), "files": entries}
    out = OUT_DIR / out_name
    tmp = str(out) + ".tmp"
    with open(tmp, "w") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, str(out))
    total = sum(e["bytes"] for e in entries)
    print(f"[OK] {model_dir.name}: {len(entries)} files, {total/1e9:.2f}GB → {out}", flush=True)
    return doc


def main():
    ok = True
    for d, name in ((INCOMING / "Qwen2.5-Omni-7B-AWQ", "weight_baseline_qwen_omni.json"),
                    (INCOMING / "Ace-Step1.5", "weight_baseline_ace_step.json")):
        try:
            baseline(d, name)
        except Exception as exc:  # noqa: BLE001
            print(f"[FAIL] {d.name}: {type(exc).__name__}: {exc}", flush=True)
            ok = False
    print("WEIGHT_BASELINE_VERDICT:", "PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
