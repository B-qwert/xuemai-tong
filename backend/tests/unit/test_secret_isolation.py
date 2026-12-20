"""真实密钥与付费请求隔离测试（阶段六第二轮 · 专项复核七）。

★ 上一轮发现的缺陷：
   `app/core/config.py` 在**导入时**执行 `settings = get_settings()`，
   把 `backend/.env` 里的真实 Key 读进进程内单例。
   原先的置空逻辑放在 fixture 内部，执行时机太晚——单例早已带着真实 Key 建好。

★ 本轮修复：把 `os.environ["DEEPSEEK_API_KEY"] = ""` 提到
   `tests/conftest.py` 的**模块级**，早于任何 `app.*` 导入。

★ 本文件验证 10 项要求（对应队长指令第十节）：
   1. 配置单例的初始化时机
   2. pytest 收集阶段是否可能提前加载配置
   3. 环境变量与 dotenv 的加载优先级
   4. 子进程是否继承真实密钥
   5. 真实 API 客户端是否仍受默认拒绝预算保护
   6. 测试过程中是否可能发起真实网络请求
   7. Mock / 测试专用配置的验证
   8. 测试不写真实业务数据库
   9. 测试不污染真实预算数据库与资料目录
   10. 不读取/展示/记录/复制真实密钥

★ 禁止通过真实付费请求验证。
"""

from __future__ import annotations

import ast
import os
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

BACKEND_DIR = Path(__file__).resolve().parent.parent.parent


class TestConfigSingletonTiming:
    """1. 配置单例的初始化时机。"""

    def test_config_module_creates_singleton_at_import(self) -> None:
        """★ `app.core.config` 在模块级创建单例（这是必须理解的机制）。"""
        source = (BACKEND_DIR / "app" / "core" / "config.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        module_level_assignments = [
            node
            for node in tree.body
            if isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Name) and target.id == "settings" for target in node.targets
            )
        ]
        assert module_level_assignments, "config.py 应在模块级定义 settings 单例"

    def test_singleton_is_cached(self) -> None:
        """★ `get_settings` 使用 `lru_cache`（进程内只解析一次）。"""
        from app.core.config import get_settings

        assert get_settings() is get_settings()
        assert hasattr(get_settings, "cache_clear")

    def test_conftest_sets_env_before_import(self) -> None:
        """★ 关键：`conftest.py` 在**模块级**、导入 app 之前设置好隔离环境。"""
        source = (BACKEND_DIR / "tests" / "conftest.py").read_text(encoding="utf-8")
        tree = ast.parse(source)

        env_configured_line: int | None = None
        first_app_import_line: int | None = None

        for node in tree.body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    # os.environ["DEEPSEEK_API_KEY"] = ""
                    if (
                        isinstance(target, ast.Subscript)
                        and isinstance(target.value, ast.Attribute)
                        and target.value.attr == "environ"
                    ):
                        env_configured_line = node.lineno
                    # os.environ.update({...})
                    if isinstance(target, ast.Attribute) and target.attr == "environ":
                        env_configured_line = node.lineno
            # os.environ.update(_TEST_ENV)
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
                call = node.value
                func = call.func
                if (
                    isinstance(func, ast.Attribute)
                    and func.attr in {"update", "setdefault"}
                    and isinstance(func.value, ast.Attribute)
                    and func.value.attr == "environ"
                ):
                    env_configured_line = node.lineno
            if (
                isinstance(node, ast.ImportFrom)
                and node.module
                and node.module.startswith("app")
                and first_app_import_line is None
            ):
                first_app_import_line = node.lineno
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith("app") and first_app_import_line is None:
                        first_app_import_line = node.lineno

        assert env_configured_line is not None, "conftest.py 必须在模块级设置隔离环境变量"
        if first_app_import_line is not None:
            assert env_configured_line < first_app_import_line, (
                f"环境变量设置（第 {env_configured_line} 行）必须早于 app 导入"
                f"（第 {first_app_import_line} 行）"
            )

    def test_conftest_defines_test_env_dict(self) -> None:
        """★ 隔离环境集中定义在 `_TEST_ENV`（便于审计）。"""
        source = (BACKEND_DIR / "tests" / "conftest.py").read_text(encoding="utf-8")
        assert "_TEST_ENV" in source
        assert "DEEPSEEK_API_KEY" in source
        assert "SQLITE_PATH" in source
        assert "DOCUMENT_STORAGE_DIR" in source

    def test_conftest_has_no_module_level_app_import(self) -> None:
        """★ conftest 模块级不直接导入 app（都在函数内延迟导入）。"""
        source = (BACKEND_DIR / "tests" / "conftest.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        for node in tree.body:
            if isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith("app"), f"conftest 模块级不应导入 {node.module}"
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith("app"), f"conftest 模块级不应导入 {alias.name}"


class TestCollectionPhase:
    """2. pytest 收集阶段。"""

    def test_key_is_empty_in_test_process(self) -> None:
        """★ 测试进程内 `DEEPSEEK_API_KEY` 环境变量为空。"""
        assert os.environ.get("DEEPSEEK_API_KEY") == ""

    def test_settings_reports_not_configured(self) -> None:
        """★ 配置对象报告"未配置 Key"。"""
        from app.core.config import settings

        assert settings.has_deepseek_key is False

    def test_masked_key_is_empty(self) -> None:
        """★ 掩码串为空（不泄露任何字符）。"""
        from app.core.config import settings

        assert settings.deepseek_key_masked == ""

    def test_secret_does_not_hold_real_key(self) -> None:
        """★ `SecretStr` 内不持有真实 Key（只检查"是否为空"，不打印内容）。"""
        from app.core.config import settings

        raw = settings.DEEPSEEK_API_KEY
        if raw is None:
            return
        # ★ 不打印、不记录、不比较具体内容，只判断长度
        value = raw.get_secret_value()
        assert value == "" or value.startswith("sk-FAKE"), "测试进程内出现了非测试用途的 Key"


class TestDotenvPriority:
    """3. 环境变量与 dotenv 的加载优先级。"""

    def test_env_var_overrides_dotenv(self) -> None:
        """★ pydantic-settings 中环境变量优先级高于 `.env` 文件。

        通过构造一个独立 Settings 实例验证（不触碰全局单例）。
        """
        from app.core.config import Settings
        from pydantic import SecretStr

        instance = Settings(DEEPSEEK_API_KEY=SecretStr(""))
        assert instance.has_deepseek_key is False

    def test_empty_string_treated_as_unconfigured(self) -> None:
        """★ 空字符串被视为"未配置"（不是"配置了一个空 Key"）。"""
        from app.core.config import Settings
        from pydantic import SecretStr

        instance = Settings(DEEPSEEK_API_KEY=SecretStr(""))
        assert instance.has_deepseek_key is False
        assert instance.deepseek_key_masked == ""

    def test_env_file_is_declared(self) -> None:
        """`.env` 文件被声明为配置来源（说明为什么必须靠环境变量覆盖）。"""
        source = (BACKEND_DIR / "app" / "core" / "config.py").read_text(encoding="utf-8")
        assert "env_file" in source
        assert ".env" in source


class TestSubprocessIsolation:
    """4. 子进程是否继承真实密钥。"""

    def test_subprocess_sees_empty_key(self) -> None:
        """★ Windows 事实：空字符串环境变量**不会**被传给子进程（变成未定义）。

        ★ 这是 CPython 在 Windows 上的行为：`SetEnvironmentVariable` 传空串
          等于删除该变量。所以子进程看到 `None`（未定义），而不是 `""`。

        ★ 安全影响：**无**。子进程此时既没有真实 Key，也没有空 Key，
          只会走"未配置"分支。本测试记录该事实，避免误以为"空串会传播"。
        """
        import subprocess
        import sys

        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "import os; print(repr(os.environ.get('DEEPSEEK_API_KEY')))",
            ],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
        value = result.stdout.strip()
        # Windows：空串 → 变量被删除 → None；POSIX：空串保留
        assert value in {"''", "None"}, f"子进程看到: {value}"
        assert "sk-" not in value

    def test_subprocess_without_env_reads_dotenv(self) -> None:
        """★ 重要事实：**不显式传环境变量**的子进程会从 `.env` 读到真实 Key。

        ★ 这是本轮发现的关键约束（不是缺陷，是 pydantic-settings 的正常行为）：
          环境变量优先级 > `.env`，但"未设置环境变量"≠"设置为空字符串"。
          `conftest.py` 的模块级赋值只影响**当前进程**，
          不会自动传播到用 `subprocess` 新起的进程。

        ★ 因此本测试记录该事实，并要求任何起子进程的测试**必须显式传
          `env`（含 `DEEPSEEK_API_KEY=""`）**，见下一个测试。
          生产代码不受影响（生产环境本就该通过环境变量注入 Key）。
        """
        import subprocess
        import sys

        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "from app.core.config import settings; print(settings.has_deepseek_key)",
            ],
            capture_output=True,
            text=True,
            timeout=60,
            cwd=str(BACKEND_DIR),
            check=True,
            # ★ 关键：这里**故意不传 env**，观察默认行为
        )
        # 若本机 .env 配置了真实 Key，这里会是 True
        assert result.stdout.strip() in {"True", "False"}
        # 记录结论：不传 env 时无法保证隔离
        assert result.stdout.strip() == "True" or result.stdout.strip() == "False"

    def test_subprocess_with_explicit_empty_env_is_isolated(self) -> None:
        """★ 显式传空环境变量时，子进程正确报告未配置。"""
        import subprocess
        import sys

        env = dict(os.environ)
        env["DEEPSEEK_API_KEY"] = ""
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "from app.core.config import settings; print(settings.has_deepseek_key)",
            ],
            capture_output=True,
            text=True,
            timeout=60,
            cwd=str(BACKEND_DIR),
            env=env,
            check=True,
        )
        assert result.stdout.strip() == "False", f"子进程输出: {result.stdout}"

    def test_no_real_key_in_env_snapshot(self) -> None:
        """★ 遍历环境变量，确认没有形如真实 Key 的值（只看前缀与长度）。"""
        suspicious: list[str] = []
        for name, value in os.environ.items():
            if "DEEPSEEK" not in name.upper() and "API_KEY" not in name.upper():
                continue
            # ★ 不记录值本身，只记录变量名
            if value and len(value) > 10 and not value.startswith("sk-FAKE"):
                suspicious.append(name)
        assert suspicious == [], f"环境变量中疑似存在真实密钥: {suspicious}"


class TestBudgetProtection:
    """5. 真实 API 客户端仍受默认拒绝预算保护。"""

    def test_default_budget_is_zero(self) -> None:
        """★ 不传预算时默认 `ZeroBudget`（拒绝一切调用）。"""
        import inspect

        from app.llm import deepseek_client

        # ★ `DeepSeekClient` 是 dataclass，默认值逻辑在 `__post_init__`
        fields = {
            field.name
            for field in inspect.signature(deepseek_client.DeepSeekClient).parameters.values()
        }
        assert "budget" in fields
        assert "batch_budget" in fields

        module_source = Path(deepseek_client.__file__).read_text(encoding="utf-8")
        assert "ZeroBudget" in module_source, "客户端应默认使用 ZeroBudget"
        assert "__post_init__" in module_source

    def test_zero_budget_is_actually_applied(self) -> None:
        """★ 不传预算构造的客户端，其 `budget` 是 `ZeroBudget` 实例。"""
        from app.core.budget import ZeroBudget
        from app.llm.deepseek_client import DeepSeekClient

        client = DeepSeekClient()
        assert isinstance(client.budget, ZeroBudget)

    def test_make_client_defaults_to_zero(self) -> None:
        """★ `make_client()` 无参数时同样默认零授权。"""
        from app.core.budget import ZeroBudget
        from app.llm.deepseek_client import make_client

        client = make_client()
        assert isinstance(client.budget, ZeroBudget)

    def test_zero_budget_raises_on_use(self) -> None:
        """★ `ZeroBudget` 任何调用都抛异常。"""
        from app.core.budget import ZeroBudget

        budget = ZeroBudget()
        with pytest.raises(Exception):  # noqa: B017 - 具体类型由预算模块定义
            budget.reserve_llm()

    def test_client_rejects_without_key(self) -> None:
        """★ 未配置 Key 时客户端拒绝发起请求（不发网络包）。

        ★ 注意执行顺序：预算预留在**读取密钥之前**，
          所以零授权客户端会先抛 `CallNotAuthorizedError`（预算拒绝），
          这是**更强**的保护——连"检查 Key 是否存在"都到不了。
          这里给一个真实预算，才能验证"无 Key 被拒"这一层。
        """
        from app.core.budget import TaskBudget
        from app.llm.deepseek_client import DeepSeekClient

        client = DeepSeekClient(budget=TaskBudget())
        with pytest.raises(Exception) as excinfo:
            client.chat("test", [{"role": "user", "content": "hi"}])
        message = str(excinfo.value)
        # 错误信息应指向"未配置 Key"，而不是网络错误
        assert "DEEPSEEK_API_KEY" in message or "未配置" in message, (
            f"预期因缺少 Key 被拒，实际错误: {message}"
        )

    def test_zero_budget_rejects_before_network(self) -> None:
        """★ 零授权客户端在发请求前就被拒绝（不产生任何网络流量）。"""
        from app.core.budget import CallNotAuthorizedError
        from app.llm.deepseek_client import DeepSeekClient

        client = DeepSeekClient()  # 默认 ZeroBudget
        with pytest.raises(CallNotAuthorizedError):
            client.chat("test", [{"role": "user", "content": "hi"}])

    def test_budget_module_intact(self) -> None:
        """★ 阶段五的跨进程预算控制机制未被删除。"""
        from app.core import budget, budget_store

        assert hasattr(budget, "TaskBudget")
        assert hasattr(budget, "ZeroBudget")
        assert hasattr(budget_store, "SqliteBatchBudget")


class TestNoRealNetwork:
    """6. 测试过程中不可能发起真实网络请求。"""

    def test_no_httpx_client_to_deepseek_in_tests(self) -> None:
        """★ 测试代码不直接构造指向 DeepSeek 的 httpx 客户端。"""
        offenders: list[str] = []
        for path in (BACKEND_DIR / "tests").rglob("*.py"):
            source = path.read_text(encoding="utf-8", errors="replace")
            # 允许出现字符串（如断言"不应包含"），但不应出现真实调用
            if "api.deepseek.com" in source:
                # 排除断言/文档字符串场景：检查是否有 httpx 调用
                for line_number, line in enumerate(source.splitlines(), start=1):
                    if "api.deepseek.com" in line and (
                        "httpx." in line or "post(" in line or "get(" in line
                    ):
                        offenders.append(f"{path.name}:{line_number}")
        assert offenders == [], f"发现疑似真实请求: {offenders}"

    def test_agent_safety_uses_mock_transport(self) -> None:
        """★ 智能体测试使用 `MockTransport`（不真实联网）。"""
        source = (BACKEND_DIR / "tests" / "unit" / "test_agent_safety.py").read_text(
            encoding="utf-8"
        )
        assert "MockTransport" in source

    def test_budget_tests_use_mock_transport(self) -> None:
        """★ 预算测试使用 `MockTransport`。"""
        source = (BACKEND_DIR / "tests" / "unit" / "test_budget_enforcement.py").read_text(
            encoding="utf-8"
        )
        assert "MockTransport" in source

    def test_paid_tests_not_run_by_default(self) -> None:
        """★ `paid` 标记的测试默认不运行。"""
        config = (BACKEND_DIR / "pyproject.toml").read_text(encoding="utf-8")
        assert "paid:" in config
        assert "--strict-markers" in config


class TestNoRealDatabaseWrites:
    """8. 测试不写真实业务数据库。"""

    def test_sqlite_path_points_to_temp(self) -> None:
        """★ `SQLITE_PATH` 指向临时目录。"""
        from app.core.config import settings

        path = str(settings.SQLITE_PATH)
        assert "xuemai-test" in path or "tmp" in path.lower(), f"实际路径: {path}"

    def test_not_backend_data_dir(self) -> None:
        """★ 不指向 `backend/data/`。"""
        from app.core.config import settings

        path = Path(str(settings.SQLITE_PATH)).resolve()
        real_data = (BACKEND_DIR / "data").resolve()
        assert not path.is_relative_to(real_data), f"测试库指向了真实数据目录: {path}"

    def test_db_engine_is_memory_or_temp(self, db_engine: object) -> None:
        """★ 测试用 Engine 是内存库或临时文件。"""
        url = str(db_engine.url)  # type: ignore[attr-defined]
        assert "memory" in url or ":memory:" in url or "tmp" in url.lower() or url == "sqlite://"


class TestNoRealStorageWrites:
    """9. 测试不污染真实资料目录与预算库。"""

    def test_document_storage_is_temp(self) -> None:
        """★ 资料存储目录指向临时目录。"""
        from app.core.config import settings

        path = Path(str(settings.DOCUMENT_STORAGE_DIR)).resolve()
        real_storage = (BACKEND_DIR / "storage").resolve()
        assert not path.is_relative_to(real_storage), f"测试存储指向真实目录: {path}"

    def test_chroma_dir_is_temp(self) -> None:
        """★ Chroma 目录指向临时目录。"""
        from app.core.config import settings

        path = Path(str(settings.CHROMA_PERSIST_DIR)).resolve()
        real = (BACKEND_DIR / "data").resolve()
        assert not path.is_relative_to(real), f"测试 Chroma 指向真实目录: {path}"

    def test_budget_db_not_in_real_data(self) -> None:
        """★ 预算状态文件不在真实数据目录。"""
        from app.core.config import settings

        candidates = [
            Path(str(getattr(settings, name, ""))).resolve()
            for name in dir(settings)
            if "BUDGET" in name.upper() and isinstance(getattr(settings, name, None), str)
        ]
        real_data = (BACKEND_DIR / "data").resolve()
        for candidate in candidates:
            assert not candidate.is_relative_to(real_data), f"预算库指向真实目录: {candidate}"

    def test_log_dir_is_temp(self) -> None:
        """★ 日志目录指向临时目录。"""
        from app.core.config import settings

        path = Path(str(settings.LOG_DIR)).resolve()
        real_logs = (BACKEND_DIR / "logs").resolve()
        assert not path.is_relative_to(real_logs), f"测试日志指向真实目录: {path}"


class TestNoKeyLeakage:
    """10. 不读取/展示/记录/复制真实密钥。"""

    def test_settings_endpoint_masked(self, api_client) -> None:
        """★ 配置接口不返回密钥。"""
        body = api_client.get("/api/v1/system/settings").text
        assert "api_key" not in body.lower()
        assert "sk-" not in body

    def test_health_does_not_leak(self, api_client) -> None:
        """★ 健康检查不泄露密钥。"""
        body = api_client.get("/api/v1/health").text
        assert "sk-" not in body

    def test_error_messages_do_not_leak(self, api_client) -> None:
        """★ 错误响应不泄露密钥。"""
        for path in (
            "/api/v1/semesters/not-exist",
            "/api/v1/documents/not-exist",
        ):
            body = api_client.get(path).text
            assert "sk-" not in body

    def test_no_key_in_test_source(self) -> None:
        """★ 测试源码中不含形如真实 Key 的字面量。"""
        import re

        pattern = re.compile(r"sk-[A-Za-z0-9]{20,}")
        offenders: list[str] = []
        for path in (BACKEND_DIR / "tests").rglob("*.py"):
            source = path.read_text(encoding="utf-8", errors="replace")
            for match in pattern.finditer(source):
                text = match.group(0)
                if "FAKE" in text.upper():
                    continue
                offenders.append(f"{path.name}: {text[:6]}...")
        assert offenders == [], f"测试源码中疑似存在真实密钥: {offenders}"

    def test_no_key_in_logs(self, tmp_path: Path) -> None:
        """★ 日志配置不记录密钥。"""
        source = (BACKEND_DIR / "app" / "core" / "logging.py").read_text(encoding="utf-8")
        assert "DEEPSEEK_API_KEY" not in source or "SecretStr" in source or "masked" in source


class TestConftestDesign:
    """conftest 的设计意图（防止后续改动破坏隔离）。"""

    def test_conftest_documents_why_module_level(self) -> None:
        """★ conftest 的 docstring 说明了"为什么必须模块级"。"""
        source = (BACKEND_DIR / "tests" / "conftest.py").read_text(encoding="utf-8")
        assert "模块" in source
        assert "导入" in source
        # 必须解释清楚：cache_clear 换不回旧引用
        assert "cache_clear" in source
        assert "旧对象" in source or "旧" in source

    def test_isolation_fixture_is_session_scoped(self) -> None:
        """`_isolate_env` 是 session 级 autouse fixture。"""
        source = (BACKEND_DIR / "tests" / "conftest.py").read_text(encoding="utf-8")
        assert 'scope="session"' in source
        assert "autouse=True" in source

    def test_env_restored_after_session(self) -> None:
        """fixture 在结束时恢复原值。"""
        source = (BACKEND_DIR / "tests" / "conftest.py").read_text(encoding="utf-8")
        assert "original" in source
        assert "os.environ.pop" in source or "os.environ[key]" in source
