"""Stage-08 /chat and /chat/stream trusted explicit-history API behavior."""

from __future__ import annotations

import json
from typing import Any

import pytest
from app.core import constants as C
from app.core.config import settings
from app.models import AgentRun, ChatMessage, DocumentVersion, User
from app.utils.time import utc_now_iso
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from tests.conftest import SECOND_USER_ID, SECOND_USERNAME
from tests.stage08_helpers import (
    Stage08Mapping,
    Stage08Runtime,
    export_fresh_mapping,
    seed_d06_d07_runtime,
)
from tests.unit.test_stage07_agent import ScriptedLLM, _choice, _tool


@pytest.fixture
def env(api_client, db_engine, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DOCUMENT_STORAGE_DIR", tmp_path / "storage" / "documents")
    factory = sessionmaker(bind=db_engine)
    with factory() as session:
        runtime = seed_d06_d07_runtime(session, tmp_path)
        mapping = export_fresh_mapping(session, runtime)
        now = utc_now_iso()
        session.add(
            User(
                id=SECOND_USER_ID,
                username=SECOND_USERNAME,
                password_hash=None,
                display_name="stage08 foreign user",
                is_active=1,
                created_at=now,
                updated_at=now,
            )
        )
        session.commit()
        foreign = seed_d06_d07_runtime(
            session,
            tmp_path / "foreign",
            user_id=SECOND_USER_ID,
            collection_name="stage08_foreign_api",
        )
        session.commit()
    # The production retrieval/verify functions resolve this shared adapter;
    # tests point it at the isolated persistent Chroma store built above.
    monkeypatch.setattr("app.rag.indexing.service.get_vector_store", lambda: runtime.store)
    monkeypatch.setattr("app.rag.retrieval.hybrid.get_vector_store", lambda: runtime.store)
    monkeypatch.setattr("app.rag.retrieval.hybrid.get_embedding_provider", lambda: runtime.provider)
    holder: dict[str, Any] = {}
    monkeypatch.setattr("app.api.v1.chat._client", lambda: holder.get("llm"))
    return {
        "client": api_client,
        "factory": factory,
        "runtime": runtime,
        "mapping": mapping,
        "foreign": foreign,
        "llm": holder,
    }


def _q014_llm(answer: str = "版本对比证据见资料。[1]") -> ScriptedLLM:
    return _history_llm(_q014_question(), answer)


def _q028_llm(answer: str = "第1版索引初步说明见资料。[1]") -> ScriptedLLM:
    return _history_llm(_q028_question(), answer)


def _history_llm(question: str, answer: str) -> ScriptedLLM:
    return ScriptedLLM(
        [
            _tool("search_knowledge", {"query": question, "top_n": 10}),
            _choice({"content": "证据已足够。"}),
            _choice({"content": answer}),
        ]
    )


def _q014_question() -> str:
    from tests.stage08_helpers import load_query

    return str(load_query("q014")["query"])


def _q028_question() -> str:
    from tests.stage08_helpers import load_query

    return str(load_query("q028")["query"])


def _sse_events(text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    event_name: str | None = None
    for line in text.splitlines():
        if line.startswith("event: "):
            event_name = line[len("event: ") :].strip()
        elif line.startswith("data: ") and event_name is not None:
            events.append((event_name, json.loads(line[len("data: ") :])))
            event_name = None
    return events


def _history_request(mapping: Stage08Mapping, qid: str, **extra: Any) -> dict[str, Any]:
    if qid == "q014":
        question, version_ids = mapping.q014_question, list(mapping.q014_version_ids)
    else:
        question, version_ids = mapping.q028_question, list(mapping.q028_version_ids)
    return {
        "question": question,
        "include_history": True,
        "version_ids": version_ids,
        **extra,
    }


def test_chat_sync_and_run_persistence_echo_the_same_trusted_scope(env):
    mapping: Stage08Mapping = env["mapping"]
    env["llm"]["llm"] = _q014_llm()
    response = env["client"].post("/api/v1/chat", json=_history_request(mapping, "q014"))
    assert response.status_code == 200, response.text
    body = response.json()
    expected_scope = {
        "include_history": True,
        "version_ids": list(mapping.q014_version_ids),
    }
    assert body["scope"] == expected_scope
    assert body["agent_run"]["scope"] == expected_scope
    assert body["agent_run"]["status"] == "succeeded"
    assert body["assistant_message"]["status"] == "completed"
    assert body["assistant_message"]["agent_run_id"] == body["run_id"]
    assert body["assistant_message"]["citations"]
    assert body["citations"]
    citation = body["citations"][0]
    assert citation["version"]["id"] in mapping.q014_version_ids
    assert citation["chunk_id"]
    assert citation["quote"]
    assert citation["is_valid"] is True
    assert citation["file_available"] is True
    assert citation["semantic_support"] == "not_checked"
    assert body["assistant_message"]["semantic_support"] == "not_checked"

    run_response = env["client"].get(f"/api/v1/agent/runs/{body['run_id']}")
    assert run_response.status_code == 200
    assert run_response.json()["scope"] == expected_scope
    assert run_response.json()["status"] == "succeeded"

    detail = env["client"].get(f"/api/v1/sessions/{body['session_id']}")
    assert detail.status_code == 200
    messages = detail.json()["messages"]
    assert len(messages) == 2
    assert messages[1]["id"] == body["assistant_message"]["id"]
    assert messages[1]["status"] == body["assistant_message"]["status"]
    assert messages[1]["content"] == body["assistant_message"]["content"]
    assert [item["citation_id"] for item in messages[1]["citations"]] == [
        item["citation_id"] for item in body["assistant_message"]["citations"]
    ]
    with env["factory"]() as session:
        run = session.get(AgentRun, body["run_id"])
        assert run is not None
        stored_plan = json.loads(run.plan_json)
        assert stored_plan["scope"] == expected_scope
        assert stored_plan["trust"]["semantic_support"] == "not_checked"
        assert run.status == "succeeded"


def test_chat_stream_scope_events_exactly_one_done_and_identical_persistence(env):
    mapping: Stage08Mapping = env["mapping"]
    env["llm"]["llm"] = _q028_llm()
    response = env["client"].post("/api/v1/chat/stream", json=_history_request(mapping, "q028"))
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    events = _sse_events(response.text)
    names = [name for name, _data in events]
    assert names[0] == "agent_start"
    assert names.count("done") == 1
    assert names[-1] == "done"
    assert names.count("agent_start") == 1
    assert names.count("error") == 0

    expected_scope = {
        "include_history": True,
        "version_ids": list(mapping.q028_version_ids),
    }
    start = events[0][1]
    assert start["scope"] == expected_scope
    retrievals = [data for name, data in events if name == "retrieval_result"]
    assert retrievals
    assert all(data["scope"] == expected_scope for data in retrievals)
    assert all(data["filters"]["include_history"] is True for data in retrievals)
    assert all(
        data["filters"]["version_ids"] == list(mapping.q028_version_ids) for data in retrievals
    )
    done = events[-1][1]
    assert done["status"] == "succeeded" and done["degraded"] is False
    answer = "".join(data["delta"] for name, data in events if name == "answer_delta")
    assert answer
    assert done["citation_status"] == "valid"
    done_citations = [data for name, data in events if name == "citation"]
    assert done_citations
    assert all(data["version_id"] in mapping.q028_version_ids for data in done_citations)
    assert all(data["semantic_support"] == "not_checked" for data in done_citations)

    persisted = env["client"].get(f"/api/v1/sessions/{start['session_id']}")
    assert persisted.status_code == 200
    assistant = persisted.json()["messages"][-1]
    assert assistant["id"] == done["message_id"]
    assert assistant["status"] == "completed"
    assert assistant["content"] == answer
    assert assistant["token_count"] == done["total_tokens"]
    assert [c["citation_id"] for c in assistant["citations"]] == [
        c["citation_id"] for c in done_citations
    ]
    run = env["client"].get(f"/api/v1/agent/runs/{start['run_id']}").json()
    assert run["status"] == "succeeded"
    assert run["scope"] == expected_scope
    assert run["assistant_message_id"] == assistant["id"]


def test_multiturn_session_never_inherits_previous_history_scope(env):
    runtime: Stage08Runtime = env["runtime"]
    mapping: Stage08Mapping = env["mapping"]
    # First turn explicitly allows only historical v1.
    env["llm"]["llm"] = _q028_llm("第一轮第1版。[1]")
    first = env["client"].post("/api/v1/chat", json=_history_request(mapping, "q028")).json()
    assert first["agent_run"]["scope"]["include_history"] is True
    assert first["citations"][0]["version"]["id"] == runtime.v1_id
    session_id = first["session_id"]

    # The next request has neither field. It must be current-only and must not
    # read the prior message's scope/metadata as authorization.
    env["llm"]["llm"] = ScriptedLLM(
        [
            _tool("search_knowledge", {"query": mapping.q028_question, "top_n": 10}),
            _choice({"content": "证据已足够。"}),
            _choice({"content": "第二轮只按当前版本回答。[1]"}),
        ]
    )
    second = (
        env["client"]
        .post(
            "/api/v1/chat",
            json={"session_id": session_id, "question": mapping.q028_question},
        )
        .json()
    )
    assert second["session_id"] == session_id
    assert second["scope"] == {"include_history": False, "version_ids": []}
    assert second["agent_run"]["scope"] == {"include_history": False, "version_ids": []}
    assert second["assistant_message"]["status"] == "completed"
    assert second["citations"]
    assert {c["version"]["id"] for c in second["citations"]} == {runtime.v2_id}
    assert runtime.v1_id not in {c["version"]["id"] for c in second["citations"]}
    with env["factory"]() as session:
        run = session.get(AgentRun, second["run_id"])
        assert run is not None and json.loads(run.plan_json)["scope"] == {
            "include_history": False,
            "version_ids": [],
        }


@pytest.mark.parametrize(
    ("overrides", "status", "code"),
    [
        ({"include_history": True, "version_ids": None}, 400, "VALIDATION_ERROR"),
        ({"include_history": True, "version_ids": []}, 400, "VALIDATION_ERROR"),
        ({"include_history": False, "version_ids": ["placeholder"]}, 400, "VALIDATION_ERROR"),
    ],
)
def test_chat_rejects_contradictory_history_params_before_persistence(env, overrides, status, code):
    def unexpected_client():
        raise AssertionError("LLM must not be authorized before request validation")

    # _client is replaced per request in the env fixture, so point it to a
    # failing callable just for this test.
    import app.api.v1.chat as chat_api

    original = chat_api._client
    chat_api._client = unexpected_client
    try:
        with env["factory"]() as session:
            runs_before = session.scalar(select(func.count(AgentRun.id)))
            messages_before = session.scalar(select(func.count(ChatMessage.id)))
        response = env["client"].post("/api/v1/chat", json={"question": "参数校验", **overrides})
        assert response.status_code == status, response.text
        assert response.json()["error"]["code"] == code
        assert set(response.json()["error"]) == {"code", "message", "details", "request_id"}
        details = response.json()["error"]["details"]
        assert details["field"] == "version_ids"
        assert details["reason_code"] == "request_validation_error"
        with env["factory"]() as session:
            assert session.scalar(select(func.count(AgentRun.id))) == runs_before
            assert session.scalar(select(func.count(ChatMessage.id))) == messages_before
    finally:
        chat_api._client = original


def test_chat_and_stream_reject_unknown_cross_user_foreign_and_out_of_scope_versions(
    env, monkeypatch
):
    mapping: Stage08Mapping = env["mapping"]
    runtime: Stage08Runtime = env["runtime"]
    foreign: Stage08Runtime = env["foreign"]

    class NeverClient:
        _allow_direct = True

        def chat(self, *args, **kwargs):
            raise AssertionError("scope validation must happen before model calls")

    monkeypatch.setattr("app.api.v1.chat._client", lambda: NeverClient())
    with env["factory"]() as session:
        runs_before = session.scalar(select(func.count(AgentRun.id)))
        messages_before = session.scalar(select(func.count(ChatMessage.id)))
        assert runs_before == 0 and messages_before == 0

    bad_payloads = [
        (
            {"include_history": True, "version_ids": ["not-a-real-version"]},
            404,
            "VERSION_NOT_FOUND",
        ),
        (
            {"include_history": True, "version_ids": [foreign.v1_id]},
            404,
            "VERSION_NOT_FOUND",
        ),
        (
            {
                "include_history": True,
                "version_ids": [runtime.v1_id],
                "course_ids": ["not-a-real-course"],
            },
            400,
            "VALIDATION_ERROR",
        ),
    ]
    for overrides, status, code in bad_payloads:
        for path in ("/api/v1/chat", "/api/v1/chat/stream"):
            response = env["client"].post(
                path, json={"question": mapping.q028_question, **overrides}
            )
            assert response.status_code == status, (path, response.text)
            assert response.headers["content-type"].startswith("application/json")
            error = response.json()["error"]
            assert error["code"] == code
            assert set(error) == {"code", "message", "details", "request_id"}
            assert "not-a-real-version" not in error["message"]
            assert foreign.v1_id not in error["message"]
    with env["factory"]() as session:
        assert session.scalar(select(func.count(AgentRun.id))) == 0
        assert session.scalar(select(func.count(ChatMessage.id))) == 0


def test_chat_rejects_nonready_and_out_of_semester_scope_with_unified_error(env, monkeypatch):
    mapping: Stage08Mapping = env["mapping"]
    runtime: Stage08Runtime = env["runtime"]
    monkeypatch.setattr("app.api.v1.chat._client", lambda: None)
    from app.models import Semester

    with env["factory"]() as session:
        version = session.get(DocumentVersion, runtime.v1_id)
        assert version is not None
        version.status = C.DocumentStatus.EMBEDDING.value
        session.commit()
    payload = _history_request(mapping, "q028")
    response = env["client"].post("/api/v1/chat", json=payload)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    with env["factory"]() as session:
        assert session.scalar(select(func.count(AgentRun.id))) == 0
        assert session.scalar(select(func.count(ChatMessage.id))) == 0

    # Restore availability, then send a valid existing semester that does not
    # own the requested version; this is a request-scope conflict, not a reset.
    with env["factory"]() as session:
        version = session.get(DocumentVersion, runtime.v1_id)
        assert version is not None
        version.status = C.DocumentStatus.READY.value
        other = Semester(
            user_id=C.DEFAULT_USER_ID,
            name="stage08-api-conflict-sem",
            academic_year="2020-2021",
            term_no=1,
        )
        session.add(other)
        session.commit()
        other_id = other.id
    payload = {
        **_history_request(mapping, "q028"),
        "semester_ids": [other_id],
    }
    response = env["client"].post("/api/v1/chat", json=payload)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    with env["factory"]() as session:
        assert session.scalar(select(func.count(AgentRun.id))) == 0
        assert session.scalar(select(func.count(ChatMessage.id))) == 0


def test_chat_and_stream_valid_history_without_paid_client_fail_closed_with_scope(env, monkeypatch):
    mapping: Stage08Mapping = env["mapping"]
    monkeypatch.setattr("app.api.v1.chat._client", lambda: None)
    sync = env["client"].post("/api/v1/chat", json=_history_request(mapping, "q028"))
    assert sync.status_code == 200
    body = sync.json()
    assert body["agent_run"]["status"] == "failed"
    assert body["assistant_message"]["status"] == "failed"
    assert body["scope"]["version_ids"] == list(mapping.q028_version_ids)
    assert body["agent_run"]["scope"] == body["scope"]
    assert body["citations"] == []
    # The blocked Agent attempt is still reserved before the client refuses;
    # llm_call_count is the charged TaskBudget slot, not a network counter.
    assert body["agent_run"]["llm_call_count"] == 1

    stream = env["client"].post("/api/v1/chat/stream", json=_history_request(mapping, "q028"))
    events = _sse_events(stream.text)
    assert events[0][0] == "agent_start"
    assert events[0][1]["scope"] == body["scope"]
    assert [name for name, _ in events].count("done") == 1
    assert events[-1][0] == "done"
    assert events[-1][1]["status"] == "failed"
    assert events[-1][1]["degraded"] is True
    assert events[-1][1]["scope"] == body["scope"]
    stored = env["client"].get(f"/api/v1/agent/runs/{events[0][1]['run_id']}").json()
    assert stored["scope"] == body["scope"]
    assert stored["status"] == "failed"


def test_search_api_uses_the_same_strict_history_validation(env):
    runtime: Stage08Runtime = env["runtime"]
    mapping: Stage08Mapping = env["mapping"]
    foreign: Stage08Runtime = env["foreign"]
    client = env["client"]

    default = client.post("/api/v1/search", json={"query": mapping.q014_question, "top_n": 10})
    assert default.status_code == 200
    assert {item["version"]["id"] for item in default.json()["results"]} == {runtime.v2_id}

    q028 = client.post(
        "/api/v1/search",
        json={
            "query": mapping.q028_question,
            "top_n": 10,
            "include_history": True,
            "version_ids": list(mapping.q028_version_ids),
        },
    )
    assert q028.status_code == 200
    assert {item["version"]["id"] for item in q028.json()["results"]} == {runtime.v1_id}

    contradictory = client.post(
        "/api/v1/search",
        json={
            "query": mapping.q014_question,
            "include_history": False,
            "version_ids": [runtime.v1_id],
        },
    )
    assert contradictory.status_code == 400
    assert contradictory.json()["error"]["code"] == "VALIDATION_ERROR"

    foreign_response = client.post(
        "/api/v1/search",
        json={
            "query": mapping.q014_question,
            "include_history": True,
            "version_ids": [foreign.v1_id],
        },
    )
    assert foreign_response.status_code == 404
    assert foreign_response.json()["error"]["code"] == "VERSION_NOT_FOUND"
    assert foreign_response.json()["error"]["details"]["field"] == "version_ids"
    assert foreign_response.json()["error"]["details"]["reason_code"] == "version_not_found"
    assert foreign.v1_id not in foreign_response.json()["error"]["message"]


def test_round2_run_persists_requested_scope_filters_and_retrieved_versions(env):
    runtime: Stage08Runtime = env["runtime"]
    mapping: Stage08Mapping = env["mapping"]
    env["llm"]["llm"] = _q014_llm("版本差异见证据。[1]")
    response = env["client"].post(
        "/api/v1/chat",
        json=_history_request(mapping, "q014", doc_types=["note"]),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    expected_scope = {
        "include_history": True,
        "version_ids": list(mapping.q014_version_ids),
    }
    run = body["agent_run"]
    assert body["scope"] == expected_scope
    assert run["scope"] == expected_scope
    assert run["requested_scope"] == expected_scope
    assert run["requested_filters"] == {
        "semester_ids": [],
        "course_ids": [],
        "doc_types": ["note"],
    }
    retrieved = run["retrieved_version_ids"]
    assert retrieved and set(retrieved) <= set(expected_scope["version_ids"])
    assert body["assistant_message"]["status"] == "completed"
    assert body["citations"]
    for detail in body["citations"]:
        assert detail["version"]["is_current"] == (detail["version"]["id"] == runtime.v2_id)
    for summary in body["assistant_message"]["citations"]:
        assert summary["is_current"] == (summary["version_id"] == runtime.v2_id)
    document_citations = env["client"].get(f"/api/v1/documents/{runtime.document_id}/citations")
    assert document_citations.status_code == 200, document_citations.text
    doc_items = document_citations.json()["items"]
    assert doc_items
    assert all(item["is_current"] == (item["version_id"] == runtime.v2_id) for item in doc_items)

    fetched = env["client"].get(f"/api/v1/agent/runs/{body['run_id']}").json()
    assert fetched["requested_scope"] == expected_scope
    assert fetched["requested_filters"] == run["requested_filters"]
    assert fetched["retrieved_version_ids"] == retrieved
    with env["factory"]() as session:
        stored = session.get(AgentRun, body["run_id"])
        assert stored is not None
        plan = json.loads(stored.plan_json)
        assert plan["requested_scope"] == expected_scope
        assert plan["requested_filters"]["doc_types"] == ["note"]
        assert plan["retrieved_version_ids"] == retrieved

        # Old records without the new plan keys remain readable but unknown
        # semantics are null/None, never inferred as current-only.
        stored.plan_json = json.dumps(
            {"scope": expected_scope, "plan": [], "trust": {}}, ensure_ascii=False
        )
        session.commit()
    old = env["client"].get(f"/api/v1/agent/runs/{body['run_id']}").json()
    assert old["scope"] == expected_scope
    assert old["requested_scope"] is None
    assert old["requested_filters"] is None
    assert old["retrieved_version_ids"] is None


def test_round2_stream_done_scope_and_retrieved_versions(env):
    runtime: Stage08Runtime = env["runtime"]
    mapping: Stage08Mapping = env["mapping"]
    env["llm"]["llm"] = _q028_llm("第1版说明见证据。[1]")
    response = env["client"].post("/api/v1/chat/stream", json=_history_request(mapping, "q028"))
    assert response.status_code == 200, response.text
    events = _sse_events(response.text)
    names = [name for name, _ in events]
    assert names[0] == "agent_start"
    assert names.count("done") == 1 and names[-1] == "done"
    expected_scope = {
        "include_history": True,
        "version_ids": list(mapping.q028_version_ids),
    }
    done = events[-1][1]
    assert done["status"] == "succeeded"
    assert done["scope"] == expected_scope
    retrievals = [data for name, data in events if name == "retrieval_result"]
    assert (retrieved := [data["retrieved_version_ids"] for data in retrievals])
    for data in retrievals:
        assert data["scope"] == expected_scope
        assert set(data["retrieved_version_ids"]) <= set(expected_scope["version_ids"])
        assert data["top_k"] == 10 and data["requested_top_n"] == 10
    assert any(runtime.v1_id in versions for versions in retrieved)
    citations = [data for name, data in events if name == "citation"]
    assert citations and all(item["is_current"] is False for item in citations)
    run = env["client"].get(f"/api/v1/agent/runs/{events[0][1]['run_id']}").json()
    assert run["requested_scope"] == expected_scope
    assert run["scope"] == expected_scope
    assert run["retrieved_version_ids"]
    assert len(run["retrieved_version_ids"]) == len(set(run["retrieved_version_ids"]))


def test_round2_degraded_done_scope_is_present_and_not_a_trust_badge(env):
    mapping: Stage08Mapping = env["mapping"]
    env["llm"]["llm"] = _history_llm(_q028_question(), "未附引用标记的回答。")
    response = env["client"].post("/api/v1/chat/stream", json=_history_request(mapping, "q028"))
    assert response.status_code == 200, response.text
    events = _sse_events(response.text)
    names = [name for name, _ in events]
    assert names[0] == "agent_start"
    assert names.count("done") == 1 and names[-1] == "done"
    assert names.count("error") == 0
    done = events[-1][1]
    assert done["status"] == "degraded" and done["degraded"] is True
    assert done["scope"] == {
        "include_history": True,
        "version_ids": list(mapping.q028_version_ids),
    }
    run = env["client"].get(f"/api/v1/agent/runs/{events[0][1]['run_id']}").json()
    assert run["status"] == "degraded"
    assert run["requested_scope"] == run["scope"] == done["scope"]


def test_round2_worker_exception_done_scope_and_initial_request_persistence(env, monkeypatch):
    mapping: Stage08Mapping = env["mapping"]

    def boom(*args, **kwargs):
        raise RuntimeError("injected worker failure")

    monkeypatch.setattr("app.services.chat_service._execute", boom)
    response = env["client"].post("/api/v1/chat/stream", json=_history_request(mapping, "q028"))
    assert response.status_code == 200, response.text
    events = _sse_events(response.text)
    names = [name for name, _ in events]
    assert names[0] == "agent_start"
    assert names.count("done") == 1 and names[-1] == "done"
    errors = [data for name, data in events if name == "error"]
    assert errors and errors[-1]["code"] == "INTERNAL_ERROR"
    done = events[-1][1]
    expected_scope = {
        "include_history": True,
        "version_ids": list(mapping.q028_version_ids),
    }
    assert done["status"] == "failed"
    assert done["scope"] == expected_scope
    run = env["client"].get(f"/api/v1/agent/runs/{events[0][1]['run_id']}").json()
    assert run["status"] == "failed"
    assert run["scope"] == expected_scope
    # Initial placeholder included the request data; no later stage needed.
    assert run["requested_scope"] == expected_scope
    assert run["requested_filters"] == {
        "semester_ids": [],
        "course_ids": [],
        "doc_types": [],
    }
    assert run["retrieved_version_ids"] == []


def test_round2_whitespace_version_id_is_a_400_validation_error_before_persistence(env):
    with env["factory"]() as session:
        runs_before = session.scalar(select(func.count(AgentRun.id)))
        messages_before = session.scalar(select(func.count(ChatMessage.id)))
    response = env["client"].post(
        "/api/v1/chat",
        json={"question": "空白版本标识", "include_history": True, "version_ids": ["   "]},
    )
    assert response.status_code == 400, response.text
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert error["details"]["field"] == "version_ids"
    assert error["details"]["reason_code"] == "request_validation_error"
    with env["factory"]() as session:
        assert session.scalar(select(func.count(AgentRun.id))) == runs_before
        assert session.scalar(select(func.count(ChatMessage.id))) == messages_before
