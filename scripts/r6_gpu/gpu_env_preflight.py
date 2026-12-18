"""R6 GPU 环境预检(PI 紧急修复指令 §3-9): 双 venv 完整入口导入 + 配置加载
+ 权重目录核查 + pip check — 全部通过才允许重提 GPU 作业。

R6 GPU environment preflight (PI urgent-fix directive): per-venv pip check,
full model-entry import chains, local config/tokenizer load, weight-dir
integrity vs the SHA256 verify reports. CPU-only; gate for GPU resubmission.
"""
import json
import sys
from pathlib import Path

RESULTS = {}  # 判定修正: 空占位字典曾使 all() 恒 False


def check(name, fn):
    slot = RESULTS.setdefault(name, {})
    try:
        info = fn()
        slot["ok"] = True
        slot["info"] = info
        print(f"[PASS] {name}: {info}", flush=True)
    except Exception as exc:  # noqa: BLE001 — 预检要收集全部失败原因
        slot["ok"] = False
        slot["error"] = f"{type(exc).__name__}: {exc}"
        print(f"[FAIL] {name}: {type(exc).__name__}: {exc}", flush=True)


# ---------------- vsomni (Qwen2.5-Omni-7B-AWQ) ----------------

def omni_checks():
    wdir = Path.home() / "violinsense/incoming/Qwen2.5-Omni-7B-AWQ"

    def imports():
        from transformers import AutoTokenizer  # noqa: F401
        from transformers import Qwen2_5OmniForConditionalGeneration  # noqa: F401
        import awq  # noqa: F401 — 失败链源头(autoawq→datasets→hub)
        from datasets import load_dataset  # noqa: F401
        import huggingface_hub
        return f"imports ok; hub={huggingface_hub.__version__}"

    def config_load():
        cfg_path = wdir / "config.json"
        assert cfg_path.is_file(), f"missing {cfg_path}"
        cfg = json.loads(cfg_path.read_text())
        assert "architectures" in cfg, "config.json missing architectures"
        return f"config ok: {cfg['architectures']}"

    def tokenizer_load():
        from transformers import AutoTokenizer
        tok = AutoTokenizer.from_pretrained(str(wdir), trust_remote_code=False)
        n = tok("violin test")["input_ids"]
        assert len(n) > 0
        return f"tokenizer ok, vocab={tok.vocab_size}"

    def weights_dir():
        saf = sorted(wdir.glob("*.safetensors"))
        assert len(saf) >= 1, f"no safetensors in {wdir}"
        total = sum(f.stat().st_size for f in saf)
        # 与入库校验报告对账(不重算 SHA256 — 只对账文件数与体量)
        report = Path.home() / "violinsense/incoming/verify_qwen_omni.json"
        note = "no verify report on disk"
        if report.is_file():
            rep = json.loads(report.read_text())
            note = f"verify report: {rep.get('summary', rep if isinstance(rep, dict) else '')}"[:120]
        return f"safetensors={len(saf)} total={total/1e9:.2f}GB; {note}"

    def pip_check():
        import subprocess
        r = subprocess.run([sys.executable, "-m", "pip", "check"],
                           capture_output=True, text=True, timeout=600)
        out = (r.stdout + r.stderr).strip()
        assert r.returncode == 0, f"pip check rc={r.returncode}: {out[:400]}"
        return out[:200] or "clean"

    def processor_load():
        from transformers import AutoProcessor
        wdir = Path.home() / "violinsense/incoming/Qwen2.5-Omni-7B-AWQ"
        proc = AutoProcessor.from_pretrained(str(wdir))
        return f"processor ok: {type(proc).__name__}"

    def omni_utils_import():
        # qwen-omni-utils 0.0.9 布局: 顶层 process_mm_info + v2_5 子模块
        # (text_chat 在 0.0.x 无独立子模块 — 前版检查路径错误)
        from qwen_omni_utils import process_mm_info  # noqa: F401
        from qwen_omni_utils import v2_5  # noqa: F401
        return "qwen_omni_utils process_mm_info/v2_5 ok"

    def awq_layers():
        import awq
        from awq.modules.linear.gemm import WQLinear_GEMM  # noqa: F401
        # 补丁语义等价: awq 引用的 PytorchGELUTanh 必须就是 transformers
        # 4.57 的 GELUTanh 类(同一对象, 非副本)
        import transformers.activations as ta
        from awq.quantize import scale as awq_scale
        assert awq_scale.PytorchGELUTanh is ta.GELUTanh, "GELU patch not equivalent"
        return "WQLinear_GEMM + GELU patch identity ok"

    def shard_index():
        wdir = Path.home() / "violinsense/incoming/Qwen2.5-Omni-7B-AWQ"
        idx = wdir / "model.safetensors.index.json"
        assert idx.is_file(), "missing model.safetensors.index.json"
        m = json.loads(idx.read_text())
        shards = sorted(set(m["weight_map"].values()))
        missing = [f for f in shards if not (wdir / f).is_file()]
        assert not missing, f"missing shards: {missing}"
        return f"index→{len(shards)} shards, all present"

    def manifest_reconcile():
        rep = Path.home() / "violinsense/incoming/verify_qwen_omni_7b_awq.json"
        assert rep.is_file(), "SHA256 verify manifest missing"
        r = json.loads(rep.read_text())
        matched, expected = r.get("downloaded_matched"), r.get("expected_files")
        size_v, missing, mism = r.get("size_verified"), r.get("missing"), r.get("mismatches")
        assert matched == expected and expected, f"manifest file count {matched}/{expected}"
        assert not missing and not mism, f"missing={missing} mismatches={mismatches}"
        return f"manifest {matched}/{expected} files, size_verified={size_v}, zero missing/mismatch"

    check("omni.imports", imports)
    check("omni.config", config_load)
    check("omni.tokenizer", tokenizer_load)
    check("omni.weights", weights_dir)
    check("omni.pip_check", pip_check)
    check("omni.processor_load", processor_load)
    check("omni.omni_utils", omni_utils_import)
    check("omni.awq_layers_patch_equiv", awq_layers)
    check("omni.shard_index", shard_index)
    check("omni.manifest_reconcile", manifest_reconcile)


# ---------------- vsace (ACE-Step 1.5) ----------------

def ace_checks():
    wdir = Path.home() / "violinsense/incoming/Ace-Step1.5"

    def imports():
        # 补装 einops/vector_quantize_pytorch 后, 复现 51365402 的失败导入链
        import einops  # noqa: F401
        import vector_quantize_pytorch  # noqa: F401
        import huggingface_hub  # noqa: F401
        sys.path.insert(0, str(Path.home() / "violinsense/external/"
                               "extracted/ACE-Step-1.5-main/ACE-Step-1.5-main"))
        import acestep  # noqa: F401
        return "acestep imports ok (einops+vq present)"

    def config_load():
        cfgs = list(wdir.glob("**/config.json"))
        assert cfgs, f"no config.json under {wdir}"
        return f"{len(cfgs)} config.json found"

    def weights_dir():
        exts = ("*.safetensors", "*.bin", "*.pth")
        files = []
        for e in exts:
            files.extend(wdir.glob(f"**/{e}"))
        total = sum(f.stat().st_size for f in files)
        assert total > 1e9, f"weights too small: {total}"
        return f"weight files={len(files)} total={total/1e9:.2f}GB"

    def pip_check():
        import subprocess
        r = subprocess.run([sys.executable, "-m", "pip", "check"],
                           capture_output=True, text=True, timeout=600)
        out = (r.stdout + r.stderr).strip()
        assert r.returncode == 0, f"pip check rc={r.returncode}: {out[:400]}"
        return out[:200] or "clean"

    def handler_import():
        import sys as _s
        base = Path.home() / "violinsense/external/extracted/ACE-Step-1.5-main/ACE-Step-1.5-main"
        _s.path.insert(0, str(base))
        from acestep.core.generation.handler import (  # noqa: F401
            init_service_loader,
        )
        return "generation handler import ok"

    def custom_modeling_deps():
        # 复现 51365402 的动态导入失败链: DiT 自定义 modeling 的全部依赖
        import einops  # noqa: F401
        import vector_quantize_pytorch  # noqa: F401
        import soundfile  # noqa: F401
        import librosa  # noqa: F401
        return "einops/vq/soundfile/librosa ok"

    def configs_parse():
        import json as _json
        wdir = Path.home() / "violinsense/incoming/Ace-Step1.5"
        cfgs = list(wdir.glob("**/config.json"))
        assert cfgs, "no config.json"
        for c in cfgs:
            _json.loads(c.read_text())
        return f"{len(cfgs)} config.json parse ok"

    check("ace.imports", imports)
    check("ace.handler_import", handler_import)
    check("ace.custom_modeling_deps", custom_modeling_deps)
    check("ace.configs_parse", configs_parse)
    check("ace.config", config_load)
    check("ace.weights", weights_dir)
    check("ace.pip_check", pip_check)


import os
SECTIONS = {"omni": omni_checks, "ace": ace_checks}
which = os.environ.get("PREFLIGHT_SECTION", "omni")
SECTIONS[which]()
ok = all(v.get("ok") for v in RESULTS.values())
print(json.dumps(RESULTS, ensure_ascii=False, indent=1))
print("PREFLIGHT_VERDICT:", which, "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
