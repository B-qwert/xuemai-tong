"""Opt-in real local Ollama engineering test for fresh q014/q028 runtime IDs.

No real DeepSeek request is made. Results are engineering checks only and must
not be counted as formal experiment results.
"""

from __future__ import annotations

import os

import httpx
import pytest
from app.agent.production import AgentServices, ProductionAgent
from app.core import constants as C
from app.core.budget import TaskBudget
from app.core.config import settings
from app.experiments.fixed_rag import FixedRagRequest, run_fixed_rag
from app.llm.deepseek_client import DeepSeekClient
from app.rag.embedding import get_embedding_provider
from app.rag.retrieval.hybrid import retrieve
from pydantic import SecretStr

from tests.stage08_helpers import export_fresh_mapping, seed_d06_d07_runtime
from tests.unit.test_stage07_agent import ScriptedLLM, _choice, _tool

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.getenv("XUEMAI_TEST_OLLAMA") != "1",
        reason="真实本地 Ollama 集成测试需显式设置 XUEMAI_TEST_OLLAMA=1（不下载模型）",
    ),
]


@pytest.fixture(autouse=True)
def _isolated_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DOCUMENT_STORAGE_DIR", tmp_path / "storage" / "documents")


def test_real_ollama_fresh_d06_d07_scope_for_q014_q028_and_agent_fixed_rag(
    db_session, tmp_path, monkeypatch
):
    provider = get_embedding_provider()
    runtime = seed_d06_d07_runtime(
        db_session,
        tmp_path,
        provider=provider,
        collection_name="stage08_real_ollama",
    )
    mapping = export_fresh_mapping(db_session, runtime)
    assert set(mapping.q014_version_ids).isdisjoint(mapping.old_stage07_ids)
    assert mapping.q014_version_ids == (runtime.v1_id, runtime.v2_id)
    assert mapping.q028_version_ids == (runtime.v1_id,)

    default_hits, _ = retrieve(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        query=mapping.q014_question,
        top_n=10,
        provider=runtime.provider,
        store=runtime.store,
    )
    assert default_hits and {hit.version_id for hit in default_hits} == {runtime.v2_id}
    assert runtime.v1_id not in {hit.version_id for hit in default_hits}

    q014_hits, _ = retrieve(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        query=mapping.q014_question,
        top_n=10,
        include_history=True,
        version_ids=list(mapping.q014_version_ids),
        provider=runtime.provider,
        store=runtime.store,
    )
    assert {hit.version_id for hit in q014_hits} == set(mapping.q014_version_ids)

    q028_hits, _ = retrieve(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        query=mapping.q028_question,
        top_n=10,
        include_history=True,
        version_ids=list(mapping.q028_version_ids),
        provider=runtime.provider,
        store=runtime.store,
    )
    assert q028_hits and {hit.version_id for hit in q028_hits} == {runtime.v1_id}
    assert {hit.version_id for hit in q014_hits}.isdisjoint(
        {hit.version_id for hit in q028_hits} - {runtime.v1_id}
    )

    services = AgentServices(
        db=db_session,
        user_id=C.DEFAULT_USER_ID,
        semester_ids=[runtime.semester_id],
        course_ids=[runtime.course_id],
        include_history=True,
        version_ids=list(mapping.q028_version_ids),
        history=[],
    )
    services.retrieve = lambda db, **kwargs: retrieve(
        db, provider=runtime.provider, store=runtime.store, **kwargs
    )
    llm = ScriptedLLM(
        [
            _tool("search_knowledge", {"query": mapping.q028_question, "top_n": 10}),
            _choice({"content": "证据已足够。"}),
            _choice({"content": "索引的初步说明见第1版。[1]"}),
        ]
    )
    state = ProductionAgent(services, TaskBudget(), client=llm).run()
    assert state["status"] == "completed", state.get("error_code")
    assert state["citations"] == [1]
    assert {item["version_id"] for item in services.sources} == {runtime.v1_id}
    assert state["trusted_scope"]["version_ids"] == list(mapping.q028_version_ids)

    # Real DeepSeekClient object, but all HTTP is forced through MockTransport
    # and a fake test-only credential. Zero real DeepSeek calls.
    monkeypatch.setattr(settings, "DEEPSEEK_API_KEY", SecretStr("sk-FAKE-STAGE08-INTEGRATION"))
    captured: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        captured.append(json.loads(request.content.decode("utf-8")))
        payload = {
            "choices": [
                {
                    "message": {"role": "assistant", "content": "第1版与第2版对比见资料。[1]"},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        }
        return httpx.Response(200, json=payload)

    client = DeepSeekClient(
        budget=TaskBudget(max_llm_calls=1, max_tool_calls=0, max_retries=0),
        transport=httpx.MockTransport(handler),
    )
    fixed = run_fixed_rag(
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
    assert fixed.status == "succeeded", fixed.error_message
    assert {item.version_id for item in fixed.search_results} == set(mapping.q014_version_ids)
    assert fixed.scope.version_ids == list(mapping.q014_version_ids)
    assert fixed.citations and fixed.citations[0].semantic_support == "not_checked"
    assert fixed.cost is None and fixed.cost_status == "unavailable"
    assert fixed.llm_calls == 1 and fixed.http_request_count == 1
    assert len(captured) == 1
    assert captured[0]["temperature"] == 0.0
    assert client.audit and client.audit[0].ok is True
