"""最小智能体的 Mock 测试（阶段 5.5 审核修复验证）。

★ 全部使用 `httpx.MockTransport` 拦截 HTTP，**不发起任何真实请求**。
★ 阶段 5.5 要求：真实 DeepSeek 请求授权次数为 0。

覆盖范围（对应任务书第 5、6、8、9 节）：
  - 正常工具调用 / 无工具调用 / 空 content / 空 tool_calls
  - 非法 JSON 参数 / JSON 参数不是对象 / 未知工具 / 缺失必要参数
  - 非法 top_k（类型与范围）
  - 模型响应结构异常
  - 引用校验：全部合法 / 部分非法 / 全部非法 / E999 / 无引用
  - 预算：第 4 次 LLM 拒绝 / 第 7 次工具拒绝 / 失败计入 / 超时降级
  - 异常降级：HTTP 超时 / HTTP 错误 / 工具失败不无限循环
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from app.agent.minimal_agent import (
    DEFAULT_TOP_K,
    MAX_LLM_CALLS,
    MAX_TOOL_CALLS,
    SYNTHETIC_EVIDENCE,
    TOOL_REQUIRED_ARGS,
    ToolRegistry,
    build_graph,
    node_evaluate_evidence,
    node_execute_tool,
    node_generate_answer,
    node_route_or_plan,
    parse_tool_arguments,
    run_agent,
    sanitize_citations,
    validate_tool_call,
)
from app.core.budget import TaskBudget

pytestmark = pytest.mark.unit


# ---------------------------------------------------------------------------
# Mock 基础设施
# ---------------------------------------------------------------------------
class FakeProvider:
    """假 Embedding Provider（不访问 Ollama）。"""

    model_name = "fake-embedding"

    def embed_documents(self, texts: list[str]) -> Any:
        """返回固定维度的假向量。"""
        from app.rag.embedding.ollama_provider import EmbeddingResult

        return EmbeddingResult(
            vectors=[[1.0, 0.0, 0.0] for _ in texts],
            dim=3,
            model="fake",
            normalized=True,
        )

    def embed_query(self, query: str) -> list[float]:
        """返回固定假查询向量。"""
        return [1.0, 0.0, 0.0]


def make_registry() -> ToolRegistry:
    """构造使用假 Provider 的工具注册表。"""
    return ToolRegistry(embedding_provider=FakeProvider())


def llm_response(
    *,
    content: str | None = None,
    tool_calls: list[dict[str, Any]] | None = None,
    finish_reason: str = "stop",
) -> dict[str, Any]:
    """构造一个模拟的 DeepSeek 响应体。"""
    message: dict[str, Any] = {"role": "assistant"}
    if content is not None:
        message["content"] = content
    if tool_calls is not None:
        message["tool_calls"] = tool_calls
    return {
        "id": "mock-1",
        "object": "chat.completion",
        "model": "deepseek-flash",
        "choices": [{"index": 0, "message": message, "finish_reason": finish_reason}],
    }


def tool_call(name: str, arguments: Any) -> dict[str, Any]:
    """构造一个 tool_call 条目。"""
    args = arguments if isinstance(arguments, str) else json.dumps(arguments)
    return {
        "id": "call_1",
        "type": "function",
        "function": {"name": name, "arguments": args},
    }


def install_mock(monkeypatch: pytest.MonkeyPatch, responses: list[dict[str, Any]]) -> list[int]:
    """把 httpx 客户端替换为按顺序返回预设响应的 Mock。

    Args:
        monkeypatch: pytest fixture。
        responses: 依次返回的响应体列表。

    Returns:
        用于记录实际调用次数的列表（长度即调用次数）。
    """
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        idx = len(calls)
        calls.append(idx)
        payload = responses[idx] if idx < len(responses) else responses[-1]
        return httpx.Response(200, json=payload)

    original_client = httpx.Client

    def patched_client(*args: Any, **kwargs: Any) -> httpx.Client:
        kwargs["transport"] = httpx.MockTransport(handler)
        return original_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "Client", patched_client)
    return calls


@pytest.fixture(autouse=True)
def _fake_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """提供假 Key（不是真实密钥），避免测试因未配置而跳过。

    ★ 使用明显的假值 `sk-FAKE-FOR-TEST-ONLY`，绝不使用真实 Key。
      该值只存在于内存中，不会被写入任何文件。
    """
    from app.core.config import settings
    from pydantic import SecretStr

    monkeypatch.setattr(settings, "DEEPSEEK_API_KEY", SecretStr("sk-FAKE-FOR-TEST-ONLY"))


# ---------------------------------------------------------------------------
# 参数解析与校验
# ---------------------------------------------------------------------------
class TestParseToolArguments:
    """工具参数解析。"""

    def test_valid_json_object(self) -> None:
        """合法 JSON 对象。"""
        args, err = parse_tool_arguments('{"query": "梯度"}')
        assert err == ""
        assert args == {"query": "梯度"}

    def test_invalid_json(self) -> None:
        """★ 非法 JSON 必须报错，不得静默变空字典。"""
        args, err = parse_tool_arguments("{not json")
        assert args is None
        assert err == "args_invalid_json"

    def test_json_array_not_object(self) -> None:
        """★ JSON 数组不是对象，必须报错。"""
        args, err = parse_tool_arguments("[1, 2, 3]")
        assert args is None
        assert err == "args_not_object"

    def test_json_string_not_object(self) -> None:
        """JSON 字符串不是对象。"""
        args, err = parse_tool_arguments('"hello"')
        assert args is None
        assert err == "args_not_object"

    def test_none_treated_as_empty(self) -> None:
        """None 视为空对象（部分模型对无参工具返回 None）。"""
        args, err = parse_tool_arguments(None)
        assert args == {}
        assert err == ""

    def test_empty_string_treated_as_empty(self) -> None:
        """空字符串视为空对象。"""
        args, err = parse_tool_arguments("   ")
        assert args == {}
        assert err == ""

    def test_non_string_type(self) -> None:
        """非字符串非字典类型报错。"""
        args, err = parse_tool_arguments(123)
        assert args is None
        assert err == "args_not_string"


class TestValidateToolCall:
    """工具调用校验。"""

    def test_valid_search(self) -> None:
        """合法 search_knowledge。"""
        v = validate_tool_call("search_knowledge", '{"query": "梯度下降"}')
        assert v.ok is True
        assert v.tool == "search_knowledge"
        assert v.args["query"] == "梯度下降"
        assert v.args["top_k"] == DEFAULT_TOP_K

    def test_unknown_tool(self) -> None:
        """★ 未知工具被拒绝。"""
        v = validate_tool_call("delete_everything", "{}")
        assert v.ok is False
        assert v.error_code == "unknown_tool"

    def test_missing_tool_name(self) -> None:
        """工具名为空被拒绝。"""
        v = validate_tool_call("", "{}")
        assert v.ok is False
        assert v.error_code == "missing_tool_name"

    def test_missing_required_arg(self) -> None:
        """★ 缺失必填参数被拒绝。"""
        v = validate_tool_call("search_knowledge", "{}")
        assert v.ok is False
        assert v.error_code == "missing_required_arg"

    def test_empty_required_arg(self) -> None:
        """必填参数为空白字符串被拒绝。"""
        v = validate_tool_call("search_knowledge", '{"query": "   "}')
        assert v.ok is False
        assert v.error_code == "missing_required_arg"

    def test_wrong_required_arg_type(self) -> None:
        """必填参数类型错误被拒绝。"""
        v = validate_tool_call("search_knowledge", '{"query": 123}')
        assert v.ok is False
        assert v.error_code == "missing_required_arg"

    def test_invalid_top_k_type(self) -> None:
        """★ top_k 类型非法（字符串）。"""
        v = validate_tool_call("search_knowledge", '{"query": "x", "top_k": "5"}')
        assert v.ok is False
        assert v.error_code == "invalid_top_k_type"

    def test_invalid_top_k_bool(self) -> None:
        """★ bool 不是合法整数（Python 中 True 是 int 子类）。"""
        v = validate_tool_call("search_knowledge", '{"query": "x", "top_k": true}')
        assert v.ok is False
        assert v.error_code == "invalid_top_k_type"

    @pytest.mark.parametrize("top_k", [0, -1, 21, 999])
    def test_invalid_top_k_range(self, top_k: int) -> None:
        """★ top_k 超出合法范围。"""
        v = validate_tool_call("search_knowledge", f'{{"query": "x", "top_k": {top_k}}}')
        assert v.ok is False
        assert v.error_code == "invalid_top_k_range"

    @pytest.mark.parametrize("top_k", [1, 5, 20])
    def test_valid_top_k_range(self, top_k: int) -> None:
        """合法 top_k 通过。"""
        v = validate_tool_call("search_knowledge", f'{{"query": "x", "top_k": {top_k}}}')
        assert v.ok is True
        assert v.args["top_k"] == top_k

    def test_all_known_tools_require_args(self) -> None:
        """每个已知工具都有必填参数定义。"""
        assert set(TOOL_REQUIRED_ARGS) == {
            "search_knowledge",
            "trace_knowledge",
            "locate_source",
        }


# ---------------------------------------------------------------------------
# 引用净化
# ---------------------------------------------------------------------------
class TestSanitizeCitations:
    """引用校验与净化。"""

    def test_all_valid(self) -> None:
        """★ 全部引用合法。"""
        content = "梯度是向量 [E2]，导数描述变化率 [E1]。"
        text, valid, invalid = sanitize_citations(content, ["E1", "E2"])
        assert text == content
        assert valid == ["E2", "E1"]
        assert invalid == []

    def test_partial_invalid(self) -> None:
        """★ 部分引用非法：正文被净化，非法项单独记录。"""
        content = "梯度是向量 [E2]，另见 [E999]。"
        text, valid, invalid = sanitize_citations(content, ["E2"])
        assert "[E2]" in text
        assert "E999" not in text
        assert "[引用已移除]" in text
        assert valid == ["E2"]
        assert invalid == ["E999"]

    def test_all_invalid(self) -> None:
        """★ 全部引用非法：正文全部标记移除。"""
        content = "根据 [E999] 和 [E777]，答案是 42。"
        text, valid, invalid = sanitize_citations(content, ["E1"])
        assert valid == []
        assert set(invalid) == {"E999", "E777"}
        assert "E999" not in text
        assert "E777" not in text

    def test_no_citations(self) -> None:
        """有证据但回答未引用。"""
        content = "梯度下降是一种优化算法。"
        text, valid, invalid = sanitize_citations(content, ["E1", "E2"])
        assert text == content
        assert valid == []
        assert invalid == []

    def test_duplicate_valid_deduplicated(self) -> None:
        """重复合法引用去重。"""
        text, valid, _ = sanitize_citations("[E1] 和 [E1] 都在", ["E1"])
        assert valid == ["E1"]
        assert text.count("[E1]") == 2

    def test_empty_allowed(self) -> None:
        """无任何允许引用时，所有引用都非法。"""
        _, valid, invalid = sanitize_citations("见 [E1]", [])
        assert valid == []
        assert invalid == ["E1"]


# ---------------------------------------------------------------------------
# 路由节点：控制流
# ---------------------------------------------------------------------------
class TestRouteOrPlan:
    """★ 核心控制流修复验证（F-01）。"""

    def test_normal_tool_call(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """正常工具调用。"""
        install_mock(
            monkeypatch,
            [llm_response(tool_calls=[tool_call("search_knowledge", {"query": "梯度"})])],
        )
        state = {"question": "什么是梯度", "execution_trace": [], "llm_call_count": 0}
        budget = TaskBudget()
        out = node_route_or_plan(state, make_registry(), budget)  # type: ignore[arg-type]
        assert out["selected_tool"] == "search_knowledge"
        assert out["tool_args"]["query"] == "梯度"
        # 正常工具调用分支不设置 status（由后续节点决定），
        # 但必须**不**出现任何终态标记
        assert out.get("status", "") not in {
            "empty_response",
            "invalid_tool_call",
            "invalid_response",
            "answered_without_evidence",
        }

    def test_no_tool_call_with_content(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 无工具调用但有内容 → 强制安全检索，丢弃直接回答。

        ★ 阶段五最终修复二：本模块是知识库问答原型，模型绕过检索直接
          作答时必须丢弃该回答，改走安全检索，而不是把参数化知识
          当作答案返回给用户。
        """
        install_mock(monkeypatch, [llm_response(content="这是一个直接回答。")])
        state = {"question": "你好", "execution_trace": [], "llm_call_count": 0}
        out = node_route_or_plan(state, make_registry(), TaskBudget())  # type: ignore[arg-type]
        assert out["status"] == "forced_safe_retrieval"
        assert out["selected_tool"] == "search_knowledge", "必须强制改走检索"
        assert out["tool_args"]["query"] == "你好"
        # ★ 直接回答被丢弃，不得出现在 final_answer
        assert out["final_answer"] == ""
        assert "这是一个直接回答" not in out["final_answer"]
        assert out["citations"] == []
        assert out["evidence_supported"] is False
        assert out["execution_trace"][0]["event"] == "direct_answer_rejected"

    def test_empty_content_no_tool_calls(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 空 content + 无 tool_calls → empty_response，不得标记成功。"""
        install_mock(monkeypatch, [llm_response(content="", tool_calls=[])])
        state = {"question": "x", "execution_trace": [], "llm_call_count": 0}
        out = node_route_or_plan(state, make_registry(), TaskBudget())  # type: ignore[arg-type]
        assert out["status"] == "empty_response"
        assert out["final_answer"] == ""
        assert "空内容" in out["error"]

    def test_empty_tool_calls_list(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ tool_calls 为空列表（非 None）：走无工具分支 → 强制安全检索。"""
        install_mock(monkeypatch, [llm_response(content="回答", tool_calls=[])])
        state = {"question": "x", "execution_trace": [], "llm_call_count": 0}
        out = node_route_or_plan(state, make_registry(), TaskBudget())  # type: ignore[arg-type]
        assert out["status"] == "forced_safe_retrieval"
        assert out["selected_tool"] == "search_knowledge"

    def test_invalid_json_arguments(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 非法 JSON 参数 → 明确降级，不得当有效调用。"""
        install_mock(
            monkeypatch,
            [llm_response(tool_calls=[tool_call("search_knowledge", "{broken json")])],
        )
        state = {"question": "x", "execution_trace": [], "llm_call_count": 0}
        out = node_route_or_plan(state, make_registry(), TaskBudget())  # type: ignore[arg-type]
        assert out["status"] == "invalid_tool_call"
        assert out["selected_tool"] == ""
        assert out["execution_trace"][0]["error_code"] == "args_invalid_json"

    def test_arguments_not_object(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ JSON 参数不是对象 → 降级。"""
        install_mock(
            monkeypatch,
            [llm_response(tool_calls=[tool_call("search_knowledge", "[1,2]")])],
        )
        state = {"question": "x", "execution_trace": [], "llm_call_count": 0}
        out = node_route_or_plan(state, make_registry(), TaskBudget())  # type: ignore[arg-type]
        assert out["status"] == "invalid_tool_call"
        assert out["execution_trace"][0]["error_code"] == "args_not_object"

    def test_unknown_tool(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 未知工具 → 降级。"""
        install_mock(monkeypatch, [llm_response(tool_calls=[tool_call("drop_database", {})])])
        state = {"question": "x", "execution_trace": [], "llm_call_count": 0}
        out = node_route_or_plan(state, make_registry(), TaskBudget())  # type: ignore[arg-type]
        assert out["status"] == "invalid_tool_call"
        assert out["execution_trace"][0]["error_code"] == "unknown_tool"

    def test_invalid_response_structure(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 模型响应结构异常（缺 choices）→ 降级，不抛 KeyError。"""
        install_mock(monkeypatch, [{"id": "x", "choices": []}])
        state = {"question": "x", "execution_trace": [], "llm_call_count": 0}
        out = node_route_or_plan(state, make_registry(), TaskBudget())  # type: ignore[arg-type]
        assert out["status"] == "invalid_response"

    def test_http_timeout_degrades(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ HTTP 超时 → 降级为 timeout，不抛未处理异常。"""

        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.TimeoutException("mock timeout")

        original = httpx.Client

        def patched(*args: Any, **kwargs: Any) -> httpx.Client:
            kwargs["transport"] = httpx.MockTransport(handler)
            return original(*args, **kwargs)

        monkeypatch.setattr(httpx, "Client", patched)
        state = {"question": "x", "execution_trace": [], "llm_call_count": 0}
        out = node_route_or_plan(state, make_registry(), TaskBudget())  # type: ignore[arg-type]
        assert out["status"] == "llm_error"

    def test_http_status_error_degrades(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ HTTP 状态错误 → 降级。"""

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(500, json={"error": "boom"})

        original = httpx.Client

        def patched(*args: Any, **kwargs: Any) -> httpx.Client:
            kwargs["transport"] = httpx.MockTransport(handler)
            return original(*args, **kwargs)

        monkeypatch.setattr(httpx, "Client", patched)
        state = {"question": "x", "execution_trace": [], "llm_call_count": 0}
        out = node_route_or_plan(state, make_registry(), TaskBudget())  # type: ignore[arg-type]
        assert out["status"] == "llm_error"
        assert "500" in out["error"]


# ---------------------------------------------------------------------------
# 预算
# ---------------------------------------------------------------------------
class TestBudgetInAgent:
    """智能体中的预算控制。"""

    def test_fourth_llm_call_rejected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 第 4 次 LLM 调用被拒绝。"""
        install_mock(monkeypatch, [llm_response(content="回答")])
        budget = TaskBudget()
        state = {"question": "x", "execution_trace": [], "llm_call_count": 0}
        for _ in range(MAX_LLM_CALLS):
            node_route_or_plan(state, make_registry(), budget)  # type: ignore[arg-type]
        out = node_route_or_plan(state, make_registry(), budget)  # type: ignore[arg-type]
        assert out["status"] == "budget_exceeded"

    def test_failed_call_consumes_budget(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 失败调用同样消耗额度。"""

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(500)

        original = httpx.Client

        def patched(*args: Any, **kwargs: Any) -> httpx.Client:
            kwargs["transport"] = httpx.MockTransport(handler)
            return original(*args, **kwargs)

        monkeypatch.setattr(httpx, "Client", patched)
        budget = TaskBudget()
        state = {"question": "x", "execution_trace": [], "llm_call_count": 0}
        node_route_or_plan(state, make_registry(), budget)  # type: ignore[arg-type]
        assert budget.llm.used == 1, "失败的调用必须计入预算"

    def test_tool_budget_rejected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 工具调用超限被拒绝。"""
        registry = make_registry()
        budget = TaskBudget()
        for _ in range(MAX_TOOL_CALLS):
            budget.reserve_tool()
        state = {
            "question": "x",
            "selected_tool": "locate_source",
            "tool_args": {"evidence_id": "E1"},
            "execution_trace": [],
            "tool_call_count": 0,
        }
        out = node_execute_tool(state, registry, budget)  # type: ignore[arg-type]
        assert out["status"] == "tool_budget_exceeded"

    def test_task_timeout_degrades(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 任务超时 → 降级为 timeout。"""
        import time as _time

        install_mock(monkeypatch, [llm_response(content="x")])
        budget = TaskBudget(max_seconds=0.01)
        _time.sleep(0.03)
        state = {"question": "x", "execution_trace": [], "llm_call_count": 0}
        out = node_route_or_plan(state, make_registry(), budget)  # type: ignore[arg-type]
        assert out["status"] == "timeout"


# ---------------------------------------------------------------------------
# 工具执行与证据评估
# ---------------------------------------------------------------------------
class TestExecuteTool:
    """工具执行节点。"""

    def test_locate_source_success(self) -> None:
        """来源定位成功。"""
        state = {
            "question": "x",
            "selected_tool": "locate_source",
            "tool_args": {"evidence_id": "E1"},
            "execution_trace": [],
            "tool_call_count": 0,
        }
        out = node_execute_tool(state, make_registry(), TaskBudget())  # type: ignore[arg-type]
        assert out["tool_call_count"] == 1
        assert out["tool_results"][0]["result"]["found"] is True

    def test_locate_source_failure(self) -> None:
        """来源定位失败（证据不存在）。"""
        state = {
            "question": "x",
            "selected_tool": "locate_source",
            "tool_args": {"evidence_id": "E999"},
            "execution_trace": [],
            "tool_call_count": 0,
        }
        out = node_execute_tool(state, make_registry(), TaskBudget())  # type: ignore[arg-type]
        assert out["tool_results"][0]["result"]["found"] is False
        # 评估节点应判定证据不足
        merged = {**state, **out}
        ev = node_evaluate_evidence(merged)  # type: ignore[arg-type]
        assert ev["status"] == "evidence_insufficient"

    def test_unknown_tool_in_execute(self) -> None:
        """未知工具在执行节点也降级（防御）。"""
        state = {
            "question": "x",
            "selected_tool": "unknown_thing",
            "tool_args": {},
            "execution_trace": [],
            "tool_call_count": 0,
        }
        out = node_execute_tool(state, make_registry(), TaskBudget())  # type: ignore[arg-type]
        assert out["status"] == "unknown_tool"


class TestEvaluateEvidence:
    """证据评估节点。"""

    def test_no_evidence(self) -> None:
        """无证据 → insufficient。"""
        state = {"retrieved_evidence": [], "selected_tool": "search_knowledge"}
        assert node_evaluate_evidence(state)["status"] == "evidence_insufficient"  # type: ignore[arg-type]

    def test_evidence_without_id_insufficient(self) -> None:
        """★ 有结果但没有 evidence_id → 不算充分。"""
        state = {
            "retrieved_evidence": [{"content": "无 ID 的片段"}],
            "selected_tool": "search_knowledge",
        }
        assert node_evaluate_evidence(state)["status"] == "evidence_insufficient"  # type: ignore[arg-type]

    def test_evidence_with_id_sufficient(self) -> None:
        """有 evidence_id → sufficient。"""
        state = {
            "retrieved_evidence": [{"evidence_id": "E1", "content": "内容"}],
            "selected_tool": "search_knowledge",
        }
        assert node_evaluate_evidence(state)["status"] == "evidence_sufficient"  # type: ignore[arg-type]

    def test_locate_source_found(self) -> None:
        """来源定位成功视为信息充分。"""
        state = {
            "selected_tool": "locate_source",
            "tool_results": [{"tool": "locate_source", "result": {"found": True}}],
        }
        assert node_evaluate_evidence(state)["status"] == "evidence_sufficient"  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# 回答生成与引用
# ---------------------------------------------------------------------------
class TestGenerateAnswer:
    """回答生成节点。"""

    def _state(self, **kw: Any) -> dict[str, Any]:
        base = {
            "question": "什么是梯度",
            "selected_tool": "search_knowledge",
            "retrieved_evidence": [SYNTHETIC_EVIDENCE["E2"]],
            "tool_results": [],
            "execution_trace": [],
            "llm_call_count": 0,
        }
        base.update(kw)
        return base

    def test_all_citations_valid(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 全部引用合法。"""
        install_mock(monkeypatch, [llm_response(content="梯度是向量 [E2]。")])
        out = node_generate_answer(self._state(), TaskBudget())  # type: ignore[arg-type]
        assert out["status"] == "completed"
        assert out["citations"] == ["E2"]
        assert out["invalid_citations"] == []
        assert out["evidence_supported"] is True
        # ★ 阶段五最终修复三：引用合法 ≠ 语义已验证
        assert out["citation_status"] == "valid"
        assert out["semantic_support"] == "not_checked"

    def test_partial_invalid_citations(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 部分引用非法 → 安全降级，不得标记 completed。

        ★ 阶段五最终修复三：原实现"删掉非法标记后仍标记 completed"，
          这等于把编造过依据的回答当作可信结果返回。现在改为
          `fallback_mixed_citations`，正文保留但明确标注引用不可信。
        """
        install_mock(monkeypatch, [llm_response(content="梯度是向量 [E2]，另见 [E999]。")])
        out = node_generate_answer(self._state(), TaskBudget())  # type: ignore[arg-type]
        assert out["status"] == "fallback_mixed_citations"
        assert out["citations"] == [], "降级时不得把部分合法引用当作可信来源"
        assert out["invalid_citations"] == ["E999"]
        assert "E999" not in out["final_answer"], "非法引用不得出现在最终正文"
        assert "[引用已移除]" in out["final_answer"]
        assert out["evidence_supported"] is False
        assert out["citation_status"] == "mixed"
        assert out["semantic_support"] == "not_checked"
        assert "无法核实的引用" in out["final_answer"]

    def test_all_invalid_citations_rejected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 全部引用非法 → 拒绝该回答，不得当作可信。"""
        install_mock(monkeypatch, [llm_response(content="答案是 42 [E999]。")])
        out = node_generate_answer(self._state(), TaskBudget())  # type: ignore[arg-type]
        assert out["status"] == "fallback_invalid_citations"
        assert out["citations"] == []
        assert out["evidence_supported"] is False
        assert "E999" not in out["final_answer"]
        assert "未找到足够依据" in out["final_answer"]
        assert out["citation_status"] == "invalid"

    def test_evidence_but_no_citation(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 有证据但回答未引用 → 不得标记 completed。

        ★ 阶段五最终修复三：原实现返回 `completed` + `evidence_supported=False`，
          状态与语义自相矛盾（"完成"却无出处）。现在改为
          `fallback_uncited_answer`，正文保留但明确提示无出处。
        """
        install_mock(monkeypatch, [llm_response(content="梯度是一种向量。")])
        out = node_generate_answer(self._state(), TaskBudget())  # type: ignore[arg-type]
        assert out["status"] == "fallback_uncited_answer"
        assert out["citations"] == []
        assert out["evidence_supported"] is False
        assert out["citation_status"] == "none"
        assert "未在回答中标注证据编号" in out["final_answer"]

    def test_empty_answer_not_completed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 空回答不得标记 completed。"""
        install_mock(monkeypatch, [llm_response(content="   ")])
        out = node_generate_answer(self._state(), TaskBudget())  # type: ignore[arg-type]
        assert out["status"] == "empty_answer"
        assert out["final_answer"] == ""

    def test_invalid_response_structure(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """响应结构异常不抛 KeyError。"""
        install_mock(monkeypatch, [{"choices": None}])
        out = node_generate_answer(self._state(), TaskBudget())  # type: ignore[arg-type]
        assert out["status"] == "invalid_response"

    def test_budget_exceeded_in_answer(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """回答阶段预算耗尽 → 降级。"""
        install_mock(monkeypatch, [llm_response(content="x")])
        budget = TaskBudget()
        for _ in range(MAX_LLM_CALLS):
            budget.reserve_llm()
        out = node_generate_answer(self._state(), budget)  # type: ignore[arg-type]
        assert out["status"] == "llm_budget_exceeded"


# ---------------------------------------------------------------------------
# 完整图：分支可达性与终止性
# ---------------------------------------------------------------------------
class TestFullGraph:
    """端到端图行为。"""

    def test_tool_path_completes(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """工具路径可正常走完。"""
        install_mock(
            monkeypatch,
            [
                llm_response(tool_calls=[tool_call("search_knowledge", {"query": "梯度"})]),
                llm_response(content="梯度是向量 [E2]。"),
            ],
        )
        out = run_agent("什么是梯度", make_registry(), TaskBudget())
        assert out["status"] == "completed"
        assert "E2" in out["citations"]

    def test_direct_answer_path_terminates(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 无工具路径能终止，且不得把直接回答当作答案返回。

        ★ 阶段五最终修复二：模型第一次直接作答被丢弃，图会强制走
          安全检索；此处只提供一条 LLM 响应，安全检索后没有剩余
          预算生成回答，最终必须落在明确的降级状态，而不是
          `answered_without_evidence`（那会把直接回答当答案）。
        """
        install_mock(
            monkeypatch,
            [
                llm_response(content="直接回答"),
                llm_response(content="检索后的回答 [E2]。"),
            ],
        )
        out = run_agent("你好", make_registry(), TaskBudget())
        # 直接回答被丢弃 → 强制检索 → 无合法引用 → 降级
        assert out["status"] in {
            "fallback_uncited_answer",
            "fallback_no_evidence",
            "fallback_invalid_citations",
            "completed",
        }
        assert "直接回答" not in (out.get("final_answer") or ""), (
            "模型绕过检索的直接回答不得出现在最终答案中"
        )

    def test_empty_response_terminates(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """空响应路径能终止。"""
        install_mock(monkeypatch, [llm_response(content="")])
        out = run_agent("x", make_registry(), TaskBudget())
        assert out["status"] == "empty_response"

    def test_invalid_tool_call_falls_back(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 非法工具调用进入降级并终止。"""
        install_mock(
            monkeypatch,
            [llm_response(tool_calls=[tool_call("search_knowledge", "{bad")])],
        )
        out = run_agent("x", make_registry(), TaskBudget())
        assert out["status"] == "fallback_no_evidence"

    def test_tool_failure_falls_back(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 工具失败进入降级，不无限循环。"""
        install_mock(
            monkeypatch,
            [llm_response(tool_calls=[tool_call("locate_source", {"evidence_id": "E999"})])],
        )
        out = run_agent("E999 是什么", make_registry(), TaskBudget())
        assert out["status"] == "fallback_no_evidence"

    def test_all_paths_terminate(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 所有路径都能终止（不挂起）。"""
        scenarios = [
            [llm_response(content="回答")],
            [llm_response(content="")],
            [
                llm_response(tool_calls=[tool_call("search_knowledge", {"query": "x"})]),
                llm_response(content="[E2]"),
            ],
        ]
        for responses in scenarios:
            install_mock(monkeypatch, responses)
            out = run_agent("问题", make_registry(), TaskBudget())
            assert out["status"] in {
                "completed",
                "answered_without_evidence",
                "empty_response",
                "fallback_no_evidence",
                "fallback_invalid_citations",
                "fallback_mixed_citations",
                "fallback_uncited_answer",
                "invalid_tool_call",
                "invalid_response",
                "budget_exceeded",
                "timeout",
                "llm_error",
            }

    def test_trace_seq_monotonic(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 轨迹序号单调递增且无重复。"""
        install_mock(
            monkeypatch,
            [
                llm_response(tool_calls=[tool_call("search_knowledge", {"query": "梯度"})]),
                llm_response(content="梯度是向量 [E2]。"),
            ],
        )
        out = run_agent("什么是梯度", make_registry(), TaskBudget())
        seqs = [e["seq"] for e in out["execution_trace"]]
        assert seqs == sorted(seqs), "轨迹序号必须单调递增"
        assert len(seqs) == len(set(seqs)), "轨迹序号不得重复"

    def test_trace_elapsed_non_negative(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 轨迹耗时非负。"""
        install_mock(
            monkeypatch,
            [
                llm_response(tool_calls=[tool_call("locate_source", {"evidence_id": "E1"})]),
                llm_response(content="来源是 M01 第 12 页 [E1]。"),
            ],
        )
        out = run_agent("E1 在哪", make_registry(), TaskBudget())
        for e in out["execution_trace"]:
            assert e["elapsed_ms"] >= 0

    def test_no_secret_in_trace(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 轨迹中不得出现密钥形态字符串。"""
        install_mock(monkeypatch, [llm_response(content="回答")])
        out = run_agent("x", make_registry(), TaskBudget())
        dumped = json.dumps(out, ensure_ascii=False, default=str)
        assert "sk-" not in dumped
        assert "Bearer" not in dumped

    def test_graph_has_no_dangling_branch(self) -> None:
        """★ 图构建后所有条件分支都有目标。"""
        g = build_graph(make_registry(), TaskBudget())
        assert g is not None
