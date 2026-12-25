"""Stage-08 round-02 unit checks: validation, Agent TopK limits, citation role."""

from __future__ import annotations

import pytest
from app.agent.production import AgentServices
from app.core import constants as C
from app.experiments.fixed_rag import FixedRagRequest
from app.rag.citation.service import citation_version_is_current
from app.schemas.chat import ChatRequest
from app.schemas.search import SearchRequest
from pydantic import ValidationError

from tests.stage08_helpers import seed_d06_d07_runtime


@pytest.mark.parametrize(
    "builder",
    [
        lambda **kw: ChatRequest(question="测试问题", **kw),
        lambda **kw: SearchRequest(query="测试问题", **kw),
        lambda **kw: FixedRagRequest(question="测试问题", **kw),
    ],
)
def test_history_request_validation_is_field_level_and_rejects_whitespace(builder):
    assert builder().version_ids is None
    assert builder(include_history=False, version_ids=[]).version_ids is None
    assert builder(include_history=True, version_ids=["v1", "v2", "v1"]).version_ids == [
        "v1",
        "v2",
    ]

    for kwargs in (
        {"include_history": True},
        {"include_history": True, "version_ids": []},
        {"include_history": False, "version_ids": ["v1"]},
        {"include_history": True, "version_ids": ["v1", ""]},
        {"include_history": True, "version_ids": ["v1", "   "]},
        {"include_history": True, "version_ids": [" v1 "]},
        {"include_history": True, "version_ids": ["x" * 201]},
    ):
        with pytest.raises(ValidationError) as excinfo:
            builder(**kwargs)
        assert excinfo.value.errors()[0]["loc"] == ("version_ids",)


def test_agent_search_limit_clamps_only_when_experiment_limit_is_set(db_session):
    observed: list[int] = []

    def fake_search(db, user_id, request):
        observed.append(request.top_n)
        return {
            "results": [],
            "filters": {"mode": request.mode},
            "timing": {"total_ms": 1},
            "total": 0,
        }

    limited = AgentServices(
        db=db_session,
        user_id=C.DEFAULT_USER_ID,
        search=fake_search,
        retrieval_top_n_limit=10,
    )
    result = limited.search_knowledge({"query": "测试", "top_n": 20})
    assert observed == [10]
    assert result["requested_top_n"] == 20
    assert result["effective_top_n"] == 10

    product_default = AgentServices(db=db_session, user_id=C.DEFAULT_USER_ID, search=fake_search)
    result_default = product_default.search_knowledge({"query": "测试", "top_n": 20})
    assert observed == [10, 20]
    assert result_default["requested_top_n"] == 20
    assert result_default["effective_top_n"] == 20


def test_agent_trace_retrieval_depth_is_bounded_by_experiment_limit(db_session):
    captured: list[dict] = []

    def fake_trace(db, **kwargs):
        captured.append(kwargs)
        return {
            "axes": [],
            "relations": [],
            "retrieval": {"hits": [], "timeline": [], "semesters": []},
            "total": 0,
        }

    limited = AgentServices(
        db=db_session,
        user_id=C.DEFAULT_USER_ID,
        search=lambda *_a, **_k: {
            "evidence": [],
            "total": 0,
            "filters": {},
            "timing": {},
        },
        trace=fake_trace,
        retrieval_top_n_limit=10,
    )
    out = limited.trace_knowledge({"query": "测试", "top_n": 8})
    assert captured[-1]["retrieval_top_n"] == 10
    assert out["effective_top_n"] == 10

    product_default = AgentServices(
        db=db_session,
        user_id=C.DEFAULT_USER_ID,
        search=lambda *_a, **_k: {
            "evidence": [],
            "total": 0,
            "filters": {},
            "timing": {},
        },
        trace=fake_trace,
    )
    product_default.trace_knowledge({"query": "测试", "top_n": 8})
    assert "retrieval_top_n" not in captured[-1]


def test_citation_version_role_uses_actual_current_relation(db_session, tmp_path):
    runtime = seed_d06_d07_runtime(db_session, tmp_path)
    assert (
        citation_version_is_current(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            document_id=runtime.document_id,
            version_id=runtime.v1_id,
        )
        is False
    )
    assert (
        citation_version_is_current(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            document_id=runtime.document_id,
            version_id=runtime.v2_id,
        )
        is True
    )
    # Unknown/hard-deleted identity is unknown, never guessed from version number.
    assert (
        citation_version_is_current(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            document_id="unknown-document",
            version_id=runtime.v1_id,
        )
        is None
    )
    assert (
        citation_version_is_current(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            document_id=runtime.document_id,
            version_id=None,
        )
        is None
    )
