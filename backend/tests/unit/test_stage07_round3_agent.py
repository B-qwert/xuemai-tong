"""Round-3 P1/P4/P5 controlled-model and real-DB locate regressions."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from app.agent.production import (
    AgentServices,
    ProductionAgent,
    SearchInput,
    _tools_schema,
)
from app.core import constants as C
from app.core.budget import TaskBudget
from app.core.config import settings
from app.models import Citation, DocumentVersion
from app.rag.retrieval.hybrid import RetrievalError
from app.schemas.search import SearchRequest
from pydantic import ValidationError

from tests.unit.test_citation_history import _seed_with_citation
from tests.unit.test_stage07_agent import ScriptedLLM, _choice, _services, _tool
from tests.unit.test_stage07_round2_agent import (
    _evidence,
    _length_limited,
    _multi_tool,
    _search_result,
)


@pytest.fixture(autouse=True)
def _isolated_storage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DOCUMENT_STORAGE_DIR", tmp_path / "storage" / "documents")


def _write_version_file(db_session, ids: dict[str, str]) -> Path:
    version = db_session.get(DocumentVersion, ids["version_id"])
    assert version is not None
    root = Path(settings.DOCUMENT_STORAGE_DIR).resolve().parent
    path = root / version.file_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(f"%PDF-1.4\n{ids['version_id']} synthetic verification file\n".encode())
    return path


def _real_locate_services(db_session, question: str = "定位来源") -> AgentServices:
    return AgentServices(
        db=db_session,
        user_id=C.DEFAULT_USER_ID,
        history=[{"role": "user", "content": question}],
        documents=[],
    )


def test_invalid_doc_type_is_rejected_before_tool_budget_and_valid_enum_is_accepted():
    with pytest.raises(ValidationError):
        SearchInput.model_validate({"query": "x", "doc_types": ["not-a-real-doc-type"]})
    parsed = SearchInput.model_validate({"query": "x", "doc_types": ["note"]})
    assert parsed.doc_types == [C.DocType.NOTE]


@pytest.mark.parametrize(
    ("bound", "requested", "expected", "rejected"),
    [
        (["s1", "s2"], ["s2"], ["s2"], False),
        (["s1", "s2"], None, ["s1", "s2"], False),
        (["s1"], ["s2"], [], True),
        (["s1"], ["s1", "s2"], ["s1"], False),
        ([], ["s2"], ["s2"], False),
    ],
)
def test_model_supplied_search_filters_narrow_but_never_widen_session_scope(
    bound, requested, expected, rejected
):
    captured: list[dict] = []

    def fake_retrieve(db, **kwargs):
        captured.append(kwargs)
        return [], {"timing": {"total_ms": 0}}

    services = AgentServices(db=object(), user_id="synthetic-user", semester_ids=list(bound))
    services.retrieve = fake_retrieve
    result = services._default_search(
        object(),
        "synthetic-user",
        SearchRequest(query="检索词", semester_ids=requested, doc_types=None, mode="bm25"),
    )
    if rejected:
        assert result["hits"] == [] and result["filters"]["scope_rejected"] is True
        assert captured == []
    else:
        assert captured and captured[-1]["semester_ids"] == expected
        assert result["filters"]["semester_ids"] == expected


def test_tool_failure_has_structured_safe_diagnostics_without_raw_exception_text():
    marker = "PRIVATE_RAW_EXCEPTION_SENTINEL"

    def failing(*_a, **_k):
        raise RetrievalError("EMBEDDING_MODEL_UNAVAILABLE", marker)

    state = ProductionAgent(
        _services("工具失败诊断", search=failing),
        TaskBudget(),
        client=ScriptedLLM([_tool("search_knowledge", {"query": "诊断查询"})]),
    ).run()
    assert state["status"] == "failed" and state["error_code"] == "AGENT_TOOL_FAILED"
    failure = state["tool_failures"][0]
    assert failure["tool"] == "search_knowledge" and failure["step"] == 1
    assert failure["error_category"] == "dependency"
    assert failure["error_class"] == "RetrievalError"
    assert failure["reason_code"] == "EMBEDDING_MODEL_UNAVAILABLE"
    assert failure["safe_summary"] == "资料依赖暂不可用，未能取得可引用证据。"
    assert failure["args_summary"].startswith("search_knowledge：")
    assert marker not in json.dumps(state, ensure_ascii=False, default=str)
    events = [event for event in state["trace_events"] if event["type"] == "tool_result"]
    assert len(events) == 1 and events[0]["data"]["step"] == 1
    assert events[0]["data"]["ok"] is False
    assert events[0]["data"]["error_category"] == "dependency"
    assert events[0]["data"]["safe_summary"] == failure["safe_summary"]
    assert state["tool_call_count"] == 1 and state["llm_call_count"] == 1


def test_one_failed_tool_does_not_skip_other_queued_tool_and_run_is_partially_degraded():
    seen: list[str] = []

    def trace_down(*_a, **_k):
        raise RuntimeError("PRIVATE_RAW_TRACE_FAILURE")

    def search_ok(*_a, **_k):
        seen.append("search")
        return _search_result(_evidence(content="成功工具返回的合成证据。"))

    llm = ScriptedLLM(
        [
            _multi_tool(
                ("trace_knowledge", {"query": "不可用追溯"}),
                ("search_knowledge", {"query": "仍可检索"}),
            ),
            _choice({"content": "证据已经足够，结束规划。"}),
            _choice({"content": "只依据成功工具证据回答[E1]。"}),
        ]
    )
    state = ProductionAgent(
        _services("单个工具失败", trace=trace_down, search=search_ok),
        TaskBudget(),
        client=llm,
    ).run()
    assert seen == ["search"]
    assert state["status"] == "degraded"
    assert state["degraded_reason"] == "tool_partial_failure"
    assert state["citations"] == [1] and state["citation_status"] == "valid"
    assert state["tool_call_count"] == 2 and state["llm_call_count"] == 3
    assert [h["ok"] for h in state["tool_history"]] == [False, True]
    assert [
        (e["data"]["tool"], e["data"]["ok"])
        for e in state["trace_events"]
        if e["type"] == "tool_result"
    ] == [("trace_knowledge", False), ("search_knowledge", True)]
    assert "PRIVATE_RAW_TRACE_FAILURE" not in json.dumps(state, ensure_ascii=False, default=str)


def test_all_planned_tools_failing_stops_cleanly_without_final_llm_call():
    calls = {"search": 0, "trace": 0}

    def fail_search(*_a, **_k):
        calls["search"] += 1
        raise RuntimeError("search down")

    def fail_trace(*_a, **_k):
        calls["trace"] += 1
        raise ValueError("trace down")

    llm = ScriptedLLM(
        [
            _multi_tool(
                ("trace_knowledge", {"query": "概念"}),
                ("search_knowledge", {"query": "关键词"}),
            ),
            _choice({"content": "不应对全部失败作出最终回答。"}),
        ]
    )
    state = ProductionAgent(
        _services("全部工具失败", trace=fail_trace, search=fail_search),
        TaskBudget(),
        client=llm,
    ).run()
    assert calls == {"search": 1, "trace": 1}
    assert state["status"] == "failed" and state["error_code"] == "AGENT_TOOL_FAILED"
    assert state["tool_call_count"] == 2 and state["llm_call_count"] == 1
    assert len(llm.calls) == 1
    assert state.get("final_answer", "") == ""
    assert [failure["tool"] for failure in state["tool_failures"]] == [
        "trace_knowledge",
        "search_knowledge",
    ]
    assert all(item["ok"] is False for item in state["tool_history"])


def test_invalid_second_tool_rejects_whole_batch_before_any_tool_execution():
    called: list[str] = []
    llm = ScriptedLLM(
        [
            _multi_tool(
                ("search_knowledge", {"query": "有效候选"}),
                ("not_a_real_tool", {"query": "无效候选"}),
            ),
            _choice({"content": "不应回答。"}),
        ]
    )
    state = ProductionAgent(
        _services("整批验证", search=lambda *_a, **_k: called.append("search") or {}),
        TaskBudget(),
        client=llm,
    ).run()
    assert called == [] and state["tool_call_count"] == 0 and state["llm_call_count"] == 1
    assert state["status"] == "failed" and state["error_code"] == "AGENT_TOOL_INVALID"


def test_final_answer_uses_reserved_llm_at_1500_and_plan_calls_remain_450():
    llm = ScriptedLLM(
        [
            _tool("search_knowledge", {"query": "两调用预算"}),
            _choice({"content": "最终回答[E1]。"}),
        ]
    )
    state = ProductionAgent(
        _services(
            "两调用预算", search=lambda *_a, **_k: _search_result(_evidence(content="原文。"))
        ),
        TaskBudget(max_llm_calls=2),
        client=llm,
    ).run()
    assert state["status"] == "completed" and state["citations"] == [1]
    assert [call["purpose"] for call in llm.calls] == ["agent_plan", "agent_answer"]
    assert [call["max_tokens"] for call in llm.calls] == [450, 1500]
    assert state["llm_call_count"] == 2


def test_timeout_before_model_call_is_explicit_failure_not_success():
    llm = ScriptedLLM([_choice({"content": "不应调用。"})])
    state = ProductionAgent(_services("超时"), TaskBudget(max_seconds=0), client=llm).run()
    assert state["status"] == "failed" and state["error_code"] == "TASK_TIMEOUT"
    assert state["llm_call_count"] == 0 and state["tool_call_count"] == 0
    assert llm.calls == [] and state.get("final_answer", "") == ""


def test_truncated_final_answer_fails_and_keeps_no_citation():
    llm = ScriptedLLM(
        [
            _tool("search_knowledge", {"query": "长答案"}),
            _choice({"content": "证据已经足够，结束规划。"}),
            _length_limited("被截断的最终回答[E1]。"),
        ]
    )
    state = ProductionAgent(
        _services("长度上限", search=lambda *_a, **_k: _search_result(_evidence())),
        TaskBudget(),
        client=llm,
    ).run()
    assert state["status"] == "failed" and state["error_code"] == "MODEL_OUTPUT_TRUNCATED"
    assert state.get("citations", []) == [] and state.get("invalid_citations", []) == []
    assert state["llm_call_count"] == 3 and state["tool_call_count"] == 1
    assert llm.calls[-1]["purpose"] == "agent_answer" and llm.calls[-1]["max_tokens"] == 1500


def test_tool_descriptions_and_prompt_distinguish_locate_from_content_search():
    tools = {item["function"]["name"]: item["function"] for item in _tools_schema()}
    locate = tools["locate_source"]
    assert "citation_id" in locate["description"] and "chunk_id" in locate["description"]
    assert "document_id" in locate["description"] and "version_id" in locate["description"]
    assert "按内容检索资料" in tools["search_knowledge"]["description"]
    assert "locate_source" in tools["search_knowledge"]["description"]
    properties = locate["parameters"]["properties"]
    for name in ("citation_id", "document_id", "version_id", "chunk_id"):
        assert "完整" in properties[name]["description"]
    llm = ScriptedLLM(
        [
            _tool("search_knowledge", {"query": "定位测试"}),
            _choice({"content": "结束规划"}),
            _choice({"content": "最终回答[E1]。"}),
        ]
    )
    state = ProductionAgent(
        _services("定位描述", search=lambda *_a, **_k: _search_result(_evidence())),
        TaskBudget(),
        client=llm,
    ).run()
    assert state["status"] == "completed"
    system = llm.calls[0]["messages"][0]["content"]
    assert "locate_source" in system and "citation_id" in system and "不要只用 search" in system


def test_evidence_snapshot_exposes_complete_identifiers_for_locate():
    services = _services("标识")
    evidence = _evidence(
        chunk_id="12345678-1234-4abc-9def-1234567890ab_00001_child",
        doc_id="12345678-1234-4abc-9def-1234567890ac",
        version_id="12345678-1234-4abc-9def-1234567890ad",
    )
    evidence["citation_id"] = "cit_0123456789abcdef0123456789abcdef"
    services._source(evidence)
    snapshot = services.snapshot()
    for name in ("citation_id", "chunk_id", "document_id", "version_id"):
        assert f"{name}={evidence[name]}" in snapshot
    assert "…" not in snapshot and "..." not in json.dumps(evidence)


def test_agent_locate_valid_citation_and_missing_file_never_expose_unavailable_url(db_session):
    ids = _seed_with_citation(db_session, suffix="r3a")
    path = _write_version_file(db_session, ids)
    services = _real_locate_services(db_session)
    found = services.locate_source({"citation_id": ids["citation_id"]})
    assert found["found"] is True and found["is_valid"] is True and found["file_available"] is True
    assert found["file_url"] and found["location"]["chunk_id"] == ids["child_id"]
    assert found["semantic_support"] == "not_checked"
    assert found["location"]["char_offset_start"] == 0

    path.unlink()
    missing = services.locate_source({"citation_id": ids["citation_id"]})
    assert missing["found"] is True and missing["is_valid"] is True
    assert missing["file_available"] is False and missing.get("file_url") is None


def test_agent_locate_invalid_snapshot_cross_user_and_unknown_ids_fail_closed(
    db_session, second_user
):
    mine = _seed_with_citation(db_session, suffix="r3b")
    theirs = _seed_with_citation(db_session, suffix="r3c", user_id=second_user.id)
    _write_version_file(db_session, mine)
    _write_version_file(db_session, theirs)
    services = _real_locate_services(db_session)
    assert services.locate_source({"citation_id": "cit_does_not_exist"})["found"] is False
    assert services.locate_source({"citation_id": theirs["citation_id"]})["found"] is False

    citation = db_session.get(Citation, mine["citation_id"])
    assert citation is not None
    citation.is_valid = 0
    db_session.flush()
    invalid = services.locate_source({"citation_id": mine["citation_id"]})
    assert invalid["found"] is True and invalid["is_valid"] is False
    assert invalid["file_available"] is False and invalid.get("file_url") is None
    assert invalid["location"]["quote"] == "引用原文片段"


def test_agent_locate_real_but_unrecalled_source_is_rejected_and_valid_choice_cites(db_session):
    ids = _seed_with_citation(db_session, suffix="r3d")
    _write_version_file(db_session, ids)
    # Agent's live_evidence refresh intentionally rolls back its read snapshot
    # before the next call; the test fixture data must be committed first.
    db_session.commit()
    services = _real_locate_services(db_session)
    args = {
        "chunk_id": ids["child_id"],
        "document_id": ids["document_id"],
        "version_id": ids["version_id"],
    }
    assert services.locate_source(args)["found"] is False
    services.sources = [
        {
            "chunk_id": ids["child_id"],
            "document_id": ids["document_id"],
            "version_id": ids["version_id"],
        }
    ]
    located = services.locate_source(args)
    assert located["found"] is True and located["file_available"] is True
    llm = ScriptedLLM(
        [
            _tool("locate_source", {"citation_id": ids["citation_id"]}),
            _choice({"content": "定位已完成，结束规划。"}),
            _choice({"content": "依据已定位原文回答[E1]。"}),
        ]
    )
    state = ProductionAgent(
        _real_locate_services(db_session, "请定位已有引用的原文位置"),
        TaskBudget(),
        client=llm,
    ).run()
    assert state["status"] == "completed", state.get("error_code")
    assert state["selected_tool"] == "locate_source"
    assert state["citations"] == [1] and state["location"]["found"] is True
    assert f"citation_id={ids['citation_id']}" in llm.calls[1]["messages"][-1]["content"]
    assert f"chunk_id={ids['child_id']}" in llm.calls[1]["messages"][-1]["content"]


def test_locate_tool_is_blocked_by_zero_tool_budget(db_session):
    ids = _seed_with_citation(db_session, suffix="r3e")
    _write_version_file(db_session, ids)
    llm = ScriptedLLM(
        [
            _tool("locate_source", {"citation_id": ids["citation_id"]}),
            _choice({"content": "不应调用。"}),
        ]
    )
    state = ProductionAgent(
        _real_locate_services(db_session),
        TaskBudget(max_tool_calls=0),
        client=llm,
    ).run()
    assert state["status"] == "failed" and state["error_code"] == "TOOL_BUDGET_EXCEEDED"
    assert state["tool_call_count"] == 0 and state["llm_call_count"] == 1
