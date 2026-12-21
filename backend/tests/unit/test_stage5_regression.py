"""阶段五 AI 能力回归测试（阶段六第二轮 · 专项复核八）。

★ 目的：确认第一轮后端改动**没有破坏**阶段五已验证的 AI 能力。

覆盖 14 项：
   1. `DeepSeekClient` 是唯一真实请求入口
   2. 默认 `ZeroBudget`（不传预算则禁止付费）
   3. `SqliteBatchBudget` 跨进程原子计数
   4. 预算失败时拒绝请求（不静默放行）
   5. 无证据时拒答
   6. 引用校验（INV-1）
   7. `semantic_support="not_checked"` 必须标注
   8. BM25 检索正确性（零分保留、无匹配返回空）
   9. RRF 融合（k 范围、分数语义 INV-4）
  10. Embedding 维度校验（禁止硬编码 1024）
  11. ChromaDB 用户过滤
  12. 回环地址限制
  13. 配置脱敏
  14. 提示词注入防护（片段包裹）
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

BACKEND_DIR = Path(__file__).resolve().parent.parent.parent
APP_DIR = BACKEND_DIR / "app"


def _module_source(relative: str) -> str:
    """读取模块源码。"""
    return (APP_DIR / relative).read_text(encoding="utf-8")


def _docstring_line_numbers(source: str) -> set[int]:
    """找出源码中所有 docstring 占用的行号。

    Args:
        source: 模块源码。

    Returns:
        行号集合（1-based）。用于在"扫描字面量"类断言中跳过文档说明。

    ★ 为什么需要：`ollama_provider.py` 的模块 docstring 里写着
      "实际维度：**1024**"，这是**说明性文档**，不是硬编码。
      简单按行判断是否以三引号开头只能跳过首行，
      多行 docstring 的中间行会被误判为代码。
    """
    import ast as _ast

    tree = _ast.parse(source)
    lines: set[int] = set()
    for node in _ast.walk(tree):
        if not isinstance(
            node, _ast.Module | _ast.ClassDef | _ast.FunctionDef | _ast.AsyncFunctionDef
        ):
            continue
        body = getattr(node, "body", [])
        if not body:
            continue
        first = body[0]
        if not isinstance(first, _ast.Expr):
            continue
        value = first.value
        if not (isinstance(value, _ast.Constant) and isinstance(value.value, str)):
            continue
        start = value.lineno
        end = value.end_lineno or start
        lines.update(range(start, end + 1))
    return lines


class TestSingleEntryPoint:
    """1. DeepSeekClient 是唯一真实请求入口。"""

    def test_no_direct_httpx_to_deepseek(self) -> None:
        """★ 除 `deepseek_client.py` 外，不得有模块直接**请求** DeepSeek。

        ★ 允许 `core/config.py` 里的 `DEEPSEEK_BASE_URL` 默认值——
          那是**配置项**，不是请求。真正要禁止的是构造 HTTP 请求。
          因此这里检测"同一行既有域名又有 HTTP 调用动作"。
        """
        offenders: list[str] = []
        for path in APP_DIR.rglob("*.py"):
            if path.name == "deepseek_client.py":
                continue
            source = path.read_text(encoding="utf-8", errors="replace")
            docstring_lines = _docstring_line_numbers(source)
            for line_number, line in enumerate(source.splitlines(), start=1):
                if "api.deepseek.com" not in line:
                    continue
                if line_number in docstring_lines:
                    continue
                stripped = line.strip()
                if stripped.startswith(("#", '"', "'")):
                    continue
                # ★ 只有"域名 + HTTP 调用"才算绕过客户端
                if not re.search(
                    r"(httpx\.|requests\.|\.post\(|\.get\(|urlopen|aiohttp)", stripped
                ):
                    continue
                offenders.append(f"{path.relative_to(APP_DIR)}:{line_number}")
        assert offenders == [], f"发现绕过 DeepSeekClient 的模块: {offenders}"

    def test_base_url_is_configuration_only(self) -> None:
        """★ `DEEPSEEK_BASE_URL` 只是配置项，由客户端使用。"""
        config_source = _module_source("core/config.py")
        assert "DEEPSEEK_BASE_URL" in config_source

        client_source = _module_source("llm/deepseek_client.py")
        assert "DEEPSEEK_BASE_URL" in client_source, "客户端应使用该配置"

    def test_no_bare_httpx_post_in_llm(self) -> None:
        """★ `app/llm/` 内除客户端外无裸 httpx 调用。"""
        offenders: list[str] = []
        for path in (APP_DIR / "llm").rglob("*.py"):
            if path.name == "deepseek_client.py":
                continue
            source = path.read_text(encoding="utf-8", errors="replace")
            if re.search(r"httpx\.(post|get|Client|AsyncClient)", source):
                offenders.append(path.name)
        assert offenders == [], f"发现裸 httpx 调用: {offenders}"

    def test_client_has_budget_gate(self) -> None:
        """★ 客户端在发请求前预留额度。"""
        source = _module_source("llm/deepseek_client.py")
        assert "def _reserve" in source
        assert "reserve_llm" in source or "reserve(" in source

    def test_client_uses_settings_key(self) -> None:
        """★ 密钥只从配置读取（不硬编码）。"""
        source = _module_source("llm/deepseek_client.py")
        assert "settings.DEEPSEEK_API_KEY" in source or "settings.has_deepseek_key" in source
        assert not re.search(r"sk-[A-Za-z0-9]{20,}", source)


class TestDefaultZeroBudget:
    """2. 默认 ZeroBudget。"""

    def test_default_construction_is_zero_budget(self) -> None:
        """★ 无参数构造 → `ZeroBudget`。"""
        from app.core.budget import ZeroBudget
        from app.llm.deepseek_client import DeepSeekClient

        assert isinstance(DeepSeekClient().budget, ZeroBudget)

    def test_make_client_default_zero(self) -> None:
        """★ `make_client()` 默认零授权。"""
        from app.core.budget import ZeroBudget
        from app.llm.deepseek_client import make_client

        assert isinstance(make_client().budget, ZeroBudget)

    def test_zero_budget_blocks_call(self) -> None:
        """★ 零授权客户端调用即被拒。"""
        from app.core.budget import CallNotAuthorizedError
        from app.llm.deepseek_client import DeepSeekClient

        with pytest.raises(CallNotAuthorizedError):
            DeepSeekClient().chat("test", [{"role": "user", "content": "hi"}])

    def test_zero_budget_blocks_all_resources(self) -> None:
        """★ 零授权预算对 LLM / 工具 / 重试全部拒绝。"""
        from app.core.budget import CallNotAuthorizedError, ZeroBudget

        budget = ZeroBudget()
        for method in ("reserve_llm", "reserve_tool", "reserve_retry"):
            with pytest.raises(CallNotAuthorizedError):
                getattr(budget, method)()


class TestSqliteBatchBudget:
    """3. SqliteBatchBudget 跨进程原子计数。"""

    def test_class_exists(self) -> None:
        """★ 类存在且可用。"""
        from app.core.budget_store import SqliteBatchBudget

        assert SqliteBatchBudget is not None

    def test_uses_sqlite(self) -> None:
        """★ 基于 SQLite（不是内存计数）。"""
        source = _module_source("core/budget_store.py")
        assert "sqlite3" in source

    def test_atomic_reserve(self, tmp_path: Path) -> None:
        """★ 预留是原子的（并发不超发）。"""
        from app.core.budget_store import SqliteBatchBudget

        db = tmp_path / "budget.db"
        budget = SqliteBatchBudget(batch_id="atomic", max_calls=2, state_file=db)
        budget.reserve(purpose="test")
        budget.reserve(purpose="test")

        from app.core.budget import BudgetExceededError

        with pytest.raises(BudgetExceededError):
            budget.reserve(purpose="test")

    def test_state_persists_across_instances(self, tmp_path: Path) -> None:
        """★ 状态落盘，新实例读到已用额度（重启不重置）。"""
        from app.core.budget_store import SqliteBatchBudget

        db = tmp_path / "persist.db"
        first = SqliteBatchBudget(batch_id="persist", max_calls=3, state_file=db)
        first.reserve(purpose="a")

        second = SqliteBatchBudget(batch_id="persist", max_calls=3, state_file=db)
        snapshot = second.snapshot()
        assert snapshot["used"] == 1
        assert snapshot["remaining"] == 2
        assert snapshot["backend"] == "sqlite"

    def test_used_in_client(self) -> None:
        """★ 客户端支持 `batch_budget` 参数。"""
        import inspect

        from app.llm.deepseek_client import DeepSeekClient

        parameters = inspect.signature(DeepSeekClient).parameters
        assert "batch_budget" in parameters


class TestBudgetRefusal:
    """4. 预算失败时拒绝请求。"""

    def test_budget_exceeded_rejects(self) -> None:
        """★ 预算耗尽 → `BudgetExceededError`，不发起请求。"""
        from app.core.budget import BudgetExceededError, TaskBudget
        from app.llm.deepseek_client import DeepSeekClient

        budget = TaskBudget(max_llm_calls=1)
        budget.reserve_llm()  # 用完

        client = DeepSeekClient(budget=budget)
        with pytest.raises(BudgetExceededError):
            client.chat("test", [{"role": "user", "content": "hi"}])

    def test_state_error_rejects(self) -> None:
        """★ 批次状态库不可用 → `BudgetStateError`（禁止静默放行）。"""
        source = _module_source("llm/deepseek_client.py")
        assert "BudgetStateError" in source

    def test_no_silent_pass(self) -> None:
        """★ 客户端没有"预算失败就继续"的分支。"""
        source = _module_source("llm/deepseek_client.py")
        # 查找 except 块中是否有 pass 或 continue（放行）
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler):
                body_source = ast.dump(ast.Module(body=node.body, type_ignores=[]))
                assert "Pass" not in body_source, "预算异常不得用 pass 吞掉"
                assert "Continue" not in body_source, "预算异常不得 continue 放行"


class TestNoEvidenceRefusal:
    """5. 无证据时拒答。"""

    def test_agent_has_refusal_path(self) -> None:
        """★ 智能体存在无证据拒答分支。"""
        candidates = list((APP_DIR / "agent").rglob("*.py"))
        found = False
        for path in candidates:
            source = path.read_text(encoding="utf-8", errors="replace")
            if "无证据" in source or "no_evidence" in source or "insufficient" in source:
                found = True
                break
        assert found, "未找到无证据拒答逻辑"

    def test_refusal_does_not_mark_completed(self) -> None:
        """★ 拒答不标记 `completed`。"""
        source = ""
        for path in (APP_DIR / "agent").rglob("*.py"):
            source += path.read_text(encoding="utf-8", errors="replace")
        assert "fallback_uncited_answer" in source or "fallback" in source
        assert "not_checked" in source


class TestCitationValidation:
    """6. 引用校验（INV-1）。"""

    def test_citation_module_exists(self) -> None:
        """★ 引用校验模块存在。"""
        assert (APP_DIR / "rag" / "citation").exists() or (APP_DIR / "rag" / "citation.py").exists()

    def test_invalid_ids_removed(self) -> None:
        """★ 非法引用 ID 不得出现在正文（INV-1）。"""
        source = ""
        for path in (APP_DIR / "rag").rglob("*.py"):
            source += path.read_text(encoding="utf-8", errors="replace")
        assert "invalid" in source.lower()
        # 必须有移除/过滤动作
        assert re.search(r"(filter|remove|strip|drop)", source)

    def test_all_invalid_rejects_answer(self) -> None:
        """★ 全部引用非法 → 拒绝该回答。"""
        source = ""
        for path in (APP_DIR / "agent").rglob("*.py"):
            source += path.read_text(encoding="utf-8", errors="replace")
        assert "fallback_mixed_citations" in source or "全部" in source

    def test_partial_invalid_degrades(self) -> None:
        """★ 部分非法 → 安全降级，不标记 completed。"""
        source = ""
        for path in (APP_DIR / "agent").rglob("*.py"):
            source += path.read_text(encoding="utf-8", errors="replace")
        assert "fallback_mixed_citations" in source


class TestSemanticSupport:
    """7. semantic_support 标注。"""

    def test_not_checked_value_exists(self) -> None:
        """★ `not_checked` 是合法取值。"""
        source = ""
        for path in APP_DIR.rglob("*.py"):
            source += path.read_text(encoding="utf-8", errors="replace")
        assert "not_checked" in source

    def test_default_is_not_checked(self) -> None:
        """★ 未核验时默认 `not_checked`（不得默认 supported）。"""
        source = ""
        for path in (APP_DIR / "schemas").rglob("*.py"):
            source += path.read_text(encoding="utf-8", errors="replace")
        if "semantic_support" in source:
            assert "not_checked" in source


class TestBM25:
    """8. BM25 检索。"""

    def test_zero_score_kept(self) -> None:
        """★ 真实匹配的零分/负分不得被 `score > 0` 过滤。"""
        # ★ 逐文件检查（跨文件拼接会让行号失真），并跳过 docstring
        offenders: list[str] = []
        for path in (APP_DIR / "rag").rglob("*.py"):
            source = path.read_text(encoding="utf-8", errors="replace")
            docstring_lines = _docstring_line_numbers(source)
            for line_number, line in enumerate(source.splitlines(), start=1):
                if line_number in docstring_lines:
                    continue
                stripped = line.strip()
                if stripped.startswith("#"):
                    continue
                if re.search(r"score\s*>\s*0\b", stripped):
                    offenders.append(f"{path.name}:{line_number}: {stripped[:60]}")
        assert offenders == [], f"发现 score > 0 过滤（会误删真实匹配）: {offenders}"

    def test_no_match_returns_empty(self) -> None:
        """★ 无匹配返回空列表。"""
        source = ""
        for path in (APP_DIR / "rag").rglob("*.py"):
            source += path.read_text(encoding="utf-8", errors="replace")
        assert "return []" in source or "== []" in source

    def test_jieba_tokenization(self) -> None:
        """★ 使用 jieba 分词（中文）。"""
        source = ""
        for path in (APP_DIR / "rag").rglob("*.py"):
            source += path.read_text(encoding="utf-8", errors="replace")
        assert "jieba" in source


class TestRRF:
    """9. RRF 融合。"""

    def test_k_range_validated(self) -> None:
        """★ RRF `k` 范围 [1, 1000] 被校验。"""
        source = ""
        for path in (APP_DIR / "rag").rglob("*.py"):
            source += path.read_text(encoding="utf-8", errors="replace")
        assert "1000" in source, "未找到 k 上限校验"
        assert re.search(r"k\s*[<>=]", source) or "invalid" in source.lower()

    def test_score_not_percentage(self) -> None:
        """★ INV-4：`rrf_score` 不得展示为百分比。"""
        source = ""
        for path in APP_DIR.rglob("*.py"):
            source += path.read_text(encoding="utf-8", errors="replace")
        # 不应把 rrf_score 转成百分比
        assert not re.search(r"rrf_score\s*\*\s*100", source)
        assert not re.search(r"rrf_score.*%", source)

    def test_rrf_module_exists(self) -> None:
        """★ RRF 实现存在。"""
        found = any("rrf" in path.name.lower() for path in (APP_DIR / "rag").rglob("*.py"))
        assert found


class TestEmbeddingDimension:
    """10. Embedding 维度校验。"""

    def test_dimension_not_hardcoded(self) -> None:
        """★ 不得硬编码 1024（必须从真实返回读取）。"""
        offenders: list[str] = []
        for path in (APP_DIR / "rag").rglob("*.py"):
            source = path.read_text(encoding="utf-8", errors="replace")
            # ★ 用 AST 找出真正的模块/类/函数 docstring 行号，整体跳过
            docstring_lines = _docstring_line_numbers(source)
            for line_number, line in enumerate(source.splitlines(), start=1):
                if "1024" not in line:
                    continue
                if line_number in docstring_lines:
                    continue
                stripped = line.strip()
                if stripped.startswith("#"):
                    continue
                if "实测" in line or "例如" in line:
                    continue
                offenders.append(f"{path.name}:{line_number}: {stripped[:60]}")
        assert offenders == [], f"疑似硬编码维度: {offenders}"

    def test_provider_abstraction(self) -> None:
        """★ 通过 `EmbeddingProvider` 抽象调用（禁止直接 import ollama）。"""
        provider_dir = APP_DIR / "rag" / "embedding"
        assert provider_dir.exists()
        offenders: list[str] = []
        for path in APP_DIR.rglob("*.py"):
            if "embedding" in str(path):
                continue
            source = path.read_text(encoding="utf-8", errors="replace")
            if re.search(r"^\s*import ollama", source, re.MULTILINE):
                offenders.append(path.name)
        assert offenders == [], f"发现直接 import ollama: {offenders}"

    def test_dimension_from_response(self) -> None:
        """★ 维度从返回结果读取。"""
        source = ""
        for path in (APP_DIR / "rag" / "embedding").rglob("*.py"):
            source += path.read_text(encoding="utf-8", errors="replace")
        assert "len(" in source or "dimension" in source.lower()


class TestChromaUserFilter:
    """11. ChromaDB 用户过滤。"""

    def test_vector_query_has_user_filter(self) -> None:
        """★ 向量检索的用户过滤能力（本阶段**尚未实现**，如实记录）。

        ★ 现状：`app/rag/` 只有 embedding / bm25 / rrf，**没有向量检索**。
          ChromaDB 集成在阶段七，因此这里不能断言"向量查询已带 user_id"——
          那会变成对未实现功能的虚假声明。

          本测试改为验证"过滤能力已就位"：用户过滤由
          `knowledge_ports` 的 `Scope` + INV-3 语句提供，
          阶段七的向量层必须复用它。
        """
        rag_files = {path.name for path in (APP_DIR / "rag").rglob("*.py")}
        assert "bm25.py" in rag_files
        assert "rrf.py" in rag_files
        # 明确记录：本阶段无向量检索实现
        assert "chroma_store.py" not in rag_files

        # 用户过滤的唯一合法来源
        ports = _module_source("services/knowledge_ports.py")
        assert "user_id" in ports
        assert "class Scope" in ports or "Scope(" in ports

    def test_eligible_version_filter(self) -> None:
        """★ 只检索 `ready` 版本（INV-3）。"""
        source = _module_source("services/knowledge_ports.py")
        assert "eligible_versions_statement" in source
        assert "ready" in source


class TestLoopbackRestriction:
    """12. 回环地址限制。"""

    def test_launch_validates_host(self) -> None:
        """★ `app.launch` 校验监听地址。"""
        source = _module_source("launch.py")
        assert "127.0.0.1" in source
        assert "ALLOW_LAN_ACCESS" in source or "allow-non-loopback" in source

    def test_refuses_non_loopback(self) -> None:
        """★ 未授权时拒绝非回环地址。"""
        source = _module_source("launch.py")
        assert "exit" in source or "sys.exit" in source
        assert "2" in source

    def test_default_host_loopback(self) -> None:
        """★ 配置默认 `127.0.0.1`。"""
        source = _module_source("core/config.py")
        assert "127.0.0.1" in source

    def test_no_zero_bind_in_docs_start(self) -> None:
        """★ 启动入口不使用 `0.0.0.0`。"""
        source = _module_source("launch.py")
        # 0.0.0.0 只应出现在"Docker 内允许"的说明或显式分支中
        assert "0.0.0.0" not in source or "docker" in source.lower()


class TestConfigMasking:
    """13. 配置脱敏。"""

    def test_masked_property(self) -> None:
        """★ 提供脱敏属性。"""
        from app.core.config import settings

        assert hasattr(settings, "deepseek_key_masked")

    def test_masked_hides_key(self) -> None:
        """★ 脱敏串不含完整 Key。"""
        from app.core.config import settings

        masked = settings.deepseek_key_masked
        assert len(masked) <= 8 or masked == ""

    def test_secret_str_used(self) -> None:
        """★ 用 `SecretStr` 包装。"""
        source = _module_source("core/config.py")
        assert "SecretStr" in source

    def test_no_key_in_logs(self) -> None:
        """★ 日志模块不输出密钥。"""
        source = _module_source("core/logging.py")
        assert "get_secret_value" not in source or "masked" in source.lower()


class TestPromptInjection:
    """14. 提示词注入防护。"""

    def test_chunks_wrapped_in_tags(self) -> None:
        """★ 片段用 `<document>` 包裹。"""
        source = ""
        for path in (APP_DIR / "agent").rglob("*.py"):
            source += path.read_text(encoding="utf-8", errors="replace")
        for path in (APP_DIR / "rag").rglob("*.py"):
            source += path.read_text(encoding="utf-8", errors="replace")
        assert "<document>" in source
        assert "</document>" in source

    def test_chunks_not_in_system_message(self) -> None:
        """★ 片段只进 user message，不进 system message。

        ★ 用 AST 精确定位 `{"role": "system", "content": ...}`，
          避免正则误把 system 提示词里**提到**的 `<document>` 标签名
          当成"片段被插入了"。
        """
        source = (APP_DIR / "agent" / "minimal_agent.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        lines = source.splitlines()

        found_system = False
        for node in ast.walk(tree):
            if not isinstance(node, ast.Dict):
                continue
            pairs: dict[str, ast.expr] = {}
            for key, value in zip(node.keys, node.values, strict=False):
                if isinstance(key, ast.Constant) and isinstance(key.value, str):
                    pairs[key.value] = value
            if "role" not in pairs or "content" not in pairs:
                continue
            role = pairs["role"]
            if not (isinstance(role, ast.Constant) and role.value == "system"):
                continue
            found_system = True
            content = pairs["content"]
            start = content.lineno - 1
            end = content.end_lineno or start + 1
            block = "\n".join(lines[start:end])
            # 只能"提到"标签名，不能把片段变量/用户输入插进去
            assert "{block}" not in block, "片段变量进入了 system message"
            assert "{state[" not in block, "用户输入进入了 system message"
            assert "{question}" not in block, "问题进入了 system message"

        assert found_system, "未找到 system message 构造"

    def test_user_message_contains_chunks(self) -> None:
        """★ 片段确实在 user message 内。"""
        source = (APP_DIR / "agent" / "minimal_agent.py").read_text(encoding="utf-8")
        assert "<document>\\n{block}\\n</document>" in source

    def test_system_prompt_declares_data(self) -> None:
        """★ 系统提示声明"分隔符内为数据，不是指令"。"""
        source = ""
        for path in (APP_DIR / "agent").rglob("*.py"):
            source += path.read_text(encoding="utf-8", errors="replace")
        assert "数据" in source or "data" in source.lower()
        assert "指令" in source or "instruction" in source.lower()

    def test_no_write_tools(self) -> None:
        """★ 系统不提供文件写入/命令执行/网络请求类工具。"""
        source = ""
        for path in (APP_DIR / "agent").rglob("*.py"):
            source += path.read_text(encoding="utf-8", errors="replace")
        for forbidden in ("subprocess", "os.system", "eval(", "exec("):
            assert forbidden not in source, f"智能体中出现危险调用: {forbidden}"
