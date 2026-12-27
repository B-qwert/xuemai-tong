"""Offline fixed-RAG adapter tests via real DeepSeekClient + MockTransport."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from app.agent.production import AgentServices, ProductionAgent
from app.core import constants as C
from app.core.budget import TaskBudget
from app.core.config import settings
from app.experiments import fixed_rag
from app.experiments.fixed_rag import FixedRagRequest, run_fixed_rag
from app.llm.deepseek_client import DeepSeekClient
from app.models import Semester
from app.rag.retrieval.hybrid import RetrievalError, retrieve
from pydantic import SecretStr, ValidationError

from tests.stage08_helpers import (
    Stage08Mapping,
    Stage08Runtime,
    export_fresh_mapping,
    seed_d06_d07_runtime,
)
from tests.unit.test_stage07_agent import ScriptedLLM, _choice, _tool


@pytest.fixture(autouse=True)
def _offline_key_and_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DOCUMENT_STORAGE_DIR", tmp_path / "storage" / "documents")
    # Fake test-only credential required by DeepSeekClient._api_key. All HTTP is
    # forced through MockTransport; no paid or network call can occur.
    monkeypatch.setattr(settings, "DEEPSEEK_API_KEY", SecretStr("sk-FAKE-STAGE08-OFFLINE"))


@pytest.fixture
def runtime(db_session, tmp_path) -> Stage08Runtime:
    return seed_d06_d07_runtime(db_session, tmp_path)


@pytest.fixture
def mapping(db_session, runtime) -> Stage08Mapping:
    return export_fresh_mapping(db_session, runtime)


def _model_response(
    content: str,
    *,
    finish_reason: str = "stop",
    prompt_tokens: int | None = 40,
    completion_tokens: int | None = 15,
    total_tokens: int | None = 55,
) -> dict[str, Any]:
    usage: dict[str, Any] = {}
    if prompt_tokens is not None:
        usage["prompt_tokens"] = prompt_tokens
    if completion_tokens is not None:
        usage["completion_tokens"] = completion_tokens
    if total_tokens is not None:
        usage["total_tokens"] = total_tokens
    return {
        "id": "mock-stage08",
        "model": settings.DEEPSEEK_MODEL,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": finish_reason,
            }
        ],
        "usage": usage,
    }


def _mock_client(
    handler,
    *,
    max_llm_calls: int = 1,
    batch_budget: Any | None = None,
) -> DeepSeekClient:
    return DeepSeekClient(
        budget=TaskBudget(
            max_llm_calls=max_llm_calls,
            max_tool_calls=0,
            max_retries=0,
            max_seconds=90,
        ),
        batch_budget=batch_budget,
        transport=httpx.MockTransport(handler),
    )


def test_fixed_rag_success_uses_real_scope_evidence_citation_and_budget(
    db_session, runtime, mapping
):
    captured: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json=_model_response("第1版与第2版均有说明。[1]"))

    task_budget = TaskBudget(max_llm_calls=1, max_tool_calls=0, max_retries=0)
    client = DeepSeekClient(budget=task_budget, transport=httpx.MockTransport(handler))
    result = run_fixed_rag(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        request=FixedRagRequest(
            question=mapping.q014_question,
            include_history=True,
            version_ids=list(mapping.q014_version_ids),
            top_n=10,
        ),
        client=client,
        provider=runtime.provider,
        store=runtime.store,
    )
    assert result.status == "succeeded", result.error_message
    assert result.citation_status == "valid"
    assert result.evidence_supported is True
    assert result.semantic_support == "not_checked"
    assert result.refused is False
    assert {item.version_id for item in result.search_results} == set(mapping.q014_version_ids)
    assert result.live_evidence_count == 2
    assert len(result.citations) == 1
    first = result.citations[0]
    cited_evidence = result.search_results[0]
    assert first.chunk_id == cited_evidence.chunk_id
    assert first.document_id == runtime.document_id
    assert first.version_id == cited_evidence.version_id
    assert first.version_id in mapping.q014_version_ids
    assert first.is_valid is True and first.file_available is True
    assert first.semantic_support == "not_checked"
    assert result.scope.version_ids == list(mapping.q014_version_ids)
    assert result.scope.mode == "explicit_history"
    assert result.llm_calls == 1 and result.http_request_count == 1
    assert result.tool_calls == 0 and result.retry_count == 0
    assert result.prompt_tokens == 40 and result.completion_tokens == 15
    assert result.total_tokens == 55
    assert result.cost is None and result.cost_status == "unavailable"
    assert task_budget.llm.used == 1
    assert len(client.audit) == 1 and client.audit[0].ok is True

    assert len(captured) == 1
    payload = captured[0]
    assert payload["model"] == settings.DEEPSEEK_MODEL
    assert payload["temperature"] == 0.0
    assert payload["max_tokens"] == 1500
    assert payload["thinking"] == {"type": "disabled"}
    assert "tools" not in payload
    assert payload["messages"][0]["role"] == "system"
    assert "<documents>" in payload["messages"][1]["content"]
    assert "semantic_support=not_checked" in payload["messages"][1]["content"]
    # Retrieval really contains both authorized versions; IDs were not authored
    # by the mock model, which only emitted a citation marker.
    assert runtime.v1_id in payload["messages"][1]["content"]
    assert runtime.v2_id in payload["messages"][1]["content"]


def test_fixed_rag_default_current_only_and_q028_single_history_version(
    db_session, runtime, mapping
):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_model_response("依据资料回答。[1]"))

    current = run_fixed_rag(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        request=FixedRagRequest(question=mapping.q014_question, top_n=10),
        client=_mock_client(handler),
        provider=runtime.provider,
        store=runtime.store,
    )
    assert current.status == "succeeded"
    assert current.scope.mode == "current_only"
    assert current.scope.version_ids == []
    assert {item.version_id for item in current.search_results} == {runtime.v2_id}
    assert runtime.v1_id not in {item.version_id for item in current.search_results}
    assert all(item.allow_historical is False for item in current.search_results)

    single = run_fixed_rag(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        request=FixedRagRequest(
            question=mapping.q028_question,
            include_history=True,
            version_ids=list(mapping.q028_version_ids),
            top_n=10,
        ),
        client=_mock_client(handler),
        provider=runtime.provider,
        store=runtime.store,
    )
    assert single.status == "succeeded"
    assert single.scope.version_ids == [runtime.v1_id]
    assert {item.version_id for item in single.search_results} == {runtime.v1_id}
    assert runtime.v2_id not in {item.version_id for item in single.search_results}
    assert all(item.allow_historical is True for item in single.search_results)
    assert all(c.version_id == runtime.v1_id for c in single.citations)


def test_fixed_rag_and_agent_compare_the_same_explicit_version_set(db_session, runtime, mapping):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_model_response("依据资料回答。[1]"))

    fixed = run_fixed_rag(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        request=FixedRagRequest(
            question=mapping.q014_question,
            include_history=True,
            version_ids=list(mapping.q014_version_ids),
            top_n=10,
        ),
        client=_mock_client(handler),
        provider=runtime.provider,
        store=runtime.store,
    )
    services = AgentServices(
        db=db_session,
        user_id=C.DEFAULT_USER_ID,
        semester_ids=[runtime.semester_id],
        course_ids=[runtime.course_id],
        include_history=True,
        version_ids=list(mapping.q014_version_ids),
        history=[],
    )
    services.retrieve = lambda db, **kwargs: retrieve(
        db, provider=runtime.provider, store=runtime.store, **kwargs
    )
    llm = ScriptedLLM(
        [
            _tool("search_knowledge", {"query": mapping.q014_question, "top_n": 10}),
            _choice({"content": "证据足够。"}),
            _choice({"content": "依据资料回答。[1]"}),
        ]
    )
    state = ProductionAgent(services, TaskBudget(), client=llm).run()
    assert state["status"] == "completed", state.get("error_code")
    agent_versions = {item["version_id"] for item in services.sources}
    fixed_versions = {item.version_id for item in fixed.search_results}
    assert agent_versions == fixed_versions == set(mapping.q014_version_ids)
    assert state["trusted_scope"]["version_ids"] == fixed.scope.version_ids


def test_fixed_rag_no_evidence_refuses_without_calling_model(db_session, runtime, monkeypatch):
    empty_semester = Semester(
        user_id=C.DEFAULT_USER_ID,
        name="stage08-empty-history-scope",
        academic_year="2021-2022",
        term_no=1,
    )
    db_session.add(empty_semester)
    db_session.commit()
    called = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        raise AssertionError("model must not be called when retrieval has no evidence")

    result = run_fixed_rag(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        request=FixedRagRequest(question="不存在证据的问题", semester_ids=[empty_semester.id]),
        client=_mock_client(handler),
        provider=runtime.provider,
        store=runtime.store,
    )
    assert called is False
    assert result.status == "degraded"
    assert result.refused is True
    assert result.citation_status == "none"
    assert result.citations == []
    assert result.evidence_supported is False
    assert result.error_kind == "no_evidence" and result.error_code == "NO_EVIDENCE"
    assert result.degraded_reason == "insufficient_evidence"
    assert result.llm_calls == 0 and result.http_request_count == 0
    assert result.answer and "不足" in result.answer


def test_fixed_rag_retrieval_failure_returns_typed_failure(
    db_session, runtime, mapping, monkeypatch
):
    def fail_retrieve(*args, **kwargs):
        raise RetrievalError("EMBEDDING_MODEL_UNAVAILABLE", "内部依赖不可用")

    monkeypatch.setattr(fixed_rag, "retrieve", fail_retrieve)

    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("model must not be called after retrieval failure")

    result = run_fixed_rag(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        request=FixedRagRequest(question=mapping.q014_question),
        client=_mock_client(handler),
        provider=runtime.provider,
        store=runtime.store,
    )
    assert result.status == "failed"
    assert result.error_kind == "retrieval_unavailable"
    assert result.error_code == "EMBEDDING_MODEL_UNAVAILABLE"
    assert result.error_recoverable is True
    assert result.answer is None and result.citations == []
    assert result.llm_calls == 0 and result.http_request_count == 0
    assert "内部依赖不可用" not in (result.error_message or "")


def test_fixed_rag_default_zero_budget_and_exhausted_budgets_make_no_http_request(
    db_session, runtime, mapping
):
    called: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        called.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json=_model_response("ok [1]"))

    request = FixedRagRequest(question=mapping.q014_question)
    default_blocked = run_fixed_rag(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        request=request,
        provider=runtime.provider,
        store=runtime.store,
    )
    assert default_blocked.status == "failed"
    assert default_blocked.error_kind == "not_authorized"
    assert default_blocked.error_code == "CALL_NOT_AUTHORIZED"
    assert default_blocked.llm_calls == 0 and default_blocked.http_request_count == 0
    assert called == []

    zero_task = run_fixed_rag(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        request=request,
        client=_mock_client(handler, max_llm_calls=0),
        provider=runtime.provider,
        store=runtime.store,
    )
    assert zero_task.status == "failed"
    assert zero_task.error_kind == "budget_exceeded"
    assert zero_task.llm_calls == 0 and zero_task.http_request_count == 0
    assert called == []

    exhausted = TaskBudget(max_llm_calls=1, max_tool_calls=0, max_retries=0)
    assert exhausted.llm.reserve() == 1
    exhausted_client = DeepSeekClient(budget=exhausted, transport=httpx.MockTransport(handler))
    denied = run_fixed_rag(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        request=request,
        client=exhausted_client,
        provider=runtime.provider,
        store=runtime.store,
    )
    assert denied.error_kind == "budget_exceeded"
    assert denied.llm_calls == 0 and denied.http_request_count == 0
    assert called == []


def test_fixed_rag_supports_independent_task_and_sqlite_batch_budgets(
    db_session, runtime, mapping, tmp_path
):
    from app.core.budget_store import SqliteBatchBudget

    batch = SqliteBatchBudget(
        batch_id="stage08-fixed-rag-test-batch",
        max_calls=1,
        state_file=tmp_path / "stage08-budget.sqlite3",
    )
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=_model_response("依据资料回答。[1]"))

    request = FixedRagRequest(question=mapping.q014_question)
    first = run_fixed_rag(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        request=request,
        budget=TaskBudget(max_llm_calls=1, max_tool_calls=0, max_retries=0),
        batch_budget=batch,
        transport=httpx.MockTransport(handler),
        provider=runtime.provider,
        store=runtime.store,
    )
    assert first.status == "succeeded"
    assert first.llm_calls == 1 and first.http_request_count == 1
    assert batch.used() == 1
    assert batch.snapshot()["failed_calls"] == 0

    second = run_fixed_rag(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        request=request,
        budget=TaskBudget(max_llm_calls=1, max_tool_calls=0, max_retries=0),
        batch_budget=batch,
        transport=httpx.MockTransport(handler),
        provider=runtime.provider,
        store=runtime.store,
    )
    assert second.status == "failed"
    assert second.error_kind == "budget_exceeded"
    assert second.llm_calls == 0 and second.http_request_count == 0
    assert calls == 1
    assert batch.used() == 1


def test_agent_can_also_use_an_independent_sqlite_batch_budget(
    db_session, runtime, mapping, tmp_path
):
    """Same controlled-client/batch path as fixed RAG; no separate counter."""
    from app.core.budget_store import SqliteBatchBudget

    batch = SqliteBatchBudget(
        batch_id="stage08-agent-independent-batch",
        max_calls=3,
        state_file=tmp_path / "stage08-agent-budget.sqlite3",
    )
    payloads: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode("utf-8"))
        payloads.append(payload)
        if "tools" in payload:
            planner_calls = sum(1 for item in payloads if "tools" in item)
            if planner_calls == 1:
                message: dict[str, Any] = {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "type": "function",
                            "function": {
                                "name": "search_knowledge",
                                "arguments": json.dumps(
                                    {
                                        "query": mapping.q014_question,
                                        "top_n": 10,
                                    },
                                    ensure_ascii=False,
                                ),
                            },
                        }
                    ],
                }
            else:
                message = {"role": "assistant", "content": "证据已足够，结束规划。"}
        else:
            message = {"role": "assistant", "content": "两版索引说明见资料。[1]"}
        return httpx.Response(
            200,
            json={
                "choices": [{"message": message, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            },
        )

    client = DeepSeekClient(
        budget=None,
        batch_budget=batch,
        transport=httpx.MockTransport(handler),
    )
    services = AgentServices(
        db=db_session,
        user_id=C.DEFAULT_USER_ID,
        semester_ids=[runtime.semester_id],
        course_ids=[runtime.course_id],
        include_history=True,
        version_ids=list(mapping.q014_version_ids),
        history=[],
    )
    services.retrieve = lambda db, **kwargs: retrieve(
        db, provider=runtime.provider, store=runtime.store, **kwargs
    )
    state = ProductionAgent(
        services,
        TaskBudget(max_llm_calls=3, max_tool_calls=6, max_retries=1),
        client=client,
    ).run()
    assert state["status"] == "completed", state.get("error_code")
    assert len(payloads) == 3
    assert all(item.get("temperature") == 0.0 for item in payloads)
    assert batch.used() == 3
    snapshot = batch.snapshot()
    assert snapshot["failed_calls"] == 0
    assert snapshot["input_tokens"] == 30
    assert snapshot["output_tokens"] == 15
    assert len(client.audit) == 3 and all(item.ok for item in client.audit)
    assert client.http_request_count == 3
    assert {item["version_id"] for item in services.sources} == set(mapping.q014_version_ids)


def test_fixed_rag_upstream_failure_and_length_truncation_are_budgeted(
    db_session, runtime, mapping
):
    request = FixedRagRequest(question=mapping.q014_question)
    failed_budget = TaskBudget(max_llm_calls=1, max_tool_calls=0, max_retries=0)
    failed_client = DeepSeekClient(
        budget=failed_budget,
        transport=httpx.MockTransport(lambda request: httpx.Response(500, json={"error": "bad"})),
    )
    failed = run_fixed_rag(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        request=request,
        client=failed_client,
        provider=runtime.provider,
        store=runtime.store,
    )
    assert failed.status == "failed"
    assert failed.error_kind == "upstream_error"
    assert failed.error_code == C.ERR_LLM_UNAVAILABLE
    assert failed.llm_calls == 1 and failed.http_request_count == 1
    assert failed.total_tokens is None and failed.prompt_tokens is None
    assert failed.cost is None
    assert failed_budget.llm.used == 1
    assert len(failed_client.audit) == 1 and failed_client.audit[0].ok is False

    trunc_budget = TaskBudget(max_llm_calls=1, max_tool_calls=0, max_retries=0)
    trunc_client = DeepSeekClient(
        budget=trunc_budget,
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                json=_model_response(
                    "未完成的截断草稿[1]",
                    finish_reason="length",
                    prompt_tokens=100,
                    completion_tokens=1500,
                    total_tokens=1600,
                ),
            )
        ),
    )
    truncated = run_fixed_rag(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        request=request,
        client=trunc_client,
        provider=runtime.provider,
        store=runtime.store,
    )
    assert truncated.status == "failed"
    assert truncated.error_kind == "model_output_truncated"
    assert truncated.error_code == "MODEL_OUTPUT_TRUNCATED"
    assert truncated.answer is None and truncated.citations == []
    assert truncated.llm_calls == 1 and truncated.http_request_count == 1
    assert truncated.total_tokens == 1600
    assert trunc_budget.llm.used == 1


def test_fixed_rag_invalid_uncited_mixed_and_empty_answers_never_look_successful(
    db_session, runtime, mapping
):
    request = FixedRagRequest(question=mapping.q014_question)

    def run_content(content: str, *, finish_reason: str = "stop"):
        client = DeepSeekClient(
            budget=TaskBudget(max_llm_calls=1, max_tool_calls=0, max_retries=0),
            transport=httpx.MockTransport(
                lambda req: httpx.Response(
                    200, json=_model_response(content, finish_reason=finish_reason)
                )
            ),
        )
        return run_fixed_rag(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            request=request,
            client=client,
            provider=runtime.provider,
            store=runtime.store,
        )

    invalid = run_content("这是虚构引用[99]。")
    assert invalid.status == "degraded"
    assert invalid.citations == []
    assert invalid.invalid_citations == ["E99"]
    assert invalid.citation_status == "invalid"
    assert invalid.evidence_supported is False
    assert invalid.error_kind == "citation_validation_failed"
    assert invalid.degraded_reason == "fallback_invalid_citations"
    assert "无法在当前资料中核实" in (invalid.answer or "")

    uncited = run_content("有证据但没有标注引用。")
    assert uncited.status == "degraded"
    assert uncited.citations == []
    assert uncited.citation_status == "none"
    assert uncited.evidence_supported is False
    assert uncited.degraded_reason == "fallback_uncited_answer"

    mixed = run_content("部分合法引用 [1]，另有虚构引用 [99]。")
    assert mixed.status == "degraded"
    assert mixed.citation_status == "mixed"
    assert mixed.invalid_citations == ["E99"]
    assert mixed.evidence_supported is False
    assert mixed.degraded_reason == "fallback_mixed_citations"
    assert all(c.is_valid and c.semantic_support == "not_checked" for c in mixed.citations)
    assert "[99]" not in (mixed.answer or "")

    empty = run_content("   ")
    assert empty.status == "failed"
    assert empty.error_kind == "empty_model_answer"
    assert empty.answer is None and empty.citations == []

    malformed_client = DeepSeekClient(
        budget=TaskBudget(max_llm_calls=1, max_tool_calls=0, max_retries=0),
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, json={"choices": [], "usage": {}})
        ),
    )
    malformed = run_fixed_rag(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        request=request,
        client=malformed_client,
        provider=runtime.provider,
        store=runtime.store,
    )
    assert malformed.status == "failed"
    assert malformed.error_kind == "invalid_model_response"
    assert malformed.total_tokens is None


def test_fixed_rag_request_validation_and_scope_errors_happen_before_model(
    db_session, runtime, tmp_path, second_user
):
    with pytest.raises(ValidationError):
        FixedRagRequest(question="q", include_history=True, version_ids=[])
    with pytest.raises(ValidationError):
        FixedRagRequest(question="q", include_history=False, version_ids=[runtime.v1_id])

    from app.core.exceptions import AppError

    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("model must not be called for invalid scope")

    with pytest.raises(AppError) as unknown:
        run_fixed_rag(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            request=FixedRagRequest(
                question="q", include_history=True, version_ids=["not-a-version"]
            ),
            client=_mock_client(handler),
            provider=runtime.provider,
            store=runtime.store,
        )
    assert unknown.value.code == C.ERR_VERSION_NOT_FOUND
    assert unknown.value.http_status == 404

    foreign = seed_d06_d07_runtime(
        db_session,
        tmp_path / "foreign-fixed",
        user_id=second_user.id,
        collection_name="stage08_foreign_fixed",
    )
    db_session.commit()
    with pytest.raises(AppError) as cross_user:
        run_fixed_rag(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            request=FixedRagRequest(
                question="q", include_history=True, version_ids=[foreign.v1_id]
            ),
            client=_mock_client(handler),
            provider=runtime.provider,
            store=runtime.store,
        )
    assert cross_user.value.code == C.ERR_VERSION_NOT_FOUND
    assert cross_user.value.http_status == 404
