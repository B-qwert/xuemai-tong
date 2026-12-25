"""Stage-08 trusted explicit-history scope: validation, tools and q014/q028."""

from __future__ import annotations

import json

import pytest
from app.agent.production import AgentServices, ProductionAgent, SearchInput
from app.core import constants as C
from app.core.budget import TaskBudget
from app.core.config import settings
from app.models import (
    ChatMessage,
    ChatSession,
    Citation,
    Course,
    Document,
    DocumentVersion,
    Semester,
)
from app.rag.citation.service import create_citation_at_index, live_evidence
from app.rag.retrieval.history_scope import (
    HistoryScopeError,
    normalize_history_scope,
    resolve_history_scope,
)
from app.rag.retrieval.hybrid import RetrievalError, retrieve
from app.schemas.chat import ChatRequest
from app.schemas.search import SearchRequest
from app.services.runtime_chunk_export import CONTRACT_NAME_V3
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.stage08_helpers import (
    Stage08Mapping,
    Stage08Runtime,
    export_fresh_mapping,
    seed_d06_d07_runtime,
)
from tests.unit.test_stage07_agent import ScriptedLLM, _choice, _tool


@pytest.fixture(autouse=True)
def _isolated_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DOCUMENT_STORAGE_DIR", tmp_path / "storage" / "documents")


@pytest.fixture
def runtime(db_session, tmp_path) -> Stage08Runtime:
    return seed_d06_d07_runtime(db_session, tmp_path)


@pytest.fixture
def mapping(db_session, runtime) -> Stage08Mapping:
    return export_fresh_mapping(db_session, runtime)


def _retrieve_bound(runtime: Stage08Runtime):
    def bound(db, **kwargs):
        return retrieve(db, provider=runtime.provider, store=runtime.store, **kwargs)

    return bound


def _services(
    session: Session,
    runtime: Stage08Runtime,
    *,
    version_ids: list[str] | None,
    include_history: bool | None = None,
) -> AgentServices:
    history = include_history if include_history is not None else bool(version_ids)
    services = AgentServices(
        db=session,
        user_id=C.DEFAULT_USER_ID,
        semester_ids=[runtime.semester_id],
        course_ids=[runtime.course_id],
        include_history=history,
        version_ids=list(version_ids or []),
        history=[],
    )
    services.retrieve = _retrieve_bound(runtime)
    return services


def test_request_models_normalize_ids_and_reject_empty_contradictions():
    assert ChatRequest(question="q").include_history is False
    assert ChatRequest(question="q").version_ids is None
    assert SearchRequest(query="q").include_history is False
    accepted = ChatRequest(
        question="q",
        include_history=True,
        version_ids=["v1", "v2", "v1"],
    )
    assert accepted.version_ids == ["v1", "v2"]
    assert normalize_history_scope(True, ["v1", "v2", "v1"]) == normalize_history_scope(
        True, ["v1", "v2"]
    )
    for model, kwargs in (
        (ChatRequest, {"question": "q"}),
        (SearchRequest, {"query": "q"}),
    ):
        with pytest.raises(ValidationError):
            model(include_history=True, version_ids=None, **kwargs)
        with pytest.raises(ValidationError):
            model(include_history=True, version_ids=[], **kwargs)
        with pytest.raises(ValidationError):
            model(include_history=False, version_ids=["v1"], **kwargs)
        empty_false = model(include_history=False, version_ids=[], **kwargs)
        assert empty_false.version_ids is None


def test_version_ids_are_never_widened_and_duplicates_keep_authorized_set(db_session, runtime):
    resolved = resolve_history_scope(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        include_history=True,
        version_ids=[runtime.v1_id, runtime.v2_id, runtime.v1_id],
        semester_ids=[runtime.semester_id],
        course_ids=[runtime.course_id],
        doc_types=["note"],
        store=runtime.store,
    )
    assert resolved.include_history is True
    assert resolved.version_ids == (runtime.v1_id, runtime.v2_id)
    assert resolved.echo() == {
        "include_history": True,
        "version_ids": [runtime.v1_id, runtime.v2_id],
    }


def test_history_version_validation_rejects_cross_user_deleted_and_unready(
    db_session, runtime, tmp_path, second_user
):
    foreign = seed_d06_d07_runtime(
        db_session,
        tmp_path / "foreign",
        user_id=second_user.id,
        collection_name="stage08_foreign",
    )
    db_session.commit()
    with pytest.raises(HistoryScopeError) as foreign_error:
        resolve_history_scope(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            include_history=True,
            version_ids=[foreign.v1_id],
            store=runtime.store,
        )
    assert foreign_error.value.code == C.ERR_VERSION_NOT_FOUND
    assert foreign_error.value.http_status == 404

    with pytest.raises(HistoryScopeError) as unknown:
        resolve_history_scope(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            include_history=True,
            version_ids=[runtime.v1_id, "not-a-real-version"],
            store=runtime.store,
        )
    assert unknown.value.code == C.ERR_VERSION_NOT_FOUND

    document = db_session.get(Document, runtime.document_id)
    assert document is not None
    document.deleted_at = "2026-12-24T00:00:00Z"
    db_session.commit()
    with pytest.raises(HistoryScopeError) as deleted:
        resolve_history_scope(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            include_history=True,
            version_ids=[runtime.v1_id],
            store=runtime.store,
        )
    assert deleted.value.code == C.ERR_VERSION_NOT_FOUND


@pytest.mark.parametrize("mutation", ["status", "chunk_count", "vectors"])
def test_history_scope_rejects_unavailable_index_states(db_session, runtime, mutation):
    version = db_session.get(DocumentVersion, runtime.v1_id)
    assert version is not None
    if mutation == "status":
        version.status = C.DocumentStatus.EMBEDDING.value
    elif mutation == "chunk_count":
        version.chunk_count = 0
    else:
        runtime.store.delete(
            where={"$and": [{"version_id": runtime.v1_id}, {"user_id": C.DEFAULT_USER_ID}]}
        )
    db_session.commit()
    with pytest.raises(HistoryScopeError) as rejected:
        resolve_history_scope(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            include_history=True,
            version_ids=[runtime.v1_id],
            store=runtime.store,
        )
    assert rejected.value.code == C.ERR_VALIDATION
    assert rejected.value.http_status == 400
    assert rejected.value.reason in {"version_not_ready", "version_index_invalid"}


def test_history_scope_rejects_course_semester_doc_type_conflicts(db_session, runtime):
    other_sem = Semester(
        user_id=C.DEFAULT_USER_ID,
        name="stage08-other-semester",
        academic_year="2022-2023",
        term_no=1,
    )
    db_session.add(other_sem)
    db_session.flush()
    other_course = Course(
        user_id=C.DEFAULT_USER_ID,
        semester_id=other_sem.id,
        name="stage08-other-course",
    )
    db_session.add(other_course)
    db_session.commit()
    for kwargs in (
        {"semester_ids": [other_sem.id]},
        {"course_ids": [other_course.id]},
        {"doc_types": ["slide"]},
    ):
        with pytest.raises(HistoryScopeError) as rejected:
            resolve_history_scope(
                db_session,
                user_id=C.DEFAULT_USER_ID,
                include_history=True,
                version_ids=[runtime.v1_id],
                store=runtime.store,
                **kwargs,
            )
        assert rejected.value.code == C.ERR_VALIDATION
        assert rejected.value.reason == "version_out_of_scope"


def test_q014_and_q028_use_fresh_runtime_mapping_and_same_retrieval_scope(
    db_session, runtime, mapping
):
    assert mapping.mapping["schema_version"] == CONTRACT_NAME_V3
    assert mapping.mapping["provenance"] == "real_runtime"
    assert len(mapping.q014_version_ids) == 2
    assert len(mapping.q028_version_ids) == 1
    assert set(mapping.q014_version_ids) == {runtime.v1_id, runtime.v2_id}
    assert mapping.q028_version_ids == (runtime.v1_id,)
    assert set(mapping.q014_version_ids).isdisjoint(mapping.old_stage07_ids)

    default_hits, default_info = retrieve(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        query=mapping.q014_question,
        mode="hybrid",
        top_n=10,
        provider=runtime.provider,
        store=runtime.store,
    )
    assert default_hits and {hit.version_id for hit in default_hits} == {runtime.v2_id}
    assert runtime.v1_id not in {hit.version_id for hit in default_hits}
    assert default_info["filters"]["include_history"] is False

    q014_hits, q014_info = retrieve(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        query=mapping.q014_question,
        mode="hybrid",
        top_n=10,
        include_history=True,
        version_ids=list(mapping.q014_version_ids),
        provider=runtime.provider,
        store=runtime.store,
    )
    assert {hit.version_id for hit in q014_hits} == set(mapping.q014_version_ids)
    assert q014_info["filters"]["version_ids"] == list(mapping.q014_version_ids)

    q028_hits, q028_info = retrieve(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        query=mapping.q028_question,
        mode="hybrid",
        top_n=10,
        include_history=True,
        version_ids=list(mapping.q028_version_ids),
        provider=runtime.provider,
        store=runtime.store,
    )
    assert q028_hits and {hit.version_id for hit in q028_hits} == {runtime.v1_id}
    assert runtime.v2_id not in {hit.version_id for hit in q028_hits}
    assert q028_info["filters"]["version_ids"] == [runtime.v1_id]

    for bad in (
        {"include_history": True, "version_ids": []},
        {"include_history": False, "version_ids": [runtime.v1_id]},
        {"include_history": True, "version_ids": [runtime.v1_id, "foreign-version"]},
    ):
        with pytest.raises(RetrievalError) as rejected:
            retrieve(
                db_session,
                user_id=C.DEFAULT_USER_ID,
                query=mapping.q014_question,
                mode="bm25",
                provider=runtime.provider,
                store=runtime.store,
                **bad,
            )
        assert rejected.value.http_status in {400, 404}
        assert rejected.value.code in {"VALIDATION_ERROR", "VERSION_NOT_FOUND"}


def test_agent_search_trace_and_locate_share_trusted_scope(db_session, runtime, mapping):
    services = _services(db_session, runtime, version_ids=list(mapping.q028_version_ids))
    result = services.search_knowledge({"query": mapping.q028_question, "top_n": 10})
    assert result["total"] == 1
    assert {item["version_id"] for item in result["evidence"]} == {runtime.v1_id}
    assert all(item["allow_historical"] is True for item in result["evidence"])
    assert result["filters"]["include_history"] is True
    assert result["filters"]["version_ids"] == [runtime.v1_id]
    assert result["filters"]["scope"] == {
        "include_history": True,
        "version_ids": [runtime.v1_id],
    }
    with pytest.raises(ValidationError):
        SearchInput.model_validate(
            {"query": "q", "include_history": True, "version_ids": [runtime.v2_id]}
        )

    services.trace = lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not use graph"))
    trace = services.trace_knowledge({"query": "索引", "top_n": 5})
    assert trace["total"] >= 1
    assert {item["version_id"] for item in trace["evidence"]} == {runtime.v1_id}
    trace_info = trace["trace"]
    assert trace_info["history_mode"] == "scoped_retrieval_only"
    assert trace_info["relations"] == [] and trace_info["axes"] == []
    assert trace_info["graph_relations_available"] is False
    assert trace_info["scope"]["version_ids"] == [runtime.v1_id]

    evidence = result["evidence"][0]
    located = services.locate_source(
        {
            "chunk_id": evidence["chunk_id"],
            "document_id": evidence["document_id"],
            "version_id": evidence["version_id"],
        }
    )
    assert located["found"] is True and located["is_valid"] is True
    assert located["location"]["version_id"] == runtime.v1_id
    assert located["location"]["semantic_support"] == "not_checked"
    assert located["allow_historical"] is True
    # A real current version outside this explicit-only scope is rejected.
    outside = services.locate_source(
        {
            "chunk_id": runtime.v2_child_id,
            "document_id": runtime.document_id,
            "version_id": runtime.v2_id,
        }
    )
    assert outside["found"] is False

    current_services = _services(db_session, runtime, version_ids=None, include_history=False)
    current_services.sources = [evidence]
    current_locate = current_services.locate_source(
        {
            "chunk_id": evidence["chunk_id"],
            "document_id": evidence["document_id"],
            "version_id": runtime.v1_id,
        }
    )
    assert current_locate["found"] is False


def test_agent_history_citation_snapshot_requires_explicit_scope_and_stays_real(
    db_session, runtime, mapping
):
    services = _services(db_session, runtime, version_ids=list(mapping.q028_version_ids))
    evidence = services.search_knowledge({"query": mapping.q028_question, "top_n": 5})["evidence"][
        0
    ]
    chat_session = ChatSession(user_id=C.DEFAULT_USER_ID, title="stage08 citation scope")
    db_session.add(chat_session)
    db_session.flush()
    message = ChatMessage(
        session_id=chat_session.id,
        role="assistant",
        content="历史版本引用 [1]",
        status="completed",
        agent_run_id=None,
        created_at="2026-12-24T00:00:00Z",
    )
    db_session.add(message)
    db_session.flush()
    citation = create_citation_at_index(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        message=message,
        evidence=evidence,
        index=1,
    )
    assert citation is not None
    citation_id = citation.id
    assert citation.version_id == runtime.v1_id
    assert citation.chunk_id == runtime.v1_child_id
    db_session.commit()

    historical = services.locate_source({"citation_id": citation_id})
    assert historical["found"] is True
    assert historical["location"]["version_id"] == runtime.v1_id
    assert historical["location"]["chunk_id"] == runtime.v1_child_id
    assert historical["location"]["document_id"] == runtime.document_id
    assert historical["location"]["is_valid"] is True
    assert historical["location"]["semantic_support"] == "not_checked"
    assert historical["file_available"] is True

    current = _services(db_session, runtime, version_ids=None, include_history=False)
    rejected = current.locate_source({"citation_id": citation_id})
    assert rejected["found"] is False
    assert rejected["scope"] == {"include_history": False, "version_ids": []}

    live = live_evidence(db_session, user_id=C.DEFAULT_USER_ID, evidence=[evidence])
    assert [item["chunk_id"] for item in live] == [runtime.v1_child_id]
    persisted = db_session.scalar(select(Citation).where(Citation.id == citation_id))
    assert persisted is not None
    assert persisted.version_id == runtime.v1_id
    assert persisted.chunk_id == runtime.v1_child_id
    assert persisted.is_valid == 1


def test_agent_full_history_run_keeps_explicit_versions_and_scope_trace(
    db_session, runtime, mapping
):
    services = _services(db_session, runtime, version_ids=list(mapping.q014_version_ids))
    llm = ScriptedLLM(
        [
            _tool("search_knowledge", {"query": mapping.q014_question, "top_n": 10}),
            _choice({"content": "证据已足够，结束规划。"}),
            _choice({"content": "第1版与第2版均说明了索引；第2版进一步扩展。[1]"}),
        ]
    )
    state = ProductionAgent(services, TaskBudget(), client=llm).run()
    assert state["status"] == "completed", state.get("error_code")
    assert state["citations"] == [1]
    assert {item["version_id"] for item in services.sources} == set(mapping.q014_version_ids)
    assert all(item["allow_historical"] is True for item in services.sources)
    assert state["trusted_scope"] == {
        "include_history": True,
        "version_ids": list(mapping.q014_version_ids),
    }
    retrieval_events = [
        event["data"] for event in state["trace_events"] if event["type"] == "retrieval_result"
    ]
    assert retrieval_events
    assert retrieval_events[0]["scope"]["version_ids"] == list(mapping.q014_version_ids)
    assert retrieval_events[0]["filters"]["include_history"] is True


def test_model_cannot_supply_history_fields_or_any_other_tool_cannot_change_scope(
    db_session, runtime, mapping
):
    services = _services(db_session, runtime, version_ids=list(mapping.q028_version_ids))
    llm = ScriptedLLM(
        [
            _tool(
                "search_knowledge",
                {
                    "query": mapping.q028_question,
                    "include_history": True,
                    "version_ids": [runtime.v2_id],
                },
            )
        ]
    )
    state = ProductionAgent(services, TaskBudget(), client=llm).run()
    assert state["status"] == "failed"
    assert state["error_code"] == "AGENT_TOOL_INVALID"
    assert services.sources == []
    assert state.get("tool_call_count", 0) == 0

    # Even direct service misuse (not reachable through SearchInput) rejects a
    # mismatched request rather than widening/narrowing the run's binding.
    with pytest.raises(RetrievalError):
        services._default_search(
            db_session,
            C.DEFAULT_USER_ID,
            SearchRequest(
                query="索引",
                include_history=True,
                version_ids=[runtime.v1_id, runtime.v2_id],
            ),
        )
    # The default current-only service never reads an old chat message scope.
    current = _services(db_session, runtime, version_ids=None, include_history=False)
    current.history = [
        {
            "role": "user",
            "content": json.dumps(
                {"include_history": True, "version_ids": [runtime.v1_id, runtime.v2_id]}
            ),
        }
    ]
    result = current.search_knowledge({"query": mapping.q014_question, "top_n": 10})
    assert {item["version_id"] for item in result["evidence"]} == {runtime.v2_id}
    assert result["filters"]["version_ids"] == []


def test_empty_model_answer_is_an_honest_degraded_terminal_not_a_runtime_error():
    services = AgentServices(
        db=object(),
        user_id="trusted-user",
        history=[{"role": "user", "content": "合成空回答安全回归"}],
    )
    state = ProductionAgent(
        services,
        TaskBudget(),
        client=ScriptedLLM([_choice({"content": "   "})]),
    ).run()
    assert state["status"] == "degraded"
    assert state["error_code"] == "EMPTY_MODEL_ANSWER"
    assert not state.get("citations")
    assert state.get("citation_status") in {None, "none"}
    assert state.get("evidence_supported", False) is False
