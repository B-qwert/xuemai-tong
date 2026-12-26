"""Stage-08 round-02 real adapter tests (offline controlled transports only)."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from app.core.budget import TaskBudget, UpstreamCallError
from app.core.config import settings
from app.experiments.stage08_adapter import (
    ADAPTER_ID,
    EXP1,
    EXP2,
    EXP3,
    LeaderStage08Adapter,
)
from app.llm.deepseek_client import DeepSeekClient
from pydantic import SecretStr
from sqlalchemy.orm import Session

from tests.stage08_helpers import (
    Stage08Mapping,
    Stage08Runtime,
    export_fresh_mapping,
    load_query,
    seed_d06_d07_runtime,
)
from tests.unit.test_stage07_agent import ScriptedLLM, _choice, _tool


@pytest.fixture(autouse=True)
def _offline_key_and_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DOCUMENT_STORAGE_DIR", tmp_path / "storage" / "documents")
    monkeypatch.setattr(settings, "DEEPSEEK_API_KEY", SecretStr("sk-FAKE-STAGE08-OFFLINE"))


@pytest.fixture
def runtime(db_session, tmp_path) -> Stage08Runtime:
    return seed_d06_d07_runtime(db_session, tmp_path)


@pytest.fixture
def mapping(db_session, runtime) -> Stage08Mapping:
    return export_fresh_mapping(db_session, runtime)


def _mapping_chunk_types(mapping: Stage08Mapping) -> dict[str, str]:
    return {
        chunk["chunk_id"]: chunk["chunk_type"]
        for document in mapping.mapping["documents"]
        for chunk in document.get("chunks", [])
    }


def _history_query(mapping: Stage08Mapping, qid: str) -> dict[str, Any]:
    query = copy.deepcopy(load_query(qid))
    query["requires_explicit_history"] = True
    query["history_scope"] = {
        **query["history_scope"],
        "include_history": True,
        "version_ids": list(
            mapping.q014_version_ids if qid == "q014" else mapping.q028_version_ids
        ),
        "runtime_index_build_id": mapping.mapping["index_build_id"],
    }
    query["expected_answer_points"] = ["SENTINEL_EXPECTED_ANSWER_MUST_NOT_REACH_MODEL"]
    query["expected_evidence"] = ["SENTINEL_QREL_MUST_NOT_REACH_MODEL"]
    return query


def _package(tmp_path, runtime: Stage08Runtime, mapping: Stage08Mapping) -> tuple[Path, Path]:
    runtime_input = tmp_path / "runtime_input"
    runtime_input.mkdir(exist_ok=True)
    mapping_path = runtime_input / "runtime_chunk_map.json"
    mapping_path.write_text(json.dumps(mapping.mapping, ensure_ascii=False), encoding="utf-8")
    flattened = [
        {
            "chunk_id": chunk["chunk_id"],
            "version_id": document["version_id"],
            "file_id": document["file_id"],
        }
        for document in mapping.mapping["documents"]
        for chunk in document.get("chunks", [])
    ]
    export = {
        "schema_version": "stage08-runtime-state-v1",
        "provenance": "real_runtime",
        "read_only": True,
        "synthetic_test_only": False,
        "purpose": "engineering_validation_only",
        "index_build_id": mapping.mapping["index_build_id"],
        "collection": runtime.store.collection_name,
        "embedding": {
            "model": runtime.provider.model_name,
            "dimension": runtime.provider.dim,
        },
        "runtime_chunk_map_sha256": hashlib.sha256(mapping_path.read_bytes()).hexdigest(),
        "git_head": "test-fixture",
        "git_dirty": True,
        "chunks": flattened,
        "history_bindings": {
            "q014": {"version_ids": list(mapping.q014_version_ids)},
            "q028": {"version_ids": list(mapping.q028_version_ids)},
        },
    }
    export_path = runtime_input / "runtime_export.json"
    export_path.write_text(json.dumps(export, ensure_ascii=False), encoding="utf-8")
    return runtime_input, export_path


def _adapter(db_engine, runtime, mapping, tmp_path, *, client=None) -> LeaderStage08Adapter:
    runtime_input, export_path = _package(tmp_path, runtime, mapping)
    return LeaderStage08Adapter(
        session_factory=lambda: Session(bind=db_engine),
        provider=runtime.provider,
        store=runtime.store,
        client=client,
        runtime_export_path=export_path,
        mapping_path=runtime_input / "runtime_chunk_map.json",
    )


def _plan(*, group: str, adapter: LeaderStage08Adapter, runtime_input: Path) -> dict[str, Any]:
    return {
        "experiment_id": {"vector": EXP1, "fixed_rag": EXP2, "plain_retrieval": EXP3}.get(group),
        "adapter_id": ADAPTER_ID,
        "mode": "real",
        "runtime_input_dir": str(runtime_input),
        "runtime_export": str(adapter.runtime_export_path),
        "mapping_path": str(adapter.mapping_path),
        "retrieval_params": {"top_k": 10, "rrf_k": 60, "candidate_k": 20},
        "generation_params": {
            "temperature": 0.0,
            "max_tokens": 1500,
            "thinking": False,
        },
        "prompt_template_id": "stage08-shared-final-answer-v1",
    }


def _model_response(content: str) -> dict[str, Any]:
    return {
        "id": "mock-stage08-adapter",
        "model": settings.DEEPSEEK_MODEL,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 40, "completion_tokens": 15, "total_tokens": 55},
    }


def test_adapter_exp1_three_methods_use_real_child_rankings(db_engine, runtime, mapping, tmp_path):
    runtime_input, _ = _package(tmp_path, runtime, mapping)
    adapter = _adapter(db_engine, runtime, mapping, tmp_path)
    query = _history_query(mapping, "q014")
    types = _mapping_chunk_types(mapping)
    for group in ("vector", "bm25", "vector_bm25_rrf"):
        result = adapter.execute(
            query=query,
            group_id=group,
            plan=_plan(group=group, adapter=adapter, runtime_input=runtime_input),
            context={"qrels_by_query": {"q014": ["SENTINEL_CONTEXT_QREL"]}},
        )
        assert result["status"] == "ok", result.get("error")
        assert result["product_status"] == "succeeded"
        assert result["experiment_id"] == EXP1
        assert result["variant"] == group
        assert result["answer"] is None and result["citations"] is None
        assert result["llm_calls"] == 0 and result["http_calls"] == 0
        assert result["token_usage"]["source"] == "not_applicable_no_model_call"
        assert result["cost"]["amount"] == 0.0
        assert result["actual_model"] is None and result["prompt_template_id"] is None
        assert (
            result["retrieval_scope"]["mode"]
            == {
                "vector": "vector",
                "bm25": "bm25",
                "vector_bm25_rrf": "hybrid",
            }[group]
        )
        assert result["retrieval_scope"]["top_k"] == 10
        assert result["ranked_chunk_ids"], (group, result["retrieval_scope"])
        assert all(types[chunk_id] == "child" for chunk_id in result["ranked_chunk_ids"])
        assert set(result["ranked_doc_ids"]) <= {"D06", "D07"}
        assert result["retrieved_version_ids"]
        assert set(result["retrieved_version_ids"]) <= set(mapping.q014_version_ids)
        assert result["scope"] == {
            "include_history": True,
            "version_ids": list(mapping.q014_version_ids),
        }

    current_only = adapter.execute(
        query={"id": "qcurrent", "query": mapping.q014_question},
        group_id="vector",
        plan=_plan(group="vector", adapter=adapter, runtime_input=runtime_input),
        context={},
    )
    assert current_only["status"] == "ok", current_only.get("error")
    assert set(current_only["retrieved_version_ids"]) == {runtime.v2_id}


def test_adapter_exp2_fixed_real_mock_transport_and_no_sentinel_leak(
    db_engine, runtime, mapping, tmp_path
):
    runtime_input, _ = _package(tmp_path, runtime, mapping)
    captured: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request.content.decode("utf-8"))
        return httpx.Response(200, json=_model_response("第1版与第2版的说明不同。[1]"))

    client = DeepSeekClient(
        budget=TaskBudget(max_llm_calls=1, max_tool_calls=0, max_retries=0, max_seconds=90),
        transport=httpx.MockTransport(handler),
    )
    adapter = _adapter(db_engine, runtime, mapping, tmp_path, client=client)
    query = _history_query(mapping, "q014")
    result = adapter.execute(
        query=query,
        group_id="fixed_rag",
        plan=_plan(group="fixed_rag", adapter=adapter, runtime_input=runtime_input),
        context={"qrels_by_query": {"q014": ["SENTINEL_CONTEXT_QREL"]}},
    )
    assert result["status"] == "ok", result.get("error")
    assert result["product_status"] == "succeeded"
    assert result["experiment_id"] == EXP2
    assert result["answer"] and result["citations"]
    assert result["ranked_chunk_ids"]
    assert result["ranked_doc_ids"]
    assert result["retrieved_version_ids"]
    assert result["llm_calls"] == 1
    assert result["http_calls"] == 1
    assert result["token_usage"]["prompt_tokens"] == 40
    assert result["token_usage"]["completion_tokens"] == 15
    assert result["token_usage"]["total_tokens"] == 55
    assert result["cost"]["amount"] > 0
    assert result["cost"]["source"] == "estimated_from_tokens_at_configured_rates"
    assert result["actual_model"] == settings.DEEPSEEK_MODEL
    assert result["prompt_template_id"] == "stage08-shared-final-answer-v1"
    assert result["params"]["temperature"] == 0.0
    assert result["params"]["max_tokens"] == 1500
    assert "SENTINEL_QREL_MUST_NOT_REACH_MODEL" not in captured[0]
    assert "SENTINEL_EXPECTED_ANSWER_MUST_NOT_REACH_MODEL" not in captured[0]
    assert "SENTINEL_CONTEXT_QREL" not in captured[0]
    assert result["citations"][0]["document_id"] and result["citations"][0]["version_id"]


def test_adapter_exp2_agent_uses_limit_records_retrieval_and_does_not_read_qrels(
    db_engine, runtime, mapping, tmp_path
):
    runtime_input, _ = _package(tmp_path, runtime, mapping)
    query = _history_query(mapping, "q014")
    llm = ScriptedLLM(
        [
            _tool("search_knowledge", {"query": mapping.q014_question, "top_n": 20}),
            _choice({"content": "证据已足够。"}),
            _choice({"content": "版本一与版本二存在差异，见证据。[1]"}),
        ]
    )
    adapter = _adapter(db_engine, runtime, mapping, tmp_path, client=llm)
    result = adapter.execute(
        query=query,
        group_id="agent_rag",
        plan=_plan(group="agent_rag", adapter=adapter, runtime_input=runtime_input),
        context={"qrels_by_query": {"q014": ["SENTINEL_CONTEXT_QREL"]}},
    )
    assert result["status"] == "ok", result.get("error")
    assert result["product_status"] == "succeeded"
    assert result["experiment_id"] == EXP2
    assert result["answer"] and result["citations"]
    assert result["tool_calls"]
    assert result["retrieval_runs"]
    first_run = result["retrieval_runs"][0]
    assert first_run["tool"] == "search_knowledge"
    assert first_run["requested_top_n"] == 20
    assert first_run["effective_top_n"] == 10
    assert first_run["ranked_chunk_ids"]
    chunk_types = _mapping_chunk_types(mapping)
    assert all(chunk_types[chunk_id] == "child" for chunk_id in first_run["ranked_chunk_ids"])
    assert result["retrieved_version_ids"]
    assert result["evidence_count"] > 0
    assert 0 < result["evidence_context_chars"] <= 8000
    assert result["latency_ms"] >= 0
    assert result["actual_model"] == settings.DEEPSEEK_MODEL
    assert result["prompt_template_id"] == "stage08-shared-final-answer-v1"
    assert result["planner_prompt_template_id"] == "stage08-agent-planner-v1"
    assert result["params"]["agent_top_n_limit"] == 10
    assert len(llm.calls) >= 2
    for call in llm.calls:
        text = json.dumps(call["messages"], ensure_ascii=False)
        assert "SENTINEL_QREL_MUST_NOT_REACH_MODEL" not in text
        assert "SENTINEL_EXPECTED_ANSWER_MUST_NOT_REACH_MODEL" not in text
        assert "SENTINEL_CONTEXT_QREL" not in text


def test_adapter_formal_agent_does_not_retry_unknown_http_outcome(
    db_engine, runtime, mapping, tmp_path
):
    runtime_input, _ = _package(tmp_path, runtime, mapping)
    query = _history_query(mapping, "q014")
    llm = ScriptedLLM(
        [
            UpstreamCallError("synthetic unknown outcome without status code"),
            _tool("search_knowledge", {"query": "不应自动重放未知结果"}),
            _choice({"content": "不应调用[1]。"}),
        ]
    )
    adapter = _adapter(db_engine, runtime, mapping, tmp_path, client=llm)
    result = adapter.execute(
        query=query,
        group_id="agent_rag",
        plan=_plan(group="agent_rag", adapter=adapter, runtime_input=runtime_input),
        context={"qrels_by_query": {"q014": ["SENTINEL_CONTEXT_QREL"]}},
    )
    assert result["status"] != "ok"
    assert result["product_status"] != "succeeded"
    assert result["retry_count"] == 0
    assert result["llm_calls"] == 1
    assert len(llm.calls) == 1


def test_adapter_exp3_plain_and_trace_share_base_ranking_but_not_timeline_fields(
    db_engine, runtime, mapping, tmp_path
):
    runtime_input, _ = _package(tmp_path, runtime, mapping)
    adapter = _adapter(db_engine, runtime, mapping, tmp_path)
    query = {
        "id": "q001",
        "query": str(load_query("q001")["query"]),
        "expected_answer_points": ["SENTINEL_EXPECTED_ANSWER_MUST_NOT_REACH_MODEL"],
    }
    plain = adapter.execute(
        query=query,
        group_id="plain_retrieval",
        plan=_plan(group="plain_retrieval", adapter=adapter, runtime_input=runtime_input),
        context={"qrels_by_query": {"q001": ["SENTINEL_CONTEXT_QREL"]}},
    )
    trace = adapter.execute(
        query=query,
        group_id="cross_semester_trace",
        plan=_plan(group="cross_semester_trace", adapter=adapter, runtime_input=runtime_input),
        context={"qrels_by_query": {"q001": ["SENTINEL_CONTEXT_QREL"]}},
    )
    assert plain["status"] == "ok" and trace["status"] == "ok"
    assert plain["experiment_id"] == trace["experiment_id"] == EXP3
    assert plain["ranked_chunk_ids"] == trace["ranked_chunk_ids"]
    assert plain["ranked_doc_ids"] == trace["ranked_doc_ids"]
    assert plain["retrieved_version_ids"] == trace["retrieved_version_ids"]
    assert plain["scope"] == trace["scope"]
    assert plain["trace_status"] == "not_applicable"
    assert plain["trace"] is None and plain["timeline"] is None
    assert plain["earliest_observable_semester"] is None
    assert plain["extra_evidence_chunk_ids"] == []
    assert trace["trace_status"] == "available"
    assert trace["trace"] is not None
    assert isinstance(trace["timeline"], list)
    assert isinstance(trace["extra_evidence_version_ids"], list)
    assert trace["llm_calls"] == 0 and plain["llm_calls"] == 0
    assert trace["token_usage"]["source"] == "not_applicable_no_model_call"
    assert trace["answer"] is None and trace["citations"] is None


def test_adapter_invalid_plan_fails_closed_without_calling_store_or_building_a_result(
    db_engine, runtime, mapping, tmp_path
):
    runtime_input, _ = _package(tmp_path, runtime, mapping)
    adapter = _adapter(db_engine, runtime, mapping, tmp_path)
    plan = _plan(group="fixed_rag", adapter=adapter, runtime_input=runtime_input)
    plan["retrieval_params"]["top_k"] = 15
    result = adapter.execute(
        query=_history_query(mapping, "q014"),
        group_id="fixed_rag",
        plan=plan,
        context={},
    )
    assert result["status"] == "failed" and result["execution_status"] == "failed"
    assert result["error_code"] == "ADAPTER_INPUT_ERROR"
    assert result["llm_calls"] == 0 and result["http_calls"] == 0
