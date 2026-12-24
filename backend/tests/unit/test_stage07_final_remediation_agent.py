"""Final-remediation regressions for truncated plans and authoritative locate state."""

from __future__ import annotations

import json

import pytest
from app.agent.production import ProductionAgent
from app.core.budget import TaskBudget
from app.core.config import settings
from app.models import Citation
from app.rag.citation.service import SourceLocation

from tests.unit.test_citation_history import _seed_with_citation
from tests.unit.test_stage07_agent import ScriptedLLM, _choice, _services, _tool
from tests.unit.test_stage07_round2_agent import _evidence, _length_limited, _search_result
from tests.unit.test_stage07_round3_agent import (
    _real_locate_services,
    _write_version_file,
)


@pytest.fixture(autouse=True)
def _isolated_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DOCUMENT_STORAGE_DIR", tmp_path / "storage" / "documents")


def _length_choice(message: dict) -> dict:
    item = _choice(message)
    item["choices"][0]["finish_reason"] = "length"
    return item


def test_truncated_planner_without_evidence_fails_without_tools_or_answer():
    llm = ScriptedLLM(
        [
            _length_limited("规划输出到长度上限，不应被当作答案。"),
            _choice({"content": "不应到达的最终回答。"}),
        ]
    )
    state = ProductionAgent(_services("没有证据的截断规划"), TaskBudget(), client=llm).run()
    assert state["status"] == "failed"
    assert state["error_code"] == "PLANNER_OUTPUT_TRUNCATED"
    assert state["llm_call_count"] == 1 and state["tool_call_count"] == 0
    assert state.get("final_answer", "") == ""
    assert state["planner_output_truncated"] is True
    diagnostic = state["diagnostics"][-1]
    assert diagnostic["code"] == "PLANNER_OUTPUT_TRUNCATED"
    assert diagnostic["stage"] == "plan" and diagnostic["action"] == "failed_no_evidence"
    assert diagnostic["discarded_tool_call_count"] == 0


@pytest.mark.parametrize(
    "arguments",
    [
        json.dumps({"query": "这个工具调用的参数在非截断情况下是合法的"}, ensure_ascii=False),
        "{not-json",
        None,
    ],
)
def test_truncated_planner_never_executes_or_reconstructs_proposed_tool_calls(arguments):
    called: list[int] = []
    message = {
        "role": "assistant",
        "content": "截断前的规划",
        "tool_calls": [
            {
                "type": "function",
                "function": {"name": "search_knowledge", "arguments": arguments},
            }
        ],
    }
    llm = ScriptedLLM(
        [
            _length_choice(message),
            _choice({"content": "不应到达的最终回答。"}),
        ]
    )
    state = ProductionAgent(
        _services("截断规划含工具调用", search=lambda *a, **k: called.append(1) or {}),
        TaskBudget(),
        client=llm,
    ).run()
    assert called == []
    assert state["status"] == "failed"
    assert state["error_code"] == "PLANNER_OUTPUT_TRUNCATED"
    assert state["tool_call_count"] == 0 and state["llm_call_count"] == 1
    diagnostic = state["diagnostics"][-1]
    assert diagnostic["discarded_tool_call_count"] == 1
    assert "arguments" not in diagnostic and "content" not in diagnostic


def test_truncated_planner_with_existing_evidence_discards_plan_then_dedicated_answer():
    llm = ScriptedLLM(
        [
            _tool("search_knowledge", {"query": "已获证据"}),
            _length_limited("被截断的规划输出不能作为最终回答[E1]"),
            _choice({"content": "使用已有有效证据的完整最终回答[E1]。"}),
        ]
    )
    state = ProductionAgent(
        _services(
            "已有证据的截断规划",
            search=lambda *a, **k: _search_result(_evidence(content="已取得的有效合成证据。")),
        ),
        TaskBudget(),
        client=llm,
    ).run()
    assert state["status"] == "completed"
    assert state["final_answer"] == "使用已有有效证据的完整最终回答[1]。"
    assert state["citations"] == [1]
    assert [call["purpose"] for call in llm.calls] == [
        "agent_plan",
        "agent_plan",
        "agent_answer",
    ]
    assert [call["max_tokens"] for call in llm.calls] == [450, 450, 1500]
    diagnostic = state["diagnostics"][-1]
    assert diagnostic["code"] == "PLANNER_OUTPUT_TRUNCATED"
    assert diagnostic["action"] == "discarded_then_answer"
    assert diagnostic["evidence_available"] is True
    assert "被截断的规划输出" not in state["final_answer"]


def test_truncated_planner_with_evidence_but_no_answer_slot_fails_budget_safely():
    services = _services("剩余预算不足")
    services._source(_evidence(content="预先存在的有效证据。"))
    llm = ScriptedLLM(
        [
            _length_limited("截断规划"),
            _choice({"content": "不应调用的最终回答。"}),
        ]
    )
    state = ProductionAgent(services, TaskBudget(max_llm_calls=1), client=llm).run()
    assert state["status"] == "failed"
    assert state["error_code"] == "BUDGET_EXCEEDED"
    assert state["llm_call_count"] == 1 and state["tool_call_count"] == 0
    assert state["diagnostics"][-1]["action"] == "failed_no_llm_slot"


def test_truncated_final_answer_fails_and_keeps_no_success_citation():
    llm = ScriptedLLM(
        [
            _tool("search_knowledge", {"query": "最终回答截断"}),
            _choice({"content": "证据足够，结束规划。"}),
            _length_limited("被截断的最终回答[E1]"),
        ]
    )
    state = ProductionAgent(
        _services("最终回答截断", search=lambda *a, **k: _search_result(_evidence())),
        TaskBudget(),
        client=llm,
    ).run()
    assert state["status"] == "failed"
    assert state["error_code"] == "MODEL_OUTPUT_TRUNCATED"
    assert state.get("citations", []) == [] and state.get("invalid_citations", []) == []
    assert state["diagnostics"][-1]["stage"] == "answer"
    assert state["diagnostics"][-1]["code"] == "MODEL_OUTPUT_TRUNCATED"
    assert state["diagnostics"][-1]["action"] == "failed_discarded_answer"


def test_locate_authoritative_status_reaches_final_prompt_for_available_file(db_session):
    ids = _seed_with_citation(db_session, suffix="fr1")
    path = _write_version_file(db_session, ids)
    assert path.exists()
    db_session.commit()
    llm = ScriptedLLM(
        [
            _tool("locate_source", {"citation_id": ids["citation_id"]}),
            _choice({"content": "定位完成，结束规划。"}),
            _choice({"content": "已定位来源，文件可用，原文见章节第1章 > 1.1[E1]。"}),
        ]
    )
    state = ProductionAgent(
        _real_locate_services(db_session, "请定位已有引用"), TaskBudget(), client=llm
    ).run()
    assert state["status"] == "completed", state.get("error_code")
    assert state["citations"] == [1]
    assert state["semantic_support"] == "not_checked"
    assert state["location"]["found"] is True
    loc = state["location"]["location"]
    assert loc["semester_id"] and loc["semester_name"] and loc["course_id"] and loc["course_name"]
    final_user = llm.calls[-1]["messages"][-1]["content"]
    assert "<source_status>" in final_user and "</source_status>" in final_user
    assert '"file_available": true' in final_user and '"is_valid": true' in final_user
    assert f'"citation_id": "{ids["citation_id"]}"' in final_user
    assert '"semantic_support": "not_checked"' in final_user


def test_locate_unavailable_file_is_reported_without_claiming_semantic_support(db_session):
    ids = _seed_with_citation(db_session, suffix="fr2")
    path = _write_version_file(db_session, ids)
    path.unlink()
    db_session.commit()
    llm = ScriptedLLM(
        [
            _tool("locate_source", {"citation_id": ids["citation_id"]}),
            _choice({"content": "定位完成，结束规划。"}),
            _choice({"content": "该引用合法，但文件当前不可用[E1]。"}),
        ]
    )
    state = ProductionAgent(
        _real_locate_services(db_session, "请定位已有引用"), TaskBudget(), client=llm
    ).run()
    assert state["status"] == "completed", state.get("error_code")
    assert state["location"]["file_available"] is False
    assert state["citation_status"] == "valid"
    assert state["semantic_support"] == "not_checked"
    assert state["final_answer"] == "该引用合法，但文件当前不可用[1]。"
    final_user = llm.calls[-1]["messages"][-1]["content"]
    assert '"file_available": false' in final_user


def test_locate_invalid_citation_is_not_cited_and_gives_explicit_no_evidence(db_session):
    ids = _seed_with_citation(db_session, suffix="fr3")
    _write_version_file(db_session, ids)
    citation = db_session.get(Citation, ids["citation_id"])
    assert citation is not None
    citation.is_valid = 0
    db_session.commit()
    llm = ScriptedLLM([_tool("locate_source", {"citation_id": ids["citation_id"]})])
    state = ProductionAgent(
        _real_locate_services(db_session, "请定位一个已失效引用"),
        TaskBudget(max_llm_calls=2),
        client=llm,
    ).run()
    assert state["status"] == "no_evidence"
    assert state.get("citations", []) == [] and state["tool_call_count"] == 1
    assert "来源快照已失效" in state["final_answer"]
    assert state["location"]["is_valid"] is False
    assert len(llm.calls) == 1


def test_locate_cross_user_citation_is_denied_without_citable_answer(db_session, second_user):
    theirs = _seed_with_citation(db_session, suffix="fr4", user_id=second_user.id)
    _write_version_file(db_session, theirs)
    db_session.commit()
    llm = ScriptedLLM([_tool("locate_source", {"citation_id": theirs["citation_id"]})])
    state = ProductionAgent(
        _real_locate_services(db_session, "请定位另一用户的引用"),
        TaskBudget(max_llm_calls=2),
        client=llm,
    ).run()
    assert state["status"] == "no_evidence"
    assert state.get("citations", []) == []
    assert state["location"]["found"] is False
    assert "引用原文片段" not in state["final_answer"]
    assert len(llm.calls) == 1


def test_locate_success_missing_required_source_fields_never_becomes_citable():
    loc = SourceLocation(
        chunk_id="only-chunk",
        document_id="",
        version_id="",
        version_no=1,
        document_title="缺少标识的来源",
        semester_id="",
        semester_name="",
        course_id="",
        course_name="",
        page_no=None,
        section_path=None,
        quote="不完整来源字段的原文",
        char_offset_start=0,
        char_offset_end=9,
        is_valid=True,
        file_available=True,
    )
    llm = ScriptedLLM([_tool("locate_source", {"citation_id": "cit_missing_fields"})])
    state = ProductionAgent(
        _services("缺少字段", locate=lambda *a, **k: loc),
        TaskBudget(max_llm_calls=2),
        client=llm,
    ).run()
    assert state["status"] == "no_evidence"
    assert state.get("citations", []) == []
    assert state["tool_call_count"] == 1 and len(llm.calls) == 1


def test_final_answer_contradicting_authoritative_locate_result_is_replaced_with_safe_state(
    db_session,
):
    ids = _seed_with_citation(db_session, suffix="fr5")
    _write_version_file(db_session, ids)
    db_session.commit()
    llm = ScriptedLLM(
        [
            _tool("locate_source", {"citation_id": ids["citation_id"]}),
            _choice({"content": "定位完成，结束规划。"}),
            _choice({"content": "本次没有 tool 调用返回结果，无法确认文件当前是否仍可用。"}),
        ]
    )
    state = ProductionAgent(
        _real_locate_services(db_session, "请定位已有引用"), TaskBudget(), client=llm
    ).run()
    assert state["status"] == "degraded"
    assert state["degraded_reason"] == "source_status_conflict"
    assert state.get("citations", []) == [] and state["evidence_supported"] is False
    assert state["semantic_support"] == "not_checked"
    assert "没有 tool 调用返回结果" not in state["final_answer"]
    assert "file_available=true" in state["final_answer"]
    assert "semantic_support=not_checked" in state["final_answer"]
    diagnostic = state["diagnostics"][-1]
    assert diagnostic["code"] == "SOURCE_STATUS_CONFLICT"
    assert diagnostic["stage"] == "answer"
    assert diagnostic["action"] == "discarded_answer_then_backend_status"
    assert diagnostic["subtype"] in {"locate_result_denied", "file_available_conflict"}
