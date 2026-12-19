"""阶段五最终修复二与修复三的专项验证。

★ 修复二：禁止知识库问答绕过检索
   - 模型未调用工具时，必须改走安全检索，不得直接返回参数化知识
   - 直接回答必须被丢弃，不进入 final_answer
   - 安全检索后仍无证据 → 明确降级
   - 保留任务预算与异常终止机制
   - 不新增复杂意图分类系统

★ 修复三：引用状态语义
   - 引用 ID 合法 ≠ 内容受证据支持
   - 区分引用合法性 / 证据存在性 / 语义支持
   - 未做语义核验时不得标记为已核验
   - 含非法引用的知识回答必须安全降级
   - 公共 API 契约兼容

★ 全部使用 MockTransport，不发起任何真实请求。
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from app.agent.minimal_agent import (
    CITATION_STATUS_INVALID,
    CITATION_STATUS_MIXED,
    CITATION_STATUS_NONE,
    CITATION_STATUS_VALID,
    SAFE_RETRIEVAL_TOOL,
    SUPPORT_STATUS_NOT_CHECKED,
    SYNTHETIC_EVIDENCE,
    ToolRegistry,
    classify_citation_status,
    decide_answer_trust,
    node_generate_answer,
    node_route_or_plan,
    run_agent,
    sanitize_citations,
)
from app.core.budget import TaskBudget
from app.rag.embedding.ollama_provider import EmbeddingResult

pytestmark = pytest.mark.unit


# ---------------------------------------------------------------------------
# 辅助
# ---------------------------------------------------------------------------


class FakeProvider:
    """假 Embedding Provider（不访问 Ollama）。"""

    model_name = "fake-embedding"

    def embed_documents(self, texts: list[str]) -> Any:
        """返回固定维度假向量。"""
        return EmbeddingResult(
            vectors=[[1.0, 0.0, 0.0] for _ in texts],
            dim=3,
            model="fake",
            normalized=True,
        )

    def embed_query(self, query: str) -> list[float]:
        """固定假查询向量。"""
        return [1.0, 0.0, 0.0]


def make_registry() -> ToolRegistry:
    """构造使用假 Provider 的注册表。"""
    return ToolRegistry(embedding_provider=FakeProvider())


def llm_response(
    *,
    content: str | None = None,
    tool_calls: list[dict[str, Any]] | None = None,
    finish_reason: str = "stop",
) -> dict[str, Any]:
    """构造模拟响应。"""
    message: dict[str, Any] = {"role": "assistant"}
    if content is not None:
        message["content"] = content
    if tool_calls is not None:
        message["tool_calls"] = tool_calls
    return {
        "id": "mock",
        "choices": [{"index": 0, "message": message, "finish_reason": finish_reason}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
    }


def tool_call(name: str, arguments: Any) -> dict[str, Any]:
    """构造 tool_call。"""
    args = arguments if isinstance(arguments, str) else json.dumps(arguments)
    return {
        "id": "call_1",
        "type": "function",
        "function": {"name": name, "arguments": args},
    }


def install_mock(monkeypatch: pytest.MonkeyPatch, responses: list[dict[str, Any]]) -> list[int]:
    """安装按顺序返回的 Mock。"""
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        idx = len(calls)
        calls.append(idx)
        payload = responses[idx] if idx < len(responses) else responses[-1]
        return httpx.Response(200, json=payload)

    original = httpx.Client

    def patched(*args: Any, **kwargs: Any) -> httpx.Client:
        kwargs["transport"] = httpx.MockTransport(handler)
        return original(*args, **kwargs)

    monkeypatch.setattr(httpx, "Client", patched)
    return calls


@pytest.fixture(autouse=True)
def _fake_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """注入假 Key。"""
    from app.core.config import settings as real_settings
    from pydantic import SecretStr

    monkeypatch.setattr(real_settings, "DEEPSEEK_API_KEY", SecretStr("sk-FAKE-FOR-TEST-ONLY"))


# ---------------------------------------------------------------------------
# 修复二：禁止绕过检索
# ---------------------------------------------------------------------------


class TestNoBypassRetrieval:
    """★ 修复二：知识库问答不得绕过检索。"""

    def test_direct_answer_discarded(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 模型直接作答 → 丢弃，强制安全检索。"""
        install_mock(monkeypatch, [llm_response(content="梯度是一种数学概念。")])
        state = {"question": "什么是梯度", "execution_trace": [], "llm_call_count": 0}
        out = node_route_or_plan(state, make_registry(), TaskBudget())  # type: ignore[arg-type]

        assert out["status"] == "forced_safe_retrieval"
        assert out["selected_tool"] == SAFE_RETRIEVAL_TOOL
        assert out["tool_args"]["query"] == "什么是梯度"
        # ★ 核心断言：直接回答不得出现在任何用户可见字段
        assert out["final_answer"] == ""
        assert "梯度是一种数学概念" not in json.dumps(out, ensure_ascii=False)

    def test_direct_answer_not_in_final_result(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 端到端：最终答案不含模型的未检索回答。"""
        install_mock(
            monkeypatch,
            [
                llm_response(content="未经检索的参数化知识"),
                llm_response(content="依据资料的回答 [E2]。"),
            ],
        )
        out = run_agent("什么是梯度", make_registry(), TaskBudget())
        assert "未经检索的参数化知识" not in (out.get("final_answer") or "")

    def test_forced_retrieval_runs_tool(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 强制检索会真正执行工具。"""
        install_mock(
            monkeypatch,
            [
                llm_response(content="直接回答"),
                llm_response(content="依据资料 [E2]。"),
            ],
        )
        out = run_agent("什么是梯度", make_registry(), TaskBudget())
        events = [e["event"] for e in out.get("execution_trace", [])]
        assert "direct_answer_rejected" in events, "必须记录丢弃直接回答"
        assert "tool_started" in events, "必须真正执行检索工具"
        assert out.get("tool_call_count", 0) >= 1

    def test_no_evidence_after_forced_retrieval_falls_back(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """★ 安全检索后无合法证据 → 明确降级。"""
        # 只给一条响应：强制检索后没有预算生成回答
        install_mock(monkeypatch, [llm_response(content="直接回答")])
        out = run_agent("什么是梯度", make_registry(), TaskBudget())
        assert out["status"] != "answered_without_evidence", (
            "★ 不得再返回 answered_without_evidence"
        )
        assert out["status"] in {
            "budget_exceeded",
            "fallback_no_evidence",
            "fallback_uncited_answer",
            "empty_answer",
            "fallback_invalid_citations",
        }
        assert out.get("evidence_supported") is False

    def test_empty_content_still_empty_response(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """空回答仍走 empty_response（不被强制检索覆盖）。"""
        install_mock(monkeypatch, [llm_response(content="")])
        state = {"question": "x", "execution_trace": [], "llm_call_count": 0}
        out = node_route_or_plan(state, make_registry(), TaskBudget())  # type: ignore[arg-type]
        assert out["status"] == "empty_response"

    def test_tool_call_path_unaffected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 正常工具调用路径不受影响。"""
        install_mock(
            monkeypatch,
            [
                llm_response(tool_calls=[tool_call("search_knowledge", {"query": "梯度"})]),
                llm_response(content="梯度是向量 [E2]。"),
            ],
        )
        state = {"question": "什么是梯度", "execution_trace": [], "llm_call_count": 0}
        out = node_route_or_plan(state, make_registry(), TaskBudget())  # type: ignore[arg-type]
        assert out["selected_tool"] == "search_knowledge"
        assert out.get("status", "") != "forced_safe_retrieval"

    def test_budget_still_enforced(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 强制检索不破坏任务预算。"""
        install_mock(
            monkeypatch,
            [
                llm_response(content="直接回答"),
                llm_response(content="依据资料 [E2]。"),
            ],
        )
        budget = TaskBudget(max_llm_calls=2)
        out = run_agent("什么是梯度", make_registry(), budget)
        assert budget.llm.used <= 2
        assert out["status"] in {"completed", "llm_budget_exceeded", "budget_exceeded"} or (
            out.get("status", "").startswith("fallback")
        )

    def test_no_intent_classifier_added(self) -> None:
        """★ 未新增复杂意图分类系统。"""
        from pathlib import Path

        import app.agent.minimal_agent as mod

        source = Path(mod.__file__).read_text(encoding="utf-8")
        # 不应出现意图分类相关实现
        for banned in ("class IntentClassifier", "def classify_intent", "intent_model"):
            assert banned not in source, f"不得引入 {banned}"

    def test_pending_direct_answer_cleared(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ `pending_direct_answer` 必须清空，防止下游误用。"""
        install_mock(monkeypatch, [llm_response(content="直接回答")])
        state = {"question": "x", "execution_trace": [], "llm_call_count": 0}
        out = node_route_or_plan(state, make_registry(), TaskBudget())  # type: ignore[arg-type]
        assert out["pending_direct_answer"] == ""


# ---------------------------------------------------------------------------
# 修复三：引用状态语义
# ---------------------------------------------------------------------------


class TestCitationSemantics:
    """★ 修复三：引用合法性 ≠ 语义支持。"""

    def test_classify_none(self) -> None:
        """无引用 → none。"""
        assert classify_citation_status([], [], 5) == CITATION_STATUS_NONE

    def test_classify_valid(self) -> None:
        """全合法 → valid。"""
        assert classify_citation_status(["E1"], [], 5) == CITATION_STATUS_VALID

    def test_classify_invalid(self) -> None:
        """全非法 → invalid。"""
        assert classify_citation_status([], ["E999"], 5) == CITATION_STATUS_INVALID

    def test_classify_mixed(self) -> None:
        """混合 → mixed。"""
        assert classify_citation_status(["E1"], ["E999"], 5) == CITATION_STATUS_MIXED

    def test_valid_citation_still_not_semantically_verified(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """★ 引用合法时 semantic_support 必须为 not_checked。"""
        install_mock(monkeypatch, [llm_response(content="梯度是向量 [E2]。")])
        state = {
            "question": "什么是梯度",
            "selected_tool": "search_knowledge",
            "retrieved_evidence": [SYNTHETIC_EVIDENCE["E2"]],
            "tool_results": [],
            "execution_trace": [],
            "llm_call_count": 0,
        }
        out = node_generate_answer(state, TaskBudget())  # type: ignore[arg-type]
        assert out["status"] == "completed"
        assert out["evidence_supported"] is True
        assert out["citation_status"] == "valid"
        # ★ 关键：合法引用**不等于**语义已验证
        assert out["semantic_support"] == SUPPORT_STATUS_NOT_CHECKED

    def test_mixed_citations_downgraded(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 混合引用 → 安全降级，不标记 completed。"""
        install_mock(monkeypatch, [llm_response(content="梯度是向量 [E2]，另见 [E999]。")])
        state = {
            "question": "什么是梯度",
            "selected_tool": "search_knowledge",
            "retrieved_evidence": [SYNTHETIC_EVIDENCE["E2"]],
            "tool_results": [],
            "execution_trace": [],
            "llm_call_count": 0,
        }
        out = node_generate_answer(state, TaskBudget())  # type: ignore[arg-type]
        assert out["status"] == "fallback_mixed_citations"
        assert out["evidence_supported"] is False
        assert out["citation_status"] == "mixed"
        assert out["semantic_support"] == "not_checked"
        # ★ 不得因为"还有合法引用"就标记可信
        assert out["citations"] == []

    def test_all_invalid_rejected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 全非法 → 拒绝回答。"""
        install_mock(monkeypatch, [llm_response(content="答案是 42 [E999]。")])
        state = {
            "question": "x",
            "selected_tool": "search_knowledge",
            "retrieved_evidence": [SYNTHETIC_EVIDENCE["E2"]],
            "tool_results": [],
            "execution_trace": [],
            "llm_call_count": 0,
        }
        out = node_generate_answer(state, TaskBudget())  # type: ignore[arg-type]
        assert out["status"] == "fallback_invalid_citations"
        assert out["evidence_supported"] is False
        assert "未找到足够依据" in out["final_answer"]

    def test_uncited_with_evidence_downgraded(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 有证据但无引用 → 降级，不得标记 completed。"""
        install_mock(monkeypatch, [llm_response(content="梯度是一种向量。")])
        state = {
            "question": "x",
            "selected_tool": "search_knowledge",
            "retrieved_evidence": [SYNTHETIC_EVIDENCE["E2"]],
            "tool_results": [],
            "execution_trace": [],
            "llm_call_count": 0,
        }
        out = node_generate_answer(state, TaskBudget())  # type: ignore[arg-type]
        assert out["status"] == "fallback_uncited_answer"
        assert out["citation_status"] == "none"
        assert out["evidence_supported"] is False

    def test_no_evidence_no_citation(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 无证据且无引用 → fallback_no_evidence。"""
        install_mock(monkeypatch, [llm_response(content="某个回答。")])
        state = {
            "question": "x",
            "selected_tool": "search_knowledge",
            "retrieved_evidence": [],
            "tool_results": [],
            "execution_trace": [],
            "llm_call_count": 0,
        }
        out = node_generate_answer(state, TaskBudget())  # type: ignore[arg-type]
        assert out["status"] == "fallback_no_evidence"
        assert out["evidence_supported"] is False

    def test_decide_trust_matrix(self) -> None:
        """★ 决策矩阵覆盖所有引用状态。"""
        # 全合法 + 有证据 → 可信
        supported, status, _, _ = decide_answer_trust(
            citation_status=CITATION_STATUS_VALID,
            evidence_count=2,
            sanitized="回答 [E1]",
            invalid=[],
        )
        assert supported is True
        assert status == "completed"

        # 混合 → 不可信
        supported, status, _, _ = decide_answer_trust(
            citation_status=CITATION_STATUS_MIXED,
            evidence_count=2,
            sanitized="回答 [引用已移除]",
            invalid=["E999"],
        )
        assert supported is False
        assert status == "fallback_mixed_citations"

        # 全非法 → 不可信
        supported, status, _, _ = decide_answer_trust(
            citation_status=CITATION_STATUS_INVALID,
            evidence_count=2,
            sanitized="回答",
            invalid=["E999"],
        )
        assert supported is False
        assert status == "fallback_invalid_citations"

        # 无引用 + 有证据 → 不可信
        supported, status, _, _ = decide_answer_trust(
            citation_status=CITATION_STATUS_NONE,
            evidence_count=2,
            sanitized="回答",
            invalid=[],
        )
        assert supported is False
        assert status == "fallback_uncited_answer"

        # 无引用 + 无证据 → 不可信
        supported, status, _, _ = decide_answer_trust(
            citation_status=CITATION_STATUS_NONE,
            evidence_count=0,
            sanitized="回答",
            invalid=[],
        )
        assert supported is False
        assert status == "fallback_no_evidence"

    def test_invalid_marker_preserved(self) -> None:
        """★ 非法引用替换为显式标记，不静默删除。"""
        sanitized, valid, invalid = sanitize_citations("内容 [E2] 和 [E999]", ["E2"])
        assert "[引用已移除]" in sanitized
        assert "E999" not in sanitized
        assert valid == ["E2"]
        assert invalid == ["E999"]

    def test_api_contract_fields_present(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 公共 API 契约字段兼容（新增字段为可选语义）。"""
        install_mock(
            monkeypatch,
            [
                llm_response(tool_calls=[tool_call("search_knowledge", {"query": "梯度"})]),
                llm_response(content="梯度是向量 [E2]。"),
            ],
        )
        out = run_agent("什么是梯度", make_registry(), TaskBudget())
        # 原有字段必须仍存在
        for field in (
            "status",
            "final_answer",
            "citations",
            "invalid_citations",
            "evidence_supported",
            "execution_trace",
        ):
            assert field in out, f"缺少既有契约字段: {field}"
        # 新增字段
        assert "citation_status" in out
        assert "semantic_support" in out

    def test_semantic_support_never_claims_verified(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 任何路径都不得声称语义已核验。"""
        scenarios = [
            llm_response(content="回答 [E2]。"),
            llm_response(content="回答 [E999]。"),
            llm_response(content="回答无引用。"),
            llm_response(content=""),
        ]
        for resp in scenarios:
            install_mock(monkeypatch, [resp])
            state = {
                "question": "x",
                "selected_tool": "search_knowledge",
                "retrieved_evidence": [SYNTHETIC_EVIDENCE["E2"]],
                "tool_results": [],
                "execution_trace": [],
                "llm_call_count": 0,
            }
            out = node_generate_answer(state, TaskBudget())  # type: ignore[arg-type]
            assert out.get("semantic_support") == SUPPORT_STATUS_NOT_CHECKED, (
                f"★ 状态 {out.get('status')} 不得声称语义已验证"
            )

    def test_capability_boundary_documented(self) -> None:
        """★ 能力边界必须在代码中如实记录。"""
        from pathlib import Path

        import app.agent.minimal_agent as mod

        source = Path(mod.__file__).read_text(encoding="utf-8")
        assert "语义" in source, "必须说明语义支持的能力边界"
        assert "not_checked" in source


# ---------------------------------------------------------------------------
# 状态机完整性
# ---------------------------------------------------------------------------


class TestStateMachineIntegrity:
    """★ 所有新状态都有明确出口。"""

    def test_all_statuses_reachable_and_terminal(self) -> None:
        """新增状态必须被路由正确处理。"""
        import app.agent.minimal_agent as mod

        assert "answered_without_evidence" in mod.TERMINAL_STATUSES
        assert "forced_safe_retrieval" not in mod.TERMINAL_STATUSES, (
            "forced_safe_retrieval 必须继续走 execute_tool，不能直接结束"
        )

    def test_forced_retrieval_has_tool(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ forced_safe_retrieval 一定带 selected_tool，路由不会空转。"""
        install_mock(monkeypatch, [llm_response(content="直接回答")])
        state = {"question": "x", "execution_trace": [], "llm_call_count": 0}
        out = node_route_or_plan(state, make_registry(), TaskBudget())  # type: ignore[arg-type]
        assert out["selected_tool"], "必须有工具，否则 after_route 会走 fallback"

    def test_budget_exceeded_still_works(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 预算耗尽仍能正确终止。"""
        install_mock(monkeypatch, [llm_response(content="x")])
        budget = TaskBudget(max_llm_calls=1)
        budget.reserve_llm()  # 预先耗尽
        out = run_agent("问题", make_registry(), budget)
        assert out["status"] == "budget_exceeded"

    def test_timeout_still_works(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """★ 超时仍能正确终止。"""
        install_mock(monkeypatch, [llm_response(content="x")])
        budget = TaskBudget(max_seconds=-1.0)  # 立即超时
        out = run_agent("问题", make_registry(), budget)
        assert out["status"] in {"timeout", "budget_exceeded", "llm_budget_exceeded"}
