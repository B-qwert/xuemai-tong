"""F: temporary SQLite API integration for chat, sessions, citations and SSE."""

from __future__ import annotations

import hashlib
import json
import threading
import time
from pathlib import Path

import httpx
import pytest
from app.core import constants as C
from app.core.budget import TaskBudget
from app.core.config import settings
from app.llm.deepseek_client import DeepSeekClient
from app.models import (
    AgentRun,
    ChatMessage,
    Chunk,
    Citation,
    Course,
    Document,
    DocumentVersion,
    Semester,
)
from app.rag.indexing.service import index_version
from app.rag.indexing.store import ChromaVectorStore
from app.services import chat_service
from sqlalchemy.orm import sessionmaker


def _fake_provider():
    from tests.unit.test_stage07_retrieval import Embed

    return Embed()


def _seed(document_file: Path, db_engine, *, year: int = 2024, semester_no: int = 1):
    factory = sessionmaker(bind=db_engine)
    with factory() as session:
        base = C.DEFAULT_USER_ID
        sem = Semester(
            user_id=base,
            name=f"{year}-{year + 1} {semester_no}",
            academic_year=f"{year}-{year + 1}",
            term_no=semester_no,
            start_date=f"{year}-09-01",
        )
        session.add(sem)
        session.flush()
        course = Course(user_id=base, semester_id=sem.id, name="合成API课程")
        session.add(course)
        session.flush()
        doc = Document(user_id=base, course_id=course.id, title="合成API资料")
        session.add(doc)
        session.flush()
        blob = "# 导数\n导数描述函数变化率。\n\n# 梯度下降\n梯度下降沿梯度更新参数，导数用于梯度计算。\n".encode()
        path = document_file / f"api-{year}-{semester_no}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(blob)
        relative = path.relative_to(settings.DOCUMENT_STORAGE_DIR.parent).as_posix()
        version = DocumentVersion(
            user_id=base,
            document_id=doc.id,
            version_no=1,
            file_name="合成API.md",
            file_path=relative,
            file_ext="md",
            file_size=len(blob),
            sha256=hashlib.sha256(f"{year}-{semester_no}".encode()).hexdigest(),
            status=C.DocumentStatus.CHUNKING.value,
            chunk_count=1,
            parent_chunk_count=1,
        )
        session.add(version)
        session.flush()
        doc.current_version_id = version.id
        doc.version_count = 1
        from app.utils.ids import make_chunk_id

        parent = make_chunk_id(version.id, 0, "parent")
        parent_content = (
            "导数\n导数描述函数变化率。\n梯度下降\n梯度下降沿梯度更新参数，导数用于梯度计算。"
        )
        session.add(
            Chunk(
                id=parent,
                user_id=base,
                version_id=version.id,
                parent_id=None,
                chunk_index=0,
                chunk_type="parent",
                content=parent_content,
                char_count=len(parent_content),
                content_hash=hashlib.sha256(parent_content.encode()).hexdigest(),
                section_path="第1章",
            )
        )
        child_content = "导数描述函数变化率。梯度下降沿梯度更新参数。"
        child = make_chunk_id(version.id, 1, "child")
        session.add(
            Chunk(
                id=child,
                user_id=base,
                version_id=version.id,
                parent_id=parent,
                chunk_index=1,
                chunk_type="child",
                content=child_content,
                char_count=len(child_content),
                content_hash=hashlib.sha256(child_content.encode()).hexdigest(),
                section_path="第1章 > 1.1",
                char_offset_start=0,
                char_offset_end=len(child_content),
            )
        )
        session.commit()
        return sem.id, course.id, doc.id, version.id, child


class ChoiceLLM:
    """Offline httpx.MockTransport-backed ChatGPT tool-call response helper."""

    _allow_direct = True

    def __init__(self, scripts):
        self.scripts = list(scripts)
        self.calls = []
        self.received = []

    def chat(self, purpose, messages, *, tools=None, max_tokens=400, thinking=None, timeout=None):
        self.calls.append(purpose)
        self.received.append(messages)
        if not self.scripts:
            from app.core.budget import UpstreamCallError

            raise UpstreamCallError("no script")
        item = self.scripts.pop(0)
        if isinstance(item, Exception):
            raise item
        from app.llm.deepseek_client import ChatResult

        return ChatResult(data=item)


def _choice(content):
    return {
        "choices": [{"message": {"role": "assistant", "content": content}}],
        "usage": {"total_tokens": 13},
    }


def _tool(name, args, index=0):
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
                    ],
                }
            }
        ],
        "usage": {"total_tokens": 11},
    }


def _parse_sse(text: str) -> list[tuple[str, dict]]:
    events = []
    for block in text.strip().split("\n\n"):
        name, data = None, None
        for line in block.splitlines():
            if line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
        if name is not None:
            events.append((name, data))
    return events


@pytest.fixture
def api_env(api_client, db_engine, tmp_path, monkeypatch):
    # Point the shared real adapter at per-test temporary persistence and an
    # explicitly labelled deterministic embedding double (no real Ollama here).
    db_engine.dispose()  # release pooled idle connections before fixture inserts
    monkeypatch.setattr("app.rag.indexing.service.get_embedding_provider", lambda: _fake_provider())
    store = ChromaVectorStore(persist_dir=tmp_path / "chroma", collection_name="api_stage07")
    monkeypatch.setattr("app.rag.indexing.service.get_vector_store", lambda: store)
    monkeypatch.setattr("app.rag.retrieval.hybrid.get_vector_store", lambda: store)
    monkeypatch.setattr("app.rag.retrieval.hybrid.get_embedding_provider", lambda: _fake_provider())
    sem_id, course_id, doc_id, version_id, chunk_id = _seed(
        tmp_path / "storage" / "documents", db_engine
    )
    # Also seed an older-semester doc so timeline cross-semester ordering is real.
    _old_sem, _old_course, old_doc, old_version, _old_chunk = _seed(
        tmp_path / "storage" / "documents", db_engine, year=2023, semester_no=1
    )
    with sessionmaker(bind=db_engine)() as db_session:
        for vid in (version_id, old_version):
            index_version(
                db_session,
                user_id=C.DEFAULT_USER_ID,
                version_id=vid,
                provider=_fake_provider(),
                store=store,
            )
        db_session.commit()
        from app.knowledge_graph.service import refresh_user_concepts

        refresh_user_concepts(db_session, user_id=C.DEFAULT_USER_ID)
        db_session.commit()
    from tests.conftest import SECOND_USER_ID, SECOND_USERNAME, SyntheticUser

    second_user = SyntheticUser(id=SECOND_USER_ID, username=SECOND_USERNAME)
    return {
        "client": api_client,
        "engine": db_engine,
        "store": store,
        "sem_id": sem_id,
        "course_id": course_id,
        "doc_id": doc_id,
        "version_id": version_id,
        "chunk_id": chunk_id,
        "old_doc_id": old_doc,
        "old_version_id": old_version,
        "second_user": second_user,
    }


def test_search_api_returns_real_persisted_records_and_requires_valid_input(api_env):
    c = api_env["client"]
    r = c.post("/api/v1/search", json={"query": "导数是什么", "mode": "bm25"})
    assert r.status_code == 200, r.text
    body = r.json()
    # Several READY documents may match; assert the real target is present with
    # authorized source metadata, not a particular BM25 rank.
    assert body["total"] >= 1
    item = next(x for x in body["results"] if x["document"]["id"] == api_env["doc_id"])
    assert item["chunk_id"] == api_env["chunk_id"] and item["hit_sources"] == ["bm25"]
    assert item["cosine_similarity"] is None and item["bm25_score"] is not None
    assert (
        item["document"]["id"] == api_env["doc_id"] and item["semester"]["id"] == api_env["sem_id"]
    )
    assert {"query", "results", "total", "filters_applied", "timing"} <= set(body)
    assert c.post("/api/v1/search", json={"query": "  "}).status_code == 400
    assert c.post("/api/v1/search", json={"query": "x", "top_n": 99}).status_code == 400
    assert c.post("/api/v1/search", json={"query": "导数", "mode": "bogus"}).status_code == 400
    # rrf_k defaults to 60 and is bounded to 1..1000 without turning into a trust score.
    for k in (1, 60, 1000):
        assert (
            c.post(
                "/api/v1/search", json={"query": "导数", "mode": "hybrid", "rrf_k": k}
            ).status_code
            == 200
        )
    for k in (0, -1, 1001):
        bad = c.post("/api/v1/search", json={"query": "导数", "mode": "hybrid", "rrf_k": k})
        assert bad.status_code == 400
    # Explicit mode wins over legacy use_hybrid.
    bm25_priority = c.post(
        "/api/v1/search", json={"query": "导数", "mode": "bm25", "use_hybrid": True}
    ).json()
    assert bm25_priority["results"]
    assert all(item["hit_sources"] == ["bm25"] for item in bm25_priority["results"])
    hybrid_priority = c.post(
        "/api/v1/search", json={"query": "导数", "mode": "hybrid", "use_hybrid": False}
    ).json()
    assert hybrid_priority["results"] and any(
        set(item["hit_sources"]) == {"vector", "bm25"} for item in hybrid_priority["results"]
    )
    not_implemented = c.post("/api/v1/search", json={"query": "导数", "expand_semesters": True})
    assert not_implemented.status_code == 400
    assert "未实现" in not_implemented.json()["error"]["message"]


def test_sessions_create_list_get_rename_messages_delete_and_404_isolation(api_env):
    c = api_env["client"]
    second_user = api_env["second_user"]
    r = c.post("/api/v1/sessions", json={"title": "合成会话"})
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    assert r.json()["message_count"] == 0
    lst = c.get("/api/v1/sessions", params={"keyword": "合成"}).json()
    assert any(item["id"] == sid for item in lst["items"])
    assert c.patch(f"/api/v1/sessions/{sid}", json={"title": "新标题"}).json()["title"] == "新标题"
    detail = c.get(f"/api/v1/sessions/{sid}").json()
    assert detail["messages"] == []
    assert c.get(f"/api/v1/sessions/{sid}/messages").json()["items"] == []
    assert c.patch(f"/api/v1/sessions/{sid}", json={"title": " "}).status_code == 400
    assert c.get("/api/v1/sessions/no-such").status_code == 404
    assert c.get("/api/v1/sessions/no-such").json()["error"]["code"] == C.ERR_SESSION_NOT_FOUND
    assert c.delete(f"/api/v1/sessions/{sid}").status_code == 204
    assert c.get(f"/api/v1/sessions/{sid}").status_code == 404
    # Direct service-level second-user access is denied for the same owned row.
    r = c.post("/api/v1/sessions", json={"title": "仅本地"})
    sid2 = r.json()["id"]
    with sessionmaker(bind=api_env["engine"])() as session:
        from app.core.exceptions import AppError

        for fn in (
            lambda: chat_service.get_session_detail(
                session, user_id=second_user.id, session_id=sid2
            ),
            lambda: chat_service.update_session(
                session, user_id=second_user.id, session_id=sid2, title="越权"
            ),
            lambda: chat_service.list_messages(
                session, user_id=second_user.id, session_id=sid2, order="asc", page=1, page_size=20
            ),
            lambda: chat_service.delete_session(session, user_id=second_user.id, session_id=sid2),
        ):
            with pytest.raises(AppError) as error:
                fn()
            assert error.value.http_status == 404


def test_chat_without_paid_gate_fails_honestly_and_persists_failed_messages(api_env):
    c = api_env["client"]
    r = c.post("/api/v1/chat", json={"question": "导数是什么？", "stream": False})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["assistant_message"]["status"] == "failed"
    assert body["assistant_message"]["citation_status"] == "none"
    assert body["assistant_message"]["evidence_supported"] is False
    assert body["assistant_message"]["semantic_support"] == "not_checked"
    assert body["citations"] == [] and body["agent_run"]["status"] == "failed"
    assert (
        "未能" in body["assistant_message"]["content"]
        or "暂不可用" in body["assistant_message"]["content"]
    )
    # The denied model attempt consumes one TaskBudget slot and is recorded;
    # there is no HTTP call and the answer is explicitly failed.
    assert body["agent_run"]["llm_call_count"] == 1
    sid = body["session_id"]
    messages = c.get(f"/api/v1/sessions/{sid}/messages").json()
    assert messages["total"] == 2
    assert [m["role"] for m in messages["items"]] == ["user", "assistant"]
    assert c.get(f"/api/v1/sessions/{sid}").json()["message_count"] == 2
    assert c.get(f"/api/v1/agent/runs/{body['run_id']}").json()["status"] == "failed"
    assert (
        c.post(
            "/api/v1/chat",
            json={"question": "x", "session_id": "unknown-id"},
        ).status_code
        == 404
    )


def test_chat_with_mocked_transport_completes_persists_citations_and_projection(
    api_env, monkeypatch
):
    c = api_env["client"]
    llm = ChoiceLLM(
        [
            _tool("search_knowledge", {"query": "导数是什么", "top_n": 5}),
            _choice("证据已经足够，结束规划。"),
            _choice("导数描述函数变化率[1]。"),
        ]
    )

    monkeypatch.setattr("app.api.v1.chat._client", lambda: llm)
    r = c.post("/api/v1/chat", json={"question": "导数是什么？", "stream": False})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["assistant_message"]["status"] == "completed", (
        body["assistant_message"].get("degraded_reason"),
        body["agent_run"].get("degraded_reason"),
        body["agent_run"].get("llm_call_count"),
        body["assistant_message"].get("content"),
    )
    assert body["assistant_message"]["citation_status"] == "valid"
    assert body["assistant_message"]["evidence_supported"] is True
    assert body["assistant_message"]["semantic_support"] == "not_checked"
    assert len(body["citations"]) == 1
    cit = body["citations"][0]
    # Search may recall both the doc and older doc. Whichever backend-assigned
    # source is cited, it must map to a real persisted READY child/chunk pair.
    with sessionmaker(bind=api_env["engine"])() as s:
        stored_chunk = s.get(Chunk, cit["chunk_id"])
        assert stored_chunk is not None and stored_chunk.version_id == cit["version"]["id"]
        assert cit["document"]["id"] == s.get(DocumentVersion, stored_chunk.version_id).document_id
    assert cit["citation_index"] == 1
    assert cit["page_no"] is None and cit["section_path"] == "第1章 > 1.1"
    assert cit["char_offset_start"] == 0 and cit["char_offset_end"] <= 500
    assert cit["semantic_support"] == "not_checked" and cit["is_valid"] is True
    assert cit["file_available"] is False or cit["file_url"] is not None
    assert body["agent_run"]["llm_call_count"] == 3 and body["agent_run"]["tool_call_count"] == 1
    assert any(s["tool_name"] == "search_knowledge" for s in body["steps"])
    run = c.get(f"/api/v1/agent/runs/{body['run_id']}").json()
    assert run["status"] == "succeeded" and run["steps"]
    assert "system" not in json.dumps(run).lower()
    sid = body["session_id"]
    detail = c.get(f"/api/v1/sessions/{sid}").json()
    assert detail["messages"][1]["citations"][0]["citation_id"] == cit["id"]
    # Persisted follow-up in the same session uses the conversation history.
    llm.scripts.extend([_choice("未命名无引用答案"), _choice("有证据但未引用。")])
    llm.scripts.insert(0, _tool("search_knowledge", {"query": "导数用途"}))
    follow = c.post(
        "/api/v1/chat", json={"session_id": sid, "question": "刚才提到什么证据？"}
    ).json()
    assert follow["session_id"] == sid and follow["assistant_message"]["status"] == "degraded"
    assert follow["assistant_message"]["degraded_reason"] == "fallback_uncited_answer"
    # Citation detail endpoint.
    cd = c.get(f"/api/v1/citations/{cit['id']}")
    assert cd.status_code == 200 and cd.json()["id"] == cit["id"]
    assert c.get("/api/v1/citations/no-such").status_code == 404
    # Citation unique list only accepts server-side ids; no query user_id accepted.
    cited_doc_id = cit["document"]["id"]
    citations_list = c.get(f"/api/v1/documents/{cited_doc_id}/citations")
    assert citations_list.status_code == 200 and citations_list.json()["total"] >= 1

    # After soft deletion, history citations remain readable but invalid and
    # never provide file downloads; search excludes the deleted doc immediately.
    assert c.delete(f"/api/v1/documents/{cited_doc_id}").status_code == 204
    stale = c.get(f"/api/v1/citations/{cit['id']}").json()
    assert stale["quote"] == cit["quote"]
    # Default soft deletion keeps the source pointer for revocable access but
    # invalidates it; GET must report invalid/unavailable and no download URL.
    assert stale["is_valid"] is False and stale["file_available"] is False
    assert cit["document"]["title"] == "合成API资料"
    assert (
        stale["is_valid"] is False
        and stale["file_available"] is False
        and stale["file_url"] is None
    )
    assert (
        c.get(f"/api/v1/documents/{cited_doc_id}/versions/{cit['version']['id']}/file").status_code
        == 404
    )
    results = c.post("/api/v1/search", json={"query": "导数", "mode": "bm25"}).json()
    assert all(item["document"]["id"] != cited_doc_id for item in results["results"])


def test_sse_normal_stream_persists_final_message_with_metadata(api_env, monkeypatch):
    c = api_env["client"]
    llm = ChoiceLLM(
        [
            _tool("search_knowledge", {"query": "导数是什么"}),
            _choice("证据已经足够，结束规划。"),
            _choice("导数描述函数变化率[1]，这是从资料提取的内容。"),
        ]
    )
    monkeypatch.setattr("app.api.v1.chat._client", lambda: llm)
    r = c.post("/api/v1/chat/stream", json={"question": "导数是什么？", "stream": True})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    assert r.headers["cache-control"] == "no-cache" and r.headers["x-accel-buffering"] == "no"
    stream = _parse_sse(r.content.decode("utf-8"))
    names = [name for name, _d in stream]
    assert "error" not in names, [d for n, d in stream if n == "error"]
    assert names[0] == "agent_start" and names[-1] == "done"
    assert (
        names.index("agent_start")
        < names.index("plan_ready")
        < names.index("tool_start")
        < names.index("tool_result")
    )
    assert (
        names.index("tool_result")
        < names.index("citation")
        < names.index("answer_delta")
        < names.index("done")
    )
    assert names.count("done") == 1 and names.count("error") == 0
    start = stream[0][1]
    assert start["session_id"] and start["run_id"] and start["user_message_id"]
    plan = next(d for n, d in stream if n == "plan_ready")
    assert plan["intent"] == "search" and plan["plan"][0]["tool"] == "search_knowledge"
    done = stream[-1][1]
    assert done["status"] == "succeeded" and done["degraded"] is False
    assert done["citation_status"] == "valid" and done["semantic_support"] == "not_checked"
    assert done["evidence_supported"] is True and done["total_tokens"] > 0
    text = "".join(d["delta"] for n, d in stream if n == "answer_delta")
    assert text == "导数描述函数变化率[1]，这是从资料提取的内容。"
    assert not any(n == "answer_delta" for n in names[names.index("done") :])
    detail = c.get(f"/api/v1/sessions/{start['session_id']}").json()
    assert detail["messages"][-1]["id"] == done["message_id"]
    assert detail["messages"][-1]["status"] == "completed"
    assert detail["messages"][-1]["content"] == text
    assert detail["messages"][-1]["citation_status"] == "valid"


def test_sse_failure_has_clear_error_and_done_and_message_failed(api_env, monkeypatch):
    c = api_env["client"]
    # Real DeepSeekClient through httpx.MockTransport: HTTP 503. No network/key.
    transport = httpx.MockTransport(lambda request: httpx.Response(503, json={"error": "down"}))
    client = DeepSeekClient(budget=TaskBudget(), transport=transport)
    from pydantic import SecretStr

    prior = settings.DEEPSEEK_API_KEY
    settings.DEEPSEEK_API_KEY = SecretStr("test-only-not-real")
    try:
        monkeypatch.setattr("app.api.v1.chat._client", lambda: client)
        r = c.post("/api/v1/chat/stream", json={"question": "导数是什么"})
    finally:
        settings.DEEPSEEK_API_KEY = prior
    names = [n for n, _ in _parse_sse(r.text)]
    assert names[0] == "agent_start" and names[-1] == "done"
    assert "error" in names and names.count("done") == 1
    events = _parse_sse(r.text)
    assert next(d for n, d in events if n == "error")["code"] == C.ERR_LLM_UNAVAILABLE
    done = events[-1][1]
    assert done["status"] == "failed" and done["degraded"] is True
    sid = events[0][1]["session_id"]
    msg = c.get(f"/api/v1/sessions/{sid}").json()["messages"][-1]
    assert msg["status"] == "failed" and msg["content"] and not msg["citations"]


def test_stream_unknown_foreign_session_is_404_before_sse(api_env):
    r = api_env["client"].post(
        "/api/v1/chat/stream", json={"session_id": "not-owned", "question": "q"}
    )
    assert r.status_code == 404
    assert r.json()["error"]["code"] == C.ERR_SESSION_NOT_FOUND
    assert "text/event-stream" not in r.headers.get("content-type", "")


def test_graph_api_user_scope_empty_timeline_and_overview(api_env):
    c = api_env["client"]
    graph = c.get("/api/v1/graph", params={"root_type": "overview"}).json()
    assert graph["meta"]["root_type"] == "overview"
    assert graph["meta"]["node_count"] > 0
    assert {n["data"]["type"] for n in graph["elements"]["nodes"]} >= {
        "semester",
        "course",
        "document",
        "concept",
    }
    concepts = c.get("/api/v1/graph/concepts").json()
    assert concepts["total"] >= 2
    didi = next(i for i in concepts["items"] if i["name"] == "导数")
    detail = c.get(f"/api/v1/graph/concepts/{didi['id']}").json()
    assert detail["name"] == "导数" and len(detail["semesters"]) >= 2
    tl = c.get(f"/api/v1/graph/concepts/{didi['id']}/timeline").json()
    assert tl["cross_semester"] is True
    dates = [t["semester"]["start_date"] for t in tl["timeline"]]
    assert dates == sorted(dates)
    assert tl["earliest_observed"]["semester"]["start_date"] == "2023-09-01"
    assert c.get("/api/v1/graph/concepts/no-such/timeline").status_code == 404
    assert c.get("/api/v1/graph/relations/no-such").status_code == 404


def test_sse_tool_events_are_forwarded_live_not_replayed_after_completion(api_env, monkeypatch):
    from app.agent.production import AgentServices
    from app.schemas.chat import ChatRequest

    original_search = AgentServices.search_knowledge
    started, release, finished = threading.Event(), threading.Event(), threading.Event()

    def blocking_search(self, args):
        started.set()
        assert release.wait(5), "test did not release synthetic tool"
        try:
            return original_search(self, args)
        finally:
            finished.set()

    monkeypatch.setattr(AgentServices, "search_knowledge", blocking_search)
    llm = ChoiceLLM(
        [
            _tool("search_knowledge", {"query": "导数是什么"}),
            _choice("证据已经足够，结束规划。"),
            _choice("导数描述变化率[1]。"),
        ]
    )
    factory = sessionmaker(bind=api_env["engine"])
    generator = chat_service.run_stream(
        factory,
        user_id=C.DEFAULT_USER_ID,
        payload=ChatRequest(question="导数是什么？", stream=True),
        client=llm,
    )
    first = next(generator)
    assert "event: agent_start" in first
    try:
        second = next(generator)
        third = next(generator)
        assert "event: plan_ready" in second and "event: tool_start" in third
        assert started.wait(2)
        # The real tool is still blocked inside its execution, yet tool_start
        # has already been delivered by the queue-backed live SSE generator.
        assert not finished.is_set()
        assert not any("event: tool_result" in item for item in (first, second, third))
    finally:
        release.set()
    remainder = list(generator)
    assert finished.is_set()
    names = [name for name, _d in _parse_sse(first + second + third + "".join(remainder))]
    assert names[0] == "agent_start" and names[-1] == "done"
    assert names.index("tool_start") < names.index("tool_result")
    assert names.index("answer_delta") < names.index("done")


def test_stream_generator_close_sets_cancel_and_stops_future_model_call(api_env, monkeypatch):
    from app.agent.production import AgentServices
    from app.models import AgentRun, ChatMessage
    from app.schemas.chat import ChatRequest

    original_search = AgentServices.search_knowledge
    started, release = threading.Event(), threading.Event()

    def blocking_search(self, args):
        started.set()
        assert release.wait(5), "test did not release synthetic tool"
        return original_search(self, args)

    monkeypatch.setattr(AgentServices, "search_knowledge", blocking_search)
    llm = ChoiceLLM(
        [
            _tool("search_knowledge", {"query": "导数是什么"}),
            _choice("不应在断开后生成的回答[1]。"),
        ]
    )
    factory = sessionmaker(bind=api_env["engine"])
    generator = chat_service.run_stream(
        factory,
        user_id=C.DEFAULT_USER_ID,
        payload=ChatRequest(question="导数是什么？", stream=True),
        client=llm,
    )
    first = next(generator)
    _plan = next(generator)
    _tool_start = next(generator)
    assert started.wait(2)
    run_id = _parse_sse(first)[0][1]["run_id"]
    generator.close()
    release.set()
    deadline = time.monotonic() + 5
    run = None
    with sessionmaker(bind=api_env["engine"])() as s:
        while time.monotonic() < deadline:
            s.expire_all()
            run = s.get(AgentRun, run_id)
            if run is not None and run.status != "running":
                break
            time.sleep(0.03)
        assert run is not None and run.status == "failed"
        assert run.llm_call_count == 1 and run.tool_call_count == 1
        assistant = s.get(ChatMessage, run.assistant_message_id)
        assert assistant is not None and assistant.status == "failed"
    # The post-disconnect answer model was never called; only the initial planner.
    assert len(llm.calls) == 1 and llm.scripts


def test_document_deleted_after_retrieval_before_generation_drops_stale_evidence(
    api_env, monkeypatch
):
    from app.agent.production import AgentServices
    from app.schemas.chat import ChatRequest
    from app.services import document_service

    original_search = AgentServices.search_knowledge
    deleted_content = "导数描述函数变化率。梯度下降沿梯度更新参数。"

    def search_then_external_delete(self, args):
        result = original_search(self, args)
        doc_ids = {item["document_id"] for item in result["evidence"]}
        with sessionmaker(bind=api_env["engine"])() as other:
            for doc_id in doc_ids:
                document_service.delete_document(
                    other, user_id=C.DEFAULT_USER_ID, document_id=doc_id, hard=False
                )
            other.commit()
        return result

    monkeypatch.setattr(AgentServices, "search_knowledge", search_then_external_delete)
    llm = ChoiceLLM(
        [
            _tool("search_knowledge", {"query": "导数是什么"}),
            _choice("不应基于已删除资料生成的回答[1]。" + deleted_content),
        ]
    )
    with sessionmaker(bind=api_env["engine"])() as s:
        prepared, response = chat_service.run_chat(
            s,
            user_id=C.DEFAULT_USER_ID,
            payload=ChatRequest(question="导数是什么？", stream=False),
            client=llm,
        )
        assert prepared.session_id
    assert response.assistant_message.status == "degraded"
    assert response.citations == [] and response.assistant_message.evidence_supported is False
    assert "不足" in response.assistant_message.content
    assert "不应基于已删除资料" not in response.assistant_message.content
    assert len(llm.calls) == 2
    second_prompt = llm.received[1][-1]["content"]
    assert deleted_content not in second_prompt
    assert "[E1]" not in second_prompt


def test_document_deleted_after_generation_before_citation_persist_fails_safe(api_env, monkeypatch):
    from app.models import Document
    from app.rag.citation import service as citation_service

    original_create = citation_service.create_citation_at_index

    def delete_then_persist(session, *, user_id, message, evidence, index):
        with sessionmaker(bind=api_env["engine"])() as other:
            doc = other.get(Document, evidence["document_id"])
            assert doc is not None
            doc.deleted_at = "2026-12-22T00:00:00Z"
            other.commit()
        return original_create(
            session, user_id=user_id, message=message, evidence=evidence, index=index
        )

    monkeypatch.setattr(citation_service, "create_citation_at_index", delete_then_persist)
    llm = ChoiceLLM(
        [
            _tool("search_knowledge", {"query": "导数是什么"}),
            _choice("证据已经足够，结束规划。"),
            _choice("导数描述变化率[1]。"),
        ]
    )
    monkeypatch.setattr("app.api.v1.chat._client", lambda: llm)
    response = api_env["client"].post(
        "/api/v1/chat", json={"question": "导数是什么？", "stream": False}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["assistant_message"]["status"] == "degraded"
    assert body["citations"] == [] and body["assistant_message"]["citations"] == []
    assert body["assistant_message"]["citation_status"] == "invalid"
    assert body["assistant_message"]["evidence_supported"] is False
    assert body["assistant_message"]["degraded_reason"] == "citation_source_invalidated"
    assert "[1]" not in body["assistant_message"]["content"]
    assert body["agent_run"]["status"] == "degraded"
    with sessionmaker(bind=api_env["engine"])() as s:
        assert (
            s.query(Citation).filter(Citation.message_id == body["assistant_message"]["id"]).count()
            == 0
        )


def test_system_stats_reports_actual_vectors_searchable_chunks_and_recorded_calls(
    api_env, monkeypatch
):
    from app.services import system_service

    monkeypatch.setattr("app.rag.indexing.store.get_vector_store", lambda: api_env["store"])
    c = api_env["client"]
    before = c.get("/api/v1/system/stats").json()
    assert before["storage"]["vector_count"] == 2
    assert before["storage"]["vector_records"] == 2
    assert before["storage"]["vector_count_status"] == "available"
    assert before["storage"]["searchable_chunk_count"] == 2
    assert before["today"]["llm_calls"] == 0
    assert before["today"]["actual_paid_calls"] is None
    assert before["today"]["actual_paid_calls_status"] == "unavailable"
    with sessionmaker(bind=api_env["engine"])() as s:
        other = system_service.build_stats(
            s, user_id=api_env["second_user"].id, vector_store=api_env["store"]
        )
    assert other["storage"]["vector_count"] == 0
    assert other["storage"]["searchable_chunk_count"] == 0
    # Recorded LLM attempts now come from real AgentRun rows for this user.
    llm = ChoiceLLM(
        [
            _tool("search_knowledge", {"query": "导数是什么"}),
            _choice("证据已经足够，结束规划。"),
            _choice("导数描述变化率[1]。"),
        ]
    )
    monkeypatch.setattr("app.api.v1.chat._client", lambda: llm)
    assert (
        c.post("/api/v1/chat", json={"question": "导数是什么？", "stream": False}).status_code
        == 200
    )
    after = c.get("/api/v1/system/stats").json()
    assert after["today"]["llm_calls"] == 3
    assert after["today"]["recorded_llm_calls"] == 3
    # One tool-call response (11 tokens) + one planning-end signal + one final
    # response (13 tokens each); none is a real paid call.
    assert after["today"]["total_tokens"] == 37
    # Test-double recorded calls are explicitly not claimed as real paid calls.
    assert after["today"]["actual_paid_calls"] is None
    assert after["today"]["actual_paid_calls_status"] == "unavailable"


def test_system_stats_marks_vector_count_unavailable_instead_of_fake_zero(api_env, monkeypatch):

    def broken_store():
        raise RuntimeError("synthetic vector store corruption")

    monkeypatch.setattr("app.rag.indexing.store.get_vector_store", broken_store)
    body = api_env["client"].get("/api/v1/system/stats").json()
    assert body["storage"]["vector_count"] is None
    assert body["storage"]["vector_records"] is None
    assert body["storage"]["vector_count_status"] == "unavailable"
    # SQLite-derived searchable count remains independently verifiable.
    assert body["storage"]["searchable_chunk_count"] == 2


def test_chat_tool_failure_persists_safe_structured_diagnostic_step(api_env, monkeypatch):
    from app.agent.production import AgentServices

    marker = "PRIVATE_RAW_TOOL_FAILURE_SENTINEL"

    def failing_search(self, args):
        raise RuntimeError(marker)

    monkeypatch.setattr(AgentServices, "search_knowledge", failing_search)
    llm = ChoiceLLM(
        [
            _tool("search_knowledge", {"query": "带诊断的失败"}),
            _choice("不应出现"),
        ]
    )
    monkeypatch.setattr("app.api.v1.chat._client", lambda: llm)
    r = api_env["client"].post("/api/v1/chat", json={"question": "失败诊断", "stream": False})
    assert r.status_code == 200
    body = r.json()
    assert marker not in json.dumps(body, ensure_ascii=False)
    assert body["assistant_message"]["status"] == "failed"
    assert body["assistant_message"]["degraded_reason"] == "agent_tool_failed"
    assert body["agent_run"]["status"] == "failed"
    assert body["agent_run"]["degraded_reason"] == "tool_failed"
    assert body["agent_run"]["llm_call_count"] == 1
    assert body["agent_run"]["tool_call_count"] == 1
    failed = [step for step in body["steps"] if step["step_type"] == "tool"]
    assert len(failed) == 1
    step = failed[0]
    assert step["tool_name"] == "search_knowledge" and step["status"] == "failed"
    assert step["error_message"] == "资料工具执行失败，请稍后重试。"
    diag = step["input_json"]
    assert diag["step"] == 1 and diag["error_code"] == "AGENT_TOOL_FAILED"
    assert diag["error_category"] == "unexpected" and diag["error_class"] == "RuntimeError"
    assert diag["reason_code"] == "UNEXPECTED_TOOL_ERROR"
    assert body["citations"] == []
    assert body["assistant_message"]["citation_status"] == "none"


def test_chat_truncated_final_answer_sse_and_persistence_are_consistent_and_failed(
    api_env, monkeypatch
):
    truncated = _choice("这是被截断的最终回答[1]")
    truncated["choices"][0]["finish_reason"] = "length"
    llm = ChoiceLLM(
        [
            _tool("search_knowledge", {"query": "导数是什么"}),
            _choice("证据已足够，结束规划。"),
            truncated,
        ]
    )
    monkeypatch.setattr("app.api.v1.chat._client", lambda: llm)
    r = api_env["client"].post(
        "/api/v1/chat/stream", json={"question": "导数是什么？", "stream": True}
    )
    assert r.status_code == 200
    events = _parse_sse(r.content.decode("utf-8"))
    names = [name for name, _data in events]
    assert names[0] == "agent_start" and names[-1] == "done"
    assert names.count("done") == 1 and "error" in names
    error = next(data for name, data in events if name == "error")
    assert error == {
        "code": "MODEL_OUTPUT_TRUNCATED",
        "message": "模型输出达到长度上限，未生成完整可信回答。",
        "recoverable": True,
    }
    done = events[-1][1]
    assert done["status"] == "failed" and done["degraded"] is True
    assert done["degraded_reason"] == "model_output_truncated"
    assert done["citation_status"] == "none" and done["invalid_citations"] == []
    assert not any(name == "citation" for name in names)
    visible = "".join(data["delta"] for name, data in events if name == "answer_delta")
    assert "这是被截断的最终回答" not in visible
    assert "当前未能完成 AI 回答" in visible
    start = events[0][1]
    detail = api_env["client"].get(f"/api/v1/sessions/{start['session_id']}").json()
    persisted = detail["messages"][-1]
    assert persisted["status"] == "failed" and persisted["content"] == visible
    assert persisted["citation_status"] == "none" and persisted["citations"] == []
    assert persisted["degraded_reason"] == "model_output_truncated"
    run = api_env["client"].get(f"/api/v1/agent/runs/{start['run_id']}").json()
    assert run["status"] == "failed" and run["llm_call_count"] == 3
    assert run["tool_call_count"] == 1 and run["degraded_reason"] == "llm_unavailable"
    assert not any(name == "answer_delta" for name in names[names.index("done") :])


def test_chat_partial_tool_failure_keeps_other_tool_evidence_but_degrades(api_env, monkeypatch):
    from app.agent.production import AgentServices

    def trace_down(self, args):
        raise RuntimeError("PRIVATE_RAW_TRACE_SENTINEL")

    monkeypatch.setattr(AgentServices, "trace_knowledge", trace_down)
    multi = {
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "call-trace",
                            "type": "function",
                            "function": {
                                "name": "trace_knowledge",
                                "arguments": json.dumps({"query": "概念追溯"}, ensure_ascii=False),
                            },
                        },
                        {
                            "id": "call-search",
                            "type": "function",
                            "function": {
                                "name": "search_knowledge",
                                "arguments": json.dumps(
                                    {"query": "导数是如何定义的"}, ensure_ascii=False
                                ),
                            },
                        },
                    ],
                }
            }
        ],
        "usage": {"total_tokens": 13},
    }
    llm = ChoiceLLM(
        [multi, _choice("证据已经足够，结束规划。"), _choice("仍可依据成功来源回答[1]。")]
    )
    monkeypatch.setattr("app.api.v1.chat._client", lambda: llm)
    r = api_env["client"].post(
        "/api/v1/chat", json={"question": "查概念并给出带证据的回答", "stream": False}
    )
    assert r.status_code == 200
    body = r.json()
    assert "PRIVATE_RAW_TRACE_SENTINEL" not in json.dumps(body, ensure_ascii=False)
    assert body["assistant_message"]["status"] == "degraded"
    assert body["assistant_message"]["degraded_reason"] == "tool_partial_failure"
    assert body["assistant_message"]["citation_status"] == "valid"
    assert body["assistant_message"]["evidence_supported"] is True
    assert body["assistant_message"]["semantic_support"] == "not_checked"
    assert [c["citation_index"] for c in body["citations"]] == [1]
    assert body["agent_run"]["status"] == "degraded"
    assert body["agent_run"]["degraded_reason"] == "tool_failed"
    assert body["agent_run"]["tool_call_count"] == 2
    assert body["agent_run"]["llm_call_count"] == 3
    steps = [s for s in body["steps"] if s["step_type"] == "tool"]
    assert [(s["tool_name"], s["status"]) for s in steps] == [
        ("trace_knowledge", "failed"),
        ("search_knowledge", "succeeded"),
    ]
    trace_step = steps[0]
    assert trace_step["error_message"] == "资料工具执行失败，请稍后重试。"
    assert trace_step["input_json"]["step"] == 1
    assert trace_step["input_json"]["error_category"] == "unexpected"
    assert steps[1]["input_json"]["step"] == 2


def _truncated_choice(content: str) -> dict:
    item = _choice(content)
    item["choices"][0]["finish_reason"] = "length"
    return item


def test_sse_truncated_plan_without_evidence_is_failed_and_persisted_consistently(api_env):
    from app.schemas.chat import ChatRequest

    llm = ChoiceLLM([_truncated_choice("规划输出被长度截断。")])
    factory = sessionmaker(bind=api_env["engine"])
    generator = chat_service.run_stream(
        factory,
        user_id=C.DEFAULT_USER_ID,
        payload=ChatRequest(question="没有证据时规划被截断", stream=True),
        client=llm,
    )
    events = _parse_sse("".join(list(generator)))
    names = [name for name, _data in events]
    assert names[0] == "agent_start" and names[-1] == "done"
    assert "error" in names
    error = next(data for name, data in events if name == "error")
    done = events[-1][1]
    assert error["code"] == "PLANNER_OUTPUT_TRUNCATED"
    assert error["recoverable"] is True
    assert done["status"] == "failed" and done["degraded"] is True
    assert done["degraded_reason"] == "planner_output_truncated"
    assert done["citation_status"] == "none" and done["evidence_supported"] is False
    run_id = done["run_id"]
    with factory() as s:
        run = s.get(AgentRun, run_id)
        assert run is not None and run.status == "failed"
        assert run.llm_call_count == 1 and run.tool_call_count == 0
        message = s.get(ChatMessage, done["message_id"])
        assert message is not None and message.status == "failed"
        trust = json.loads(run.plan_json)["trust"]
        assert trust["degraded_reason"] == "planner_output_truncated"
        diagnostics = json.loads(run.plan_json)["diagnostics"]
        assert diagnostics[-1]["code"] == "PLANNER_OUTPUT_TRUNCATED"
        assert diagnostics[-1]["action"] == "failed_no_evidence"
    assert llm.calls == ["agent_plan"]


def test_sse_truncated_plan_with_evidence_completes_and_persists_diagnostic(api_env):
    from app.schemas.chat import ChatRequest

    llm = ChoiceLLM(
        [
            _tool("search_knowledge", {"query": "导数是什么"}),
            _truncated_choice("被截断的规划草稿，不应作为最终回答。"),
            _choice("根据已取得的资料，导数描述函数变化率[1]。"),
        ]
    )
    factory = sessionmaker(bind=api_env["engine"])
    generator = chat_service.run_stream(
        factory,
        user_id=C.DEFAULT_USER_ID,
        payload=ChatRequest(question="导数是什么？", stream=True),
        client=llm,
    )
    events = _parse_sse("".join(list(generator)))
    names = [name for name, _data in events]
    assert names[-1] == "done" and "error" not in names
    done = events[-1][1]
    assert done["status"] == "succeeded" and done["degraded"] is False
    assert done["citation_status"] == "valid" and done["evidence_supported"] is True
    assert llm.calls == ["agent_plan", "agent_plan", "agent_answer"]
    with factory() as s:
        run = s.get(AgentRun, done["run_id"])
        assert run is not None and run.status == "succeeded"
        message = s.get(ChatMessage, done["message_id"])
        assert message is not None and message.status == "completed"
        assert "被截断的规划草稿" not in message.content
        plan = json.loads(run.plan_json)
        diagnostics = plan["diagnostics"]
        assert diagnostics[-1]["code"] == "PLANNER_OUTPUT_TRUNCATED"
        assert diagnostics[-1]["action"] == "discarded_then_answer"


def test_chat_source_status_conflict_replaces_answer_and_persists_degraded_state(
    api_env, monkeypatch
):
    from tests.unit.test_citation_history import _seed_with_citation
    from tests.unit.test_stage07_round3_agent import _write_version_file

    factory = sessionmaker(bind=api_env["engine"])
    with factory() as seed:
        ids = _seed_with_citation(seed, suffix="fr6")
        _write_version_file(seed, ids)
        seed.commit()
    # The fixture uses a temporary storage root; this is a real owned citation
    # whose file resolver is the same one used by production locate_source.
    assert Path(settings.DOCUMENT_STORAGE_DIR).exists()
    llm = ChoiceLLM(
        [
            _tool("locate_source", {"citation_id": ids["citation_id"]}),
            _choice("定位完成，结束规划。"),
            _choice("本次没有 tool 调用返回结果，无法确认文件当前是否仍可用。"),
        ]
    )
    monkeypatch.setattr("app.api.v1.chat._client", lambda: llm)
    response = api_env["client"].post(
        "/api/v1/chat", json={"question": "请定位已有引用的来源", "stream": False}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assistant = body["assistant_message"]
    assert assistant["status"] == "degraded"
    assert assistant["degraded_reason"] == "source_status_conflict"
    assert assistant["citation_status"] == "none" and body["citations"] == []
    assert assistant["evidence_supported"] is False
    assert assistant["semantic_support"] == "not_checked"
    assert "没有 tool 调用返回结果" not in assistant["content"]
    assert "file_available=true" in assistant["content"]
    assert "semantic_support=not_checked" in assistant["content"]
    assert body["agent_run"]["status"] == "degraded"
    assert body["agent_run"]["llm_call_count"] == 3
    with factory() as s:
        run = s.get(AgentRun, body["agent_run"]["id"])
        assert run is not None
        plan = json.loads(run.plan_json)
        assert plan["diagnostics"][-1]["code"] == "SOURCE_STATUS_CONFLICT"
        assert plan["diagnostics"][-1]["action"] == "discarded_answer_then_backend_status"
