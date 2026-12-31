"""D22 current-version scope regression tests (synthetic fixture, no paid calls)."""

from __future__ import annotations

import functools
import json

import pytest
from app.agent.production import AgentServices
from app.api.v1.graph import concept_timeline_for_user
from app.core import constants as C
from app.knowledge_graph import service as graph
from app.models import Concept, ConceptOccurrence, KnowledgeRelation
from app.rag.retrieval.history_scope import HistoryScope
from app.rag.retrieval.hybrid import retrieve
from app.utils.ids import new_uuid
from sqlalchemy import select

from tests.stage08_helpers import (
    Stage08Mapping,
    Stage08Runtime,
    export_fresh_mapping,
    seed_d06_d07_runtime,
)

HISTORY_NAMES = ("索引", "数据库", "事务", "SQL")


@pytest.fixture(autouse=True)
def _isolated_storage(tmp_path, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "DOCUMENT_STORAGE_DIR", tmp_path / "storage" / "documents")


@pytest.fixture
def runtime(db_session, tmp_path) -> Stage08Runtime:
    return seed_d06_d07_runtime(db_session, tmp_path)


@pytest.fixture
def mapping(db_session, runtime) -> Stage08Mapping:
    return export_fresh_mapping(db_session, runtime)


def _concept_id(db, name: str) -> str:
    concept_id = db.scalar(
        select(Concept.id).where(Concept.user_id == C.DEFAULT_USER_ID, Concept.name == name)
    )
    assert concept_id is not None, f"fixture concept missing: {name}"
    return concept_id


def _add_stale_old_occurrences(db_session, runtime: Stage08Runtime) -> None:
    """Simulate a historical derived cache row that a current-only read must ignore."""
    graph.refresh_user_concepts(db_session, user_id=C.DEFAULT_USER_ID)
    db_session.commit()
    # R7 quality gate removed generic standalone terms (程序设计/排序/算法);
    # use concepts that remain selected by the deterministic dictionary pool.
    for name in HISTORY_NAMES:
        db_session.add(
            ConceptOccurrence(
                id=new_uuid(),
                user_id=C.DEFAULT_USER_ID,
                concept_id=_concept_id(db_session, name),
                chunk_id=runtime.v1_child_id,
                version_id=runtime.v1_id,
                semester_id=runtime.semester_id,
                course_id=runtime.course_id,
                occurrence_weight=1.0,
                extract_method="keyword",
            )
        )
    db_session.commit()


def test_d22_old_occurrence_and_stats_are_excluded_from_current_graph_reads(db_session, runtime):
    graph.refresh_user_concepts(db_session, user_id=C.DEFAULT_USER_ID)
    db_session.commit()
    concept_ids = [_concept_id(db_session, name) for name in HISTORY_NAMES]
    before = {
        name: graph._stats(
            db_session, user_id=C.DEFAULT_USER_ID, concept_ids=[_concept_id(db_session, name)]
        )
        .get(_concept_id(db_session, name), {})
        .get("occurrence_count", 0)
        for name in HISTORY_NAMES
    }
    _add_stale_old_occurrences(db_session, runtime)
    # Baseline after our refresh has no old occurrences; the simulated stale rows
    # exist in SQLite but current-only queries must ignore them.
    timeline = graph.concept_timeline(
        db_session, user_id=C.DEFAULT_USER_ID, concept_id=concept_ids[0]
    )
    assert timeline is not None
    assert timeline.total_occurrences == before["索引"]
    occs = [
        occ
        for item in timeline.timeline
        for c in item.courses
        for d in c["documents"]
        for occ in d["occurrences"]
    ]
    assert occs and all(occ["version_id"] == runtime.v2_id for occ in occs)
    assert timeline.earliest_observed is not None
    assert timeline.earliest_observed["scope"] == "current_ready_library_query_visible"
    for name in HISTORY_NAMES:
        assert (
            graph._stats(
                db_session,
                user_id=C.DEFAULT_USER_ID,
                concept_ids=[_concept_id(db_session, name)],
            )[_concept_id(db_session, name)]["occurrence_count"]
            == before[name]
        )
    # Public current-only timeline helper and user isolation.
    api_timeline = concept_timeline_for_user(
        db_session, user_id=C.DEFAULT_USER_ID, concept_id=concept_ids[0]
    )
    assert all(
        occ["version_id"] == runtime.v2_id
        for item in api_timeline.timeline
        for c in item.courses
        for d in c["documents"]
        for occ in d["occurrences"]
    )
    assert (
        graph.concept_timeline(
            db_session, user_id="00000000-0000-4000-8000-000000009999", concept_id=concept_ids[0]
        )
        is None
    )


def test_d22_trace_current_only_excludes_stale_old_axes_and_relations(
    db_session,
    runtime,
    mapping,
):
    from app.knowledge_graph.service import trace_concepts

    _add_stale_old_occurrences(db_session, runtime)
    current = trace_concepts(
        db_session, user_id=C.DEFAULT_USER_ID, query="索引", use_retrieval=False
    )
    assert current["axes"]
    for axis in current["axes"]:
        assert all(o["version_id"] == runtime.v2_id for o in axis["occurrences"])
        assert all(
            o["version_id"] == runtime.v2_id
            for term in axis["timeline"]
            for course in term["courses"]
            for doc in course["documents"]
            for o in doc["occurrences"]
        )
    # Explicit whitelist may include the old version, and remains bounded by it.
    explicit = trace_concepts(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        query="索引",
        use_retrieval=False,
        scope=HistoryScope(True, (runtime.v1_id, runtime.v2_id)),
    )
    assert {o["version_id"] for axis in explicit["axes"] for o in axis["occurrences"]} == {
        runtime.v1_id,
        runtime.v2_id,
    }
    assert all(
        o["version_id"] in {runtime.v1_id, runtime.v2_id}
        for axis in explicit["axes"]
        for o in axis["occurrences"]
    )
    only_v2 = trace_concepts(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        query="索引",
        use_retrieval=False,
        scope=HistoryScope(True, (runtime.v2_id,)),
    )
    assert all(
        o["version_id"] == runtime.v2_id for axis in only_v2["axes"] for o in axis["occurrences"]
    )

    # Relation evidence bound to an old version is not shown by current reads,
    # but can be seen only under an explicit whitelist allowing that version.
    suffix = new_uuid()[:8]
    src = Concept(
        id=f"cpt_d22_{suffix}_a",
        user_id=C.DEFAULT_USER_ID,
        name=f"D22甲{suffix}",
        normalized_name=f"d22-{suffix}-a",
        category="concept",
    )
    dst = Concept(
        id=f"cpt_d22_{suffix}_b",
        user_id=C.DEFAULT_USER_ID,
        name=f"D22乙{suffix}",
        normalized_name=f"d22-{suffix}-b",
        category="concept",
    )
    db_session.add_all([src, dst])
    db_session.flush()
    rel = KnowledgeRelation(
        id=new_uuid(),
        user_id=C.DEFAULT_USER_ID,
        source_concept_id=src.id,
        target_concept_id=dst.id,
        relation_type="prerequisite_of",
        confidence=0.5,
        evidence_chunk_id=runtime.v1_child_id,
        evidence_quote="old v1 evidence",
        judge_method="manual",
        cross_semester=False,
        cross_course=False,
    )
    db_session.add(rel)
    db_session.commit()
    assert (
        graph.relation_detail(db_session, user_id=C.DEFAULT_USER_ID, relation=rel).evidence is None
    )
    allowed = graph.relation_detail(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        relation=rel,
        scope=HistoryScope(True, (runtime.v1_id, runtime.v2_id)),
    )
    assert allowed is not None and allowed.evidence is not None
    assert allowed.evidence.version_id == runtime.v1_id


def test_d22_agent_current_trace_filters_stale_history_and_keeps_history_path_scoped(
    db_session, runtime, mapping
):
    from app.knowledge_graph.service import trace_concepts

    _add_stale_old_occurrences(db_session, runtime)
    services = AgentServices(
        db=db_session,
        user_id=C.DEFAULT_USER_ID,
        include_history=False,
        retrieve=lambda db, **kw: retrieve(
            db, provider=runtime.provider, store=runtime.store, **kw
        ),
        trace=functools.partial(trace_concepts, provider=runtime.provider, store=runtime.store),
    )
    for query in ("索引", "事务"):
        result = services.trace_knowledge({"query": query, "top_n": 5})
        assert result["evidence"]
        assert all(item["version_id"] == runtime.v2_id for item in result["evidence"])
        assert all(
            occ["version_id"] == runtime.v2_id
            for axis in result["trace"]["axes"]
            for occ in axis["occurrences"]
        )
        assert runtime.v1_id not in json.dumps(result, ensure_ascii=False)

    history = AgentServices(
        db=db_session,
        user_id=C.DEFAULT_USER_ID,
        include_history=True,
        version_ids=[runtime.v1_id, runtime.v2_id],
        retrieve=lambda db, **kw: retrieve(
            db, provider=runtime.provider, store=runtime.store, **kw
        ),
        trace=functools.partial(trace_concepts, provider=runtime.provider, store=runtime.store),
    ).trace_knowledge({"query": "索引", "top_n": 5})
    assert history["trace"]["history_mode"] == "scoped_retrieval_only"
    assert history["trace"]["axes"] == [] and history["trace"]["relations"] == []
    assert {item["version_id"] for item in history["evidence"]} <= {
        runtime.v1_id,
        runtime.v2_id,
    }
    only_v1 = AgentServices(
        db=db_session,
        user_id=C.DEFAULT_USER_ID,
        include_history=True,
        version_ids=[runtime.v1_id],
        retrieve=lambda db, **kw: retrieve(
            db, provider=runtime.provider, store=runtime.store, **kw
        ),
        trace=functools.partial(trace_concepts, provider=runtime.provider, store=runtime.store),
    ).trace_knowledge({"query": "索引", "top_n": 5})
    assert only_v1["evidence"]
    assert {item["version_id"] for item in only_v1["evidence"]} == {runtime.v1_id}


def test_d22_adapter_trace_rejects_old_occurrence_and_explicit_history_stays_whitelisted(
    db_engine, db_session, runtime, mapping, tmp_path
):
    from app.experiments.stage08_adapter import EXP3

    from tests.unit.test_stage08_adapter import _adapter, _history_query, _package, _plan

    runtime_input, _ = _package(tmp_path, runtime, mapping)
    adapter = _adapter(db_engine, runtime, mapping, tmp_path)
    _add_stale_old_occurrences(db_session, runtime)
    # R7 quality gate removed generic standalone concepts from q001's wording
    # (程序设计/排序/算法); use a query naming surviving concepts so this test
    # still exercises the current-only trace axes filter.
    query = {"id": "q001", "query": "数据库中的索引有什么作用？"}
    plan = _plan(group="cross_semester_trace", adapter=adapter, runtime_input=runtime_input)
    # Group-specific experiment id for exp3 trace.
    plan["experiment_id"] = EXP3
    result = adapter.execute(query=query, group_id="cross_semester_trace", plan=plan, context={})
    assert result["status"] == "ok", result.get("error")
    assert result["trace_status"] == "available" and result["trace"]["axes"]
    assert all(
        occ["version_id"] == runtime.v2_id
        for axis in result["trace"]["axes"]
        for occ in axis["occurrences"]
    )
    assert all(
        occ["version_id"] == runtime.v2_id
        for axis in result["trace"]["axes"]
        for term in axis["timeline"]
        for course in term["courses"]
        for doc in course["documents"]
        for occ in doc["occurrences"]
    )
    assert runtime.v1_id not in json.dumps(result, ensure_ascii=False)
    q014 = adapter.execute(
        query=_history_query(mapping, "q014"),
        group_id="cross_semester_trace",
        plan=plan,
        context={},
    )
    assert q014["status"] == "ok", q014.get("error")
    assert set(q014["retrieved_version_ids"]) == {runtime.v1_id, runtime.v2_id}
    assert set(q014["extra_evidence_version_ids"]) <= {runtime.v1_id, runtime.v2_id}
    q028 = adapter.execute(
        query=_history_query(mapping, "q028"),
        group_id="cross_semester_trace",
        plan=plan,
        context={},
    )
    assert q028["status"] == "ok", q028.get("error")
    assert set(q028["retrieved_version_ids"]) == {runtime.v1_id}
    assert set(q028["extra_evidence_version_ids"]) <= {runtime.v1_id}
    assert runtime.v2_id not in json.dumps(q028, ensure_ascii=False)


def test_d22_adapter_trace_validator_fails_closed_for_old_or_unknown_chunk(
    db_engine, runtime, mapping, tmp_path
):
    from app.experiments.stage08_adapter import EXP3

    from tests.unit.test_stage08_adapter import _adapter, _package, _plan

    runtime_input, _ = _package(tmp_path, runtime, mapping)
    adapter = _adapter(db_engine, runtime, mapping, tmp_path)
    plan = _plan(group="cross_semester_trace", adapter=adapter, runtime_input=runtime_input)
    plan["experiment_id"] = EXP3
    mapping_index = adapter._load_runtime(plan)[2]
    with pytest.raises(ValueError, match="TRACE_SCOPE_VIOLATION"):
        adapter._validate_trace_scope(
            {
                "axes": [
                    {
                        "occurrences": [
                            {"chunk_id": runtime.v1_child_id, "version_id": runtime.v1_id}
                        ]
                    }
                ]
            },
            allowed_version_ids={runtime.v2_id},
            mapping_index=mapping_index,
        )
    with pytest.raises(ValueError, match="TRACE_SCOPE_VIOLATION"):
        adapter._validate_trace_scope(
            {
                "axes": [
                    {"occurrences": [{"chunk_id": "unknown-chunk", "version_id": runtime.v2_id}]}
                ]
            },
            allowed_version_ids={runtime.v2_id},
            mapping_index=mapping_index,
        )
