"""范围声明 / Scope: V1.0 工作流 O(Self-hosted Platform) 新增 — 部署配置对照测试。

deploy/.env.example 与 backend 真实环境变量读取面逐一对照 + compose 文件结构
校验(纯文本/AST/YAML 校验, 不需要 docker, 集群上可直接跑)。

诚实声明(评审要求) / Honest scope note:
字面任务为 "断言每个非注释变量在 config.py 中存在", 但 DATABASE_URL 与
VIOLINSENSE_SOUNDFONT_PATH 由 config.py 之外的模块读取
(backend/app/database/job_queue.py, backend/alembic/env.py,
backend/app/api/ensemble_instruments.py), 而 config.py 不在本工作流可改范围
(只新增文件)。因此本测试核对的是 "backend 真实读取面"(AST 扫描 os.environ.get
/ os.getenv), 并对 config.py 自身的读取变量做双向全覆盖断言;
deploy/.env.example 中每个变量都标注了真实读取位置。
The literal task said "assert every non-comment variable exists in config.py",
but DATABASE_URL / VIOLINSENSE_SOUNDFONT_PATH are read outside config.py and
config.py is outside this workflow's edit scope (new files only). So this test
verifies the backend's real env-read surface via AST scanning, plus a
bidirectional coverage assertion for config.py's own variables.

证据标签 / Evidence tags used in assertions:
  CODE_ENV_READ   — AST 证实某模块用 os.environ.get/os.getenv 读取该名
  CONFIG_CONST    — config.py 模块级常量
  DEPLOY_FILE     — 变量名出现在 deploy/ 文件(compose/Dockerfile 自身消费)
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
DEPLOY = REPO_ROOT / "deploy"
ENV_EXAMPLE = DEPLOY / ".env.example"
COMPOSE_MAIN = DEPLOY / "docker-compose.yml"
COMPOSE_GPU = DEPLOY / "docker-compose.gpu.yml"
DOCKERFILE_BACKEND = DEPLOY / "Dockerfile.backend"
DOCKERFILE_FRONTEND = DEPLOY / "Dockerfile.frontend"

# config.py 之外的消费面扫描范围(与真实读取面一致, 见文件头诚实声明)。
# Scan roots for the real env-read surface (see honest scope note above).
SCAN_DIRS = (
    REPO_ROOT / "backend" / "app",
    REPO_ROOT / "backend" / "alembic",
    REPO_ROOT / "backend" / "workers",
    REPO_ROOT / "engines",
    REPO_ROOT / "model_gateway",
)

# deploy/.env.example 必须出现的变量(任务验收清单)。
# Variables that must appear in deploy/.env.example (acceptance list).
REQUIRED_VARS = (
    "DATABASE_URL",
    "VIOLINSENSE_DATA_DIR",
    "VIOLINSENSE_SOUNDFONT_PATH",
    "VIOLINSENSE_MAX_UPLOAD_MB",
)

# 仅信息项: 允许出现在 .env.example 但既非 env 读取也非 deploy 文件消费的
# 名字 — 必须是 config.py 模块级常量且当前为注释行(写激活行无效)。
# Informational-only entries: must be a config.py module constant AND stay
# commented-out (an active line would have no effect).
INFO_ONLY_VARS = frozenset({"API_PREFIX"})


# ---------------------------------------------------------------- helpers ----
def _template_text() -> str:
    assert ENV_EXAMPLE.exists(), f"missing {ENV_EXAMPLE}"
    return ENV_EXAMPLE.read_text(encoding="utf-8")


def _active_env_vars() -> dict[str, str]:
    """解析 .env.example 的激活行(非注释, NAME=VALUE)。

    Parse the active lines of .env.example (non-comment NAME=VALUE).
    """
    active: dict[str, str] = {}
    for raw in _template_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", line)
        assert m, f".env.example 激活行格式异常 / malformed active line: {raw!r}"
        active[m.group(1)] = m.group(2).strip()
    return active


def _env_name_of_call(node: ast.Call) -> str | None:
    """识别 os.environ.get("X"...) / os.getenv("X"...) 的常量名参数。

    Recognize constant first args of os.environ.get / os.getenv calls.
    """
    func = node.func
    if not isinstance(func, ast.Attribute) or func.attr not in ("get", "getenv"):
        return None
    value = func.value
    is_environ_get = (
        func.attr == "get"
        and isinstance(value, ast.Attribute)
        and value.attr == "environ"
        and isinstance(value.value, ast.Name)
        and value.value.id == "os"
    )
    is_getenv = (
        func.attr == "getenv"
        and isinstance(value, ast.Name)
        and value.id == "os"
    )
    if not (is_environ_get or is_getenv):
        return None
    if not node.args:
        return None
    arg = node.args[0]
    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
        return arg.value
    return None  # 动态变量名(如 gateway BYOK)不纳入静态证据 / dynamic name


def _scan_env_reads() -> dict[str, set[str]]:
    """AST 扫描读取面: 返回 {env_name: {相对文件路径...}}。

    AST scan of the env-read surface: {env_name: {repo-relative files}}.
    """
    reads: dict[str, set[str]] = {}
    for base in SCAN_DIRS:
        for path in sorted(base.rglob("*.py")):
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                name = _env_name_of_call(node)
                if name:
                    reads.setdefault(name, set()).add(
                        str(path.relative_to(REPO_ROOT))
                    )
    return reads


def _config_py_facts() -> tuple[set[str], set[str]]:
    """AST 解析 backend/app/config.py: (os.environ.get 名集合, 模块级常量名集合)。

    AST facts for backend/app/config.py: (env names it reads, module constants).
    """
    src = (REPO_ROOT / "backend" / "app" / "config.py").read_text(encoding="utf-8")
    tree = ast.parse(src, "backend/app/config.py")
    env_names: set[str] = set()
    constants: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    constants.add(target.id)
        if isinstance(node, (ast.Assign, ast.Expr)):
            for sub in ast.walk(node):
                if isinstance(sub, ast.Call):
                    name = _env_name_of_call(sub)
                    if name:
                        env_names.add(name)
    return env_names, constants


def _config_api_prefix() -> str:
    """提取 config.API_PREFIX 常量值(冻结契约 / frozen contract)."""
    src = (REPO_ROOT / "backend" / "app" / "config.py").read_text(encoding="utf-8")
    tree = ast.parse(src, "backend/app/config.py")
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if (
                    isinstance(target, ast.Name)
                    and target.id == "API_PREFIX"
                    and isinstance(node.value, ast.Constant)
                ):
                    return str(node.value.value)
    raise AssertionError("config.py 缺少 API_PREFIX 常量 / API_PREFIX constant missing")


def _deploy_raw_texts() -> dict[Path, str]:
    texts: dict[Path, str] = {}
    for p in (COMPOSE_MAIN, COMPOSE_GPU, DOCKERFILE_BACKEND, DOCKERFILE_FRONTEND):
        assert p.exists(), f"missing deploy file: {p}"
        texts[p] = p.read_text(encoding="utf-8")
    return texts


# ------------------------------------------------------------------ tests ----
class TestEnvExampleVsCode:
    """deploy/.env.example 与 backend 读取面逐一对照 / per-variable cross-check."""

    def test_active_vars_are_actually_consumed(self):
        """每个激活变量必须落在三类证据之一, 否则列出排查线索。

        Each active variable must have one of three kinds of evidence, else the
        failure message lists what was checked (no silent drift allowed).
        """
        reads = _scan_env_reads()
        config_env, _ = _config_py_facts()
        deploy_texts = _deploy_raw_texts()
        active = _active_env_vars()
        assert active, ".env.example 无激活变量 / no active variables parsed"

        unexplained: list[str] = []
        for name in sorted(active):
            if name in config_env:
                continue  # 证据: CODE_ENV_READ (config.py)
            if name in reads:
                continue  # 证据: CODE_ENV_READ (config.py 之外的读取点)
            if any(name in text for text in deploy_texts.values()):
                continue  # 证据: DEPLOY_FILE (compose/Dockerfile 自身消费)
            if name in INFO_ONLY_VARS:
                # INFO_ONLY 必须保持注释态(激活行已在此处被排除 — 能进 active
                # 就说明它没注释, 直接判失败)。
                unexplained.append(f"{name}: INFO_ONLY 变量不允许出现在激活行")
                continue
            hit = [str(p.relative_to(REPO_ROOT)) for p in deploy_texts]
            unexplained.append(
                f"{name}: 无代码读取证据(config.py 及 backend/engines/model_gateway "
                f"AST 扫描未命中), 也未出现在 deploy 文件 {hit}"
            )
        assert not unexplained, "存在无消费证据的环境变量:\n" + "\n".join(unexplained)

    def test_config_py_env_vars_all_documented(self):
        """反向核对: config.py 读的每个环境变量都必须出现在模板中。

        Reverse check: every env var config.py reads must be present in the
        template (active or commented) — "逐一核对" 的 config.py 方向。
        """
        config_env, _ = _config_py_facts()
        assert config_env, "config.py 未解析到任何 env 读取(解析器失效?)"
        text = _template_text()
        missing = sorted(n for n in config_env if n not in text)
        assert not missing, f"config.py 读取但 .env.example 未记录: {missing}"

    def test_required_variables_present_and_active(self):
        """验收清单变量必须存在且为激活行(注释态不算交付)。

        Required variables must exist as ACTIVE lines (commented-out does not
        count as delivered).
        """
        active = _active_env_vars()
        missing = [v for v in REQUIRED_VARS if v not in active]
        assert not missing, f"必交付变量缺失或仅为注释: {missing}"

    def test_api_prefix_is_config_constant_not_env_var(self):
        """API_PREFIX 必须是 config.py 常量且在模板中仅作注释信息项。

        API_PREFIX must be a config.py constant and only an informational,
        commented entry in the template (the backend never reads it from env).
        """
        prefix = _config_api_prefix()
        assert prefix == "/api/v1", f"API_PREFIX 契约漂移: {prefix}"
        text = _template_text()
        assert "API_PREFIX" in text, "模板缺少 API_PREFIX 信息项"
        active = _active_env_vars()
        assert "API_PREFIX" not in active, (
            "API_PREFIX 是 config.py 冻结常量, 不允许写成激活 env 行"
        )

    def test_no_real_secret_values_in_template(self):
        """模板不得携带真实密钥形态的值(AGENTS.md #3 / secrets hygiene)."""
        text = _template_text()
        assert not re.search(
            r"(sk-[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{16,}|AKIA[0-9A-Z]{16})",
            text,
        ), ".env.example 疑似携带真实密钥"
        active = _active_env_vars()
        for name, value in active.items():
            if any(tag in name for tag in ("PASSWORD", "TOKEN", "SECRET", "KEY")):
                assert value in ("", "change_me_local"), (
                    f"{name} 默认值不是空串/占位符: {value!r}"
                )


@pytest.fixture(scope="module")
def compose() -> dict:
    """主 compose 文件解析结果(模块级缓存, 避免 class-instance-method 弃用警告)。

    Parsed main compose file, cached at module scope (avoids the deprecated
    class-scoped instance-method fixture pattern).
    """
    data = yaml.safe_load(COMPOSE_MAIN.read_text(encoding="utf-8"))
    assert isinstance(data, dict) and "services" in data, "compose 结构异常"
    return data


@pytest.fixture(scope="module")
def compose_gpu() -> dict:
    return yaml.safe_load(COMPOSE_GPU.read_text(encoding="utf-8"))


class TestComposeStructure:
    """compose 文件 YAML 结构校验(无 docker 环境的语法/结构层验收)。

    YAML structure checks for the compose files — the syntax-level acceptance
    leg for environments without docker (the cluster here has no docker CLI).
    """

    def test_cpu_services_declared(self, compose):
        services = compose["services"]
        for name in ("postgres", "backend", "frontend", "worker"):
            assert name in services, f"缺少服务: {name}"
        assert services["postgres"]["image"].startswith("postgres:16"), (
            "postgres 基线应为 postgres:16"
        )
        assert "cpu" in services["backend"]["profiles"], "backend 未挂 cpu profile"
        assert "worker" not in services["backend"]["profiles"], (
            "worker 应为独立 opt-in profile, 不得混入 cpu 默认"
        )

    def test_backend_build_targets_and_data_volume(self, compose):
        backend = compose["services"]["backend"]
        assert backend["build"]["dockerfile"] == "deploy/Dockerfile.backend"
        volumes = " ".join(backend.get("volumes", []))
        assert "/app/data" in volumes, "backend 必须挂载数据卷 /app/data"

    def test_worker_is_opt_in_with_honest_mount_example(self, compose):
        worker = compose["services"]["worker"]
        assert "worker" in worker.get("profiles", []), "worker 必须 opt-in"
        assert worker["command"] == [
            "python",
            "-m",
            "backend.workers.transcribe_worker",
        ], "worker 入口与 backend/workers/transcribe_worker.py 不一致"

    def test_gpu_override_declares_nvidia(self, compose_gpu):
        backend = compose_gpu["services"]["backend"]
        devices = backend["deploy"]["resources"]["reservations"]["devices"]
        drivers = [d.get("driver") for d in devices]
        assert "nvidia" in drivers, "GPU override 未声明 nvidia device"
        gpu_text = COMPOSE_GPU.read_text(encoding="utf-8")
        # 前置条件必须如实写明(nvidia-container-toolkit), 不得虚报开箱即用。
        assert "nvidia-container-toolkit" in gpu_text, (
            "GPU override 未声明前置条件 nvidia-container-toolkit"
        )

    def test_healthcheck_matches_config_api_prefix(self, compose):
        prefix = _config_api_prefix()
        backend = compose["services"]["backend"]
        probe = " ".join(backend["healthcheck"]["test"])
        assert f"{prefix}/health" in probe, (
            f"healthcheck 路径与 config.API_PREFIX={prefix} 不一致"
        )
        assert "127.0.0.1" in probe, "healthcheck 应探本机回环而非外部端口"


class TestDockerfileBackend:
    """后端镜像约束: 依赖清单来源 + 系统库层 + 权重不进镜像。

    Backend image constraints: dependency source, system-lib layer, and the
    no-weights-in-image rule.
    """

    def test_dependency_source_is_vsai_lock(self):
        text = DOCKERFILE_BACKEND.read_text(encoding="utf-8")
        assert "environments.lock/vsai.txt" in text, (
            "Dockerfile.backend 未引用 environments.lock/vsai.txt 依赖清单"
        )

    def test_system_lib_layer_declared(self):
        """libsndfile/ffmpeg/fluidsynth 说明层必须存在(soundfile/librosa/pyfluidsynth)。

        The libsndfile/ffmpeg/fluidsynth layer must be declared — these back
        soundfile, non-WAV decode, and the ctypes-loaded fluidsynth adapter.
        """
        text = DOCKERFILE_BACKEND.read_text(encoding="utf-8")
        for lib in ("libsndfile1", "ffmpeg", "fluidsynth"):
            assert lib in text, f"缺少系统库层: {lib}"

    def test_no_weights_or_soundfont_in_image(self):
        """镜像不得 COPY 权重/声音字体/用户数据(volume 挂载说明见 compose)。

        The image must not COPY weights / SoundFonts / user data — runtime
        volume mounts only (see annotated compose examples).
        """
        text = DOCKERFILE_BACKEND.read_text(encoding="utf-8")
        copy_lines = [ln for ln in text.splitlines() if ln.lstrip().startswith("COPY")]
        assert copy_lines, "Dockerfile 无 COPY 层(解析失效?)"
        banned = ("*.sf2", "data/", "models/", "weights/", "web/dist", "deploy/")
        for line in copy_lines:
            for token in banned:
                assert token not in line, (
                    f"镜像 COPY 命中禁运物 {token}: {line.strip()}"
                )


class TestSmokeScriptHonesty:
    """deploy/smoke.sh 诚实性: 无 docker 时必须给 sbatch 替代, 不得虚报。

    deploy/smoke.sh honesty: the no-docker path must offer the sbatch
    alternative and must not fake a docker acceptance result.
    """

    def test_smoke_script_exists_with_honest_fallback(self):
        smoke = DEPLOY / "smoke.sh"
        assert smoke.exists(), "缺少 deploy/smoke.sh"
        text = smoke.read_text(encoding="utf-8")
        assert "sbatch" in text, "smoke.sh 缺少 HPC sbatch 替代说明"
        assert "SMOKE_SKIPPED" in text, "无 docker 路径必须显式 SKIP 而非 PASS"
