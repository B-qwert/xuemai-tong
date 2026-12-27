"""Round-2 controlled multi-tool Agent tests (explicit offline test doubles)."""

from __future__ import annotations

import json

import pytest
from app.agent.production import ProductionAgent
from app.core.budget import TaskBudget, UpstreamCallError
from app.rag.citation.service import SourceLocation

from tests.unit.test_stage07_agent import ScriptedLLM, _choice, _services, _tool


def _multi_tool(*calls):
    return {
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": f"call-{index}",
                            "type": "function",
                            "function": {
                                "name": name,
                                "arguments": json.dumps(args, ensure_ascii=False),
                            },
                        }
                        for index, (name, args) in enumerate(calls)
                    ],
                }
            }
        ],
        "usage": {"total_tokens": 20},
    }


def _length_limited(message: str):
    item = _choice({"content": message})
    item["choices"][0]["finish_reason"] = "length"
    return item


def _evidence(chunk_id="c1", doc_id="d1", version_id="v1", content="合成证据一。"):
    return {
        "chunk_id": chunk_id,
        "document_id": doc_id,
        "version_id": version_id,
        "version_no": 1,
        "semester_name": "合成学期",
        "course_name": "合成课程",
        "document_title": "合成资料",
        "page_no": None,
        "section_path": "1",
        "file_ext": "md",
        "doc_type": "md",
        "content": content,
        "rrf_score": 0.03,
    }


def _search_result(*evidence):
    return {"evidence": [dict(item) for item in evidence], "total": len(evidence)}


def _trace_result(chunk_id="c2", doc_id="d2", version_id="v2", content="合成的追溯原文。"):
    occurrence = {
        "chunk_id": chunk_id,
        "content": content,
        "document_id": doc_id,
        "version_id": version_id,
        "version_no": 1,
        "semester_id": "sem2",
        "semester_name": "再早学期",
        "course_id": "course2",
        "course_name": "追溯课程",
        "document_title": "追溯资料",
        "page": None,
        "section": "2",
        "file_ext": "md",
    }
    trace = {
        "axes": [
            {
                "concept": {"id": "concept2", "name": "自定义概念"},
                "occurrences": [{"chunk_id": chunk_id, "is_valid": True}],
            }
        ],
        "relations": [],
        "highlights": [doc_id],
        "total": 1,
    }
    return trace, occurrence


@pytest.mark.parametrize("second_tool", ["trace_knowledge", "locate_source"])
def test_multi_tool_search_then_dynamic_second_tool(second_tool):
    first = _evidence(content="合成证据一[E1]。")
    trace, occurrence = _trace_result()
    location = SourceLocation(
        chunk_id="c1",
        document_id="d1",
        version_id="v1",
        version_no=1,
        document_title="合成资料",
        semester_id="s1",
        semester_name="学期",
        course_id="c1",
        course_name="课程",
        page_no=None,
        section_path="1",
        quote="合成证据一。",
        char_offset_start=0,
        char_offset_end=7,
        is_valid=True,
        file_available=False,
    )
    if second_tool == "trace_knowledge":
        second_call = _tool("trace_knowledge", {"query": "自定义概念", "top_n": 3})

        def trace_fn(*a, **k):
            return trace

        def locate_fn(*a, **k):
            return None

        def occurrences(*a, **k):
            return [occurrence]
    else:
        second_call = _tool(
            "locate_source", {"chunk_id": "c1", "document_id": "d1", "version_id": "v1"}
        )

        def trace_fn(*a, **k):
            return None

        def locate_fn(*a, **k):
            return location

        def occurrences(*a, **k):
            return []

    llm = ScriptedLLM(
        [
            _tool("search_knowledge", {"query": "跨学期问题", "top_n": 4}),
            second_call,
            _choice(
                {
                    "content": "应同时依据真实证据回答[E1]与[E2]。"
                    if second_tool == "trace_knowledge"
                    else "定位后的真实证据支持[E1]。"
                }
            ),
        ]
    )
    services = _services(
        "请结合多个来源回答",
        search=lambda *a, **k: _search_result(first),
        trace=trace_fn,
        locate=locate_fn,
        trace_occurrences=occurrences,
    )
    state = ProductionAgent(services, TaskBudget(), client=llm).run()
    assert state["status"] == "completed"
    assert state["tool_call_count"] == 2 and state["llm_call_count"] == 3
    assert state["selected_tool"] == second_tool
    assert [step["tool"] for step in state["plan"]] == ["search_knowledge", second_tool]
    events = state["trace_events"]
    starts = [e["data"]["tool"] for e in events if e["type"] == "tool_start"]
    results = [e["data"]["tool"] for e in events if e["type"] == "tool_result"]
    assert starts == ["search_knowledge", second_tool]
    assert results == ["search_knowledge", second_tool]
    # The continuation planner actually receives the first tool result/evidence
    # before deciding the second call; the plan is not a fixed blind sequence.
    assert len(llm.calls) == 3
    second_messages = llm.calls[1]["messages"]
    assert llm.calls[1]["tools"] is not None
    assert "[E1]" in second_messages[-1]["content"]
    assert "第1步 search_knowledge" in second_messages[-1]["content"]
    assert state["evidence_supported"] is True
    assert state["semantic_support"] == "not_checked"
    if second_tool == "trace_knowledge":
        assert state["citations"] == [1, 2]


def test_single_tool_ordinary_question_does_not_force_more_tools():
    llm = ScriptedLLM(
        [
            _tool("search_knowledge", {"query": "普通问题"}),
            _choice({"content": "证据已经足够，结束规划。"}),
            _choice({"content": "普通回答[E1]。"}),
        ]
    )
    services = _services("普通问题", search=lambda *a, **k: _search_result(_evidence()))
    state = ProductionAgent(services, TaskBudget(), client=llm).run()
    assert state["status"] == "completed"
    assert state["tool_call_count"] == 1 and state["llm_call_count"] == 3
    assert [call["purpose"] for call in llm.calls] == [
        "agent_plan",
        "agent_plan",
        "agent_answer",
    ]
    assert [call["max_tokens"] for call in llm.calls] == [450, 450, 1500]
    assert [e["data"]["tool"] for e in state["trace_events"] if e["type"] == "tool_start"] == [
        "search_knowledge"
    ]


def test_one_model_response_with_multiple_tool_calls_runs_sequentially_without_extra_llm():
    trace, occurrence = _trace_result()
    llm = ScriptedLLM(
        [
            _multi_tool(
                ("trace_knowledge", {"query": "自定义概念"}),
                ("search_knowledge", {"query": "补充检索"}),
            ),
            _choice({"content": "证据已经足够，结束规划。"}),
            _choice({"content": "先追溯后检索：证据[E1]与[E2]。"}),
        ]
    )
    services = _services(
        "真实模型会一次提出两个互补工具",
        search=lambda *a, **k: _search_result(_evidence(content="补充检索原文。")),
        trace=lambda *a, **k: trace,
        trace_occurrences=lambda *a, **k: [occurrence],
    )
    state = ProductionAgent(services, TaskBudget(), client=llm).run()
    assert state["status"] == "completed", state.get("error_code")
    assert state["tool_call_count"] == 2 and state["llm_call_count"] == 3
    tool_events = [e["data"]["tool"] for e in state["trace_events"] if e["type"] == "tool_result"]
    assert tool_events == ["trace_knowledge", "search_knowledge"]
    first_plan = next(e["data"]["plan"] for e in state["trace_events"] if e["type"] == "plan_ready")
    assert [entry["tool"] for entry in first_plan] == ["trace_knowledge", "search_knowledge"]
    assert state["citations"] == [1, 2]
    # Two plan calls include the dynamic continuation after both queued tools;
    # the dedicated answer call uses the larger final-answer output allowance.
    assert [call["purpose"] for call in llm.calls] == [
        "agent_plan",
        "agent_plan",
        "agent_answer",
    ]
    assert [call["max_tokens"] for call in llm.calls] == [450, 450, 1500]


def test_multi_tool_calls_are_capped_by_remaining_tool_budget():
    seen_queries: list[str] = []

    def search(db, user_id, request):
        seen_queries.append(request.query)
        return _search_result(_evidence(content=f"工具原文 {request.query}"))

    llm = ScriptedLLM(
        [
            _multi_tool(
                ("search_knowledge", {"query": "一"}),
                ("search_knowledge", {"query": "二"}),
                ("search_knowledge", {"query": "三"}),
            ),
            _choice({"content": "在工具预算内回答[E1]。"}),
        ]
    )
    services = _services("多调用超预算")
    services.search = search
    state = ProductionAgent(services, TaskBudget(max_tool_calls=2), client=llm).run()
    assert state["status"] == "completed"
    assert state["tool_call_count"] == 2 and state["llm_call_count"] == 2
    assert state["tools_dropped_for_budget"] == 1
    # Tool cap prevented third execution; our wrapper observes actual SearchRequest.
    assert seen_queries == ["一", "二"]


def test_duplicate_tool_calls_in_one_response_are_skipped():
    called: list[dict] = []

    def search(db, user_id, request):
        called.append({"query": request.query})
        return _search_result(_evidence(content="去重后的原文。"))

    llm = ScriptedLLM(
        [
            _multi_tool(
                ("search_knowledge", {"query": "同一查询"}),
                ("search_knowledge", {"query": "同一查询"}),
            ),
            _choice({"content": "证据已经足够，结束规划。"}),
            _choice({"content": "去重后回答[E1]。"}),
        ]
    )
    services = _services("重复多调用")
    services.search = search
    state = ProductionAgent(services, TaskBudget(), client=llm).run()
    assert state["status"] == "completed"
    assert len(called) == 1 and state["tool_call_count"] == 1
    assert state["duplicate_tool_calls_skipped"] == 1


def test_no_tool_direct_answer_is_discarded_then_safe_search_can_be_used_for_answer():
    llm = ScriptedLLM(
        [
            _choice({"content": "无依据的参数化回答[9]。"}),
            _choice({"content": "基于真实检索的回答[E1]。"}),
        ]
    )
    services = _services("普通问题", search=lambda *a, **k: _search_result(_evidence()))
    state = ProductionAgent(services, TaskBudget(), client=llm).run()
    assert state.get("direct_answer_discarded") is True
    assert state.get("forced_safe_search") is True
    assert state["status"] == "completed" and "无依据" not in state["final_answer"]
    # Direct text was discarded; safe search then the reserved final call is used.
    assert len(llm.calls) == 2 and state["tool_call_count"] == 1


def test_repeated_tool_call_is_blocked_without_executing_twice():
    calls = []
    llm = ScriptedLLM(
        [
            _tool("search_knowledge", {"query": "同一查询"}),
            _tool("search_knowledge", {"query": "同一查询"}),
            _choice({"content": "仅用已获得证据回答[E1]。"}),
        ]
    )
    services = _services(
        "重复调用测试", search=lambda *a, **k: calls.append(1) or _search_result(_evidence())
    )
    state = ProductionAgent(services, TaskBudget(), client=llm).run()
    assert len(calls) == 1 and state["tool_call_count"] == 1
    assert state.get("tool_duplicate_blocked") is True
    assert state["status"] == "completed" and state["llm_call_count"] == 3


def test_tool_exception_is_explicit_failure_and_does_not_retry_or_finish():
    def failing(*a, **k):
        raise RuntimeError("offline tool failure")

    llm = ScriptedLLM(
        [_tool("search_knowledge", {"query": "失败工具"}), _choice({"content": "不应调用"})]
    )
    state = ProductionAgent(_services("失败工具", search=failing), TaskBudget(), client=llm).run()
    assert state["status"] == "failed" and state["error_code"] == "AGENT_TOOL_FAILED"
    assert state["tool_call_count"] == 1 and state["llm_call_count"] == 1
    assert len(llm.calls) == 1


def test_final_answer_slot_reserved_when_only_one_llm_call_left():
    llm = ScriptedLLM([_tool("search_knowledge", {"query": "只够一次"})])
    state = ProductionAgent(
        _services("预算保护", search=lambda *a, **k: _search_result(_evidence())),
        TaskBudget(max_llm_calls=1),
        client=llm,
    ).run()
    assert state["status"] == "failed" and state["error_code"] == "BUDGET_EXCEEDED"
    assert state["llm_call_count"] == 1 and state["tool_call_count"] == 0


def test_tool_budget_exhaustion_stops_next_tool_but_keeps_reserved_answer():
    called = []
    llm = ScriptedLLM(
        [
            _tool("search_knowledge", {"query": "一次工具"}),
            _choice({"content": "预算内回答[E1]。"}),
        ]
    )
    state = ProductionAgent(
        _services(
            "工具预算", search=lambda *a, **k: called.append(1) or _search_result(_evidence())
        ),
        TaskBudget(max_tool_calls=1),
        client=llm,
    ).run()
    assert state["status"] == "completed" and state["tool_call_count"] == 1
    assert len(called) == 1 and state["llm_call_count"] == 2


def test_tool_budget_zero_blocks_tool_and_reports_exhaustion():
    llm = ScriptedLLM([_tool("search_knowledge", {"query": "零工具"})])
    state = ProductionAgent(
        _services("工具预算", search=lambda *a, **k: _search_result(_evidence())),
        TaskBudget(max_tool_calls=0),
        client=llm,
    ).run()
    assert state["status"] == "failed" and state["error_code"] == "TOOL_BUDGET_EXCEEDED"
    assert state["tool_call_count"] == 0 and len(llm.calls) == 1


def test_transient_failure_retries_once_counts_both_and_still_reserves_answer():
    llm = ScriptedLLM(
        [
            UpstreamCallError("synthetic transient network failure"),
            _tool("search_knowledge", {"query": "重试"}),
            _choice({"content": "重试成功后的证据回答[E1]。"}),
        ]
    )
    state = ProductionAgent(
        _services("重试测试", search=lambda *a, **k: _search_result(_evidence())),
        TaskBudget(),
        client=llm,
    ).run()
    assert state["status"] == "completed"
    assert state["llm_call_count"] == 3 and state["retry_count"] == 1
    assert state["tool_call_count"] == 1 and len(llm.calls) == 3
    assert state["final_answer"] == "重试成功后的证据回答[1]。"


def test_truncated_planner_draft_is_discarded_and_dedicated_answer_can_complete():
    llm = ScriptedLLM(
        [
            _tool("search_knowledge", {"query": "长答案"}),
            _length_limited("规划草稿被截断，不得被当作最终回答[E1]"),
            _choice({"content": "独立最终回答完整[E1]。"}),
        ]
    )
    state = ProductionAgent(
        _services("长度限制", search=lambda *a, **k: _search_result(_evidence())),
        TaskBudget(),
        client=llm,
    ).run()
    assert state["status"] == "completed" and state["llm_call_count"] == 3
    assert state["tool_call_count"] == 1 and state["final_answer"] == "独立最终回答完整[1]。"
    assert [call["purpose"] for call in llm.calls] == [
        "agent_plan",
        "agent_plan",
        "agent_answer",
    ]
    assert [call["max_tokens"] for call in llm.calls] == [450, 450, 1500]


def test_truncated_finish_reason_is_not_accepted_by_dedicated_answer_node():
    llm = ScriptedLLM(
        [
            _tool("search_knowledge", {"query": "长答案"}),
            _length_limited("被长度截断的半句回答[E1]"),
        ]
    )
    state = ProductionAgent(
        _services("长度限制", search=lambda *a, **k: _search_result(_evidence())),
        TaskBudget(max_llm_calls=2),
        client=llm,
    ).run()
    assert state["status"] == "failed" and state["error_code"] == "MODEL_OUTPUT_TRUNCATED"
    assert state["llm_call_count"] == 2 and state["tool_call_count"] == 1


def test_non_transient_upstream_error_is_not_retried():
    error = UpstreamCallError("synthetic unauthorized")
    error.status_code = 401
    llm = ScriptedLLM([error, _choice({"content": "不应调用"})])
    state = ProductionAgent(_services("错误分类"), TaskBudget(), client=llm).run()
    assert state["status"] == "failed" and state["retry_count"] == 0
    assert state["llm_call_count"] == 1 and len(llm.calls) == 1


def test_formal_policy_never_retries_unknown_http_outcome():
    llm = ScriptedLLM(
        [
            UpstreamCallError("synthetic timeout after possible provider receipt"),
            _tool("search_knowledge", {"query": "不应自动重放未知付费请求"}),
            _choice({"content": "不应使用的第二路回答[E1]。"}),
        ]
    )
    state = ProductionAgent(
        _services("未知结果保守隔离", search=lambda *a, **k: _search_result(_evidence())),
        TaskBudget(max_llm_calls=3, max_retries=1),
        client=llm,
        retry_on_unknown_http_outcome=False,
    ).run()
    assert state["status"] == "failed"
    assert state["retry_count"] == 0
    assert state["llm_call_count"] == 1 and len(llm.calls) == 1


@pytest.mark.parametrize("status_code", [429, 500, 503])
def test_formal_policy_still_allows_one_retry_for_explicit_transient_http_status(status_code):
    error = UpstreamCallError("synthetic explicit provider transient response")
    error.status_code = status_code
    llm = ScriptedLLM(
        [
            error,
            _tool("search_knowledge", {"query": "显式瞬态响应后重试"}),
            _choice({"content": "重试后基于证据回答[E1]。"}),
        ]
    )
    state = ProductionAgent(
        _services("显式瞬态可重试", search=lambda *a, **k: _search_result(_evidence())),
        TaskBudget(max_llm_calls=3, max_retries=1),
        client=llm,
        retry_on_unknown_http_outcome=False,
    ).run()
    assert state["status"] == "completed"
    assert state["retry_count"] == 1
    assert state["llm_call_count"] == 3 and len(llm.calls) == 3


@pytest.mark.parametrize("status_code", [401, 403])
def test_formal_policy_does_not_retry_auth_or_forbidden_http_status(status_code):
    error = UpstreamCallError("synthetic auth failure")
    error.status_code = status_code
    llm = ScriptedLLM(
        [
            error,
            _tool("search_knowledge", {"query": "不应重试认证错误"}),
            _choice({"content": "不应调用[E1]。"}),
        ]
    )
    state = ProductionAgent(
        _services("认证错误不重试", search=lambda *a, **k: _search_result(_evidence())),
        TaskBudget(max_llm_calls=3, max_retries=1),
        client=llm,
        retry_on_unknown_http_outcome=False,
    ).run()
    assert state["status"] == "failed"
    assert state["retry_count"] == 0
    assert state["llm_call_count"] == 1 and len(llm.calls) == 1


@pytest.mark.parametrize("status_code", [502, 504])
def test_formal_policy_treats_gateway_failure_after_send_as_unknown(status_code):
    error = UpstreamCallError("synthetic gateway response after possible processing")
    error.status_code = status_code
    llm = ScriptedLLM(
        [
            error,
            _tool("search_knowledge", {"query": "不应自动重放网关未知结果"}),
            _choice({"content": "不应调用[E1]。"}),
        ]
    )
    state = ProductionAgent(
        _services("网关未知结果", search=lambda *a, **k: _search_result(_evidence())),
        TaskBudget(max_llm_calls=3, max_retries=1),
        client=llm,
        retry_on_unknown_http_outcome=False,
    ).run()
    assert state["status"] == "failed"
    assert state["retry_count"] == 0
    assert state["llm_call_count"] == 1 and len(llm.calls) == 1
