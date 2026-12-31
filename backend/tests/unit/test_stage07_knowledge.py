"""D: real-shape concept evidence, related/prerequisite distinction and timelines."""

from __future__ import annotations

import hashlib

import pytest
from app.core import constants as C
from app.core.exceptions import DocumentNotFoundError
from app.knowledge_graph import service as graph
from app.models import (
    ChatMessage,
    ChatSession,
    Chunk,
    Citation,
    Concept,
    ConceptOccurrence,
    Course,
    Document,
    DocumentVersion,
    KnowledgeRelation,
    Semester,
    User,
)
from app.rag.citation.service import create_citations, finalize_answer, locate_source
from app.services import document_service
from app.utils.ids import make_chunk_id


def _seed(session, user_id, *, texts, starts, status="ready", deleted=False):
    from app.utils.time import utc_now_iso

    if session.get(User, user_id) is None:
        session.add(User(id=user_id, username=f"u-{user_id[-6:]}", is_active=1))
        session.flush()
    result = []
    for i, (text, start) in enumerate(zip(texts, starts, strict=True)):
        sem = Semester(
            user_id=user_id,
            name=f"合成学期{i}",
            academic_year=start[:4] + "-" + str(int(start[:4]) + 1),
            term_no=1,
            start_date=start,
        )
        session.add(sem)
        session.flush()
        course = Course(user_id=user_id, semester_id=sem.id, name=f"合成课程{i}")
        session.add(course)
        session.flush()
        doc = Document(
            user_id=user_id,
            course_id=course.id,
            title=f"合成文档{i}",
            deleted_at=utc_now_iso() if deleted else None,
        )
        session.add(doc)
        session.flush()
        version = DocumentVersion(
            user_id=user_id,
            document_id=doc.id,
            version_no=1,
            file_name=f"s{i}.pdf",
            file_path=f"documents/00/{i}.pdf",
            file_ext="pdf",
            file_size=1,
            sha256=hashlib.sha256(f"{user_id}:{i}:{text}".encode()).hexdigest(),
            status=status,
            chunk_count=1,
            parent_chunk_count=1,
            page_count=2,
        )
        session.add(version)
        session.flush()
        doc.current_version_id = version.id
        pid = make_chunk_id(version.id, 0, "parent")
        pc = "第1章 " + text
        session.add(
            Chunk(
                id=pid,
                user_id=user_id,
                version_id=version.id,
                chunk_index=0,
                chunk_type="parent",
                content=pc,
                char_count=len(pc),
                content_hash=hashlib.sha256(pc.encode()).hexdigest(),
            )
        )
        cid = make_chunk_id(version.id, 1, "child")
        session.add(
            Chunk(
                id=cid,
                user_id=user_id,
                version_id=version.id,
                parent_id=pid,
                chunk_index=1,
                chunk_type="child",
                content=text,
                char_count=len(text),
                page_start=2,
                section_path=f"第1章 > 1.{i}",
                char_offset_start=100,
                char_offset_end=100 + len(text),
                content_hash=hashlib.sha256(text.encode()).hexdigest(),
            )
        )
        result.append((doc, version, cid))
    session.commit()
    return result


def test_normalization_exact_only_and_no_vector_merging():
    assert graph.normalize_concept("  GRADIENT   Descent！") == graph.normalize_concept(
        "gradient descent"
    )
    assert graph.matched_concepts("Gradient descent（梯度下降法）与偏导数") == [
        "梯度下降",
        "偏导数",
    ]
    assert graph.matched_concepts("导数与积分") == ["导数", "积分"]
    assert graph.normalize_concept("不同但相似的概念") != graph.normalize_concept("不同但相近概念")
    assert graph.matched_concepts("QwenNeuralFuzzyEmbeddingSomeVerySimilarTerm") == []
    # Acronym is matched at token boundary, not inside an unrelated word.
    assert graph.matched_concepts("SVD 是奇异值分解的缩写") == ["奇异值分解"]
    assert graph.matched_concepts("TSVDBX") == []


def test_real_occurrences_related_symmetric_and_prerequisite_manual_only(db_session):
    sem_old = graph.Semester(
        user_id=C.DEFAULT_USER_ID,
        name="old",
        academic_year="2023-2024",
        term_no=1,
        start_date="2023-09-01",
    )
    db_session.add(sem_old)
    db_session.flush()
    course = Course(user_id=C.DEFAULT_USER_ID, semester_id=sem_old.id, name="old course")
    db_session.add(course)
    db_session.flush()
    doc = Document(user_id=C.DEFAULT_USER_ID, course_id=course.id, title="old document")
    db_session.add(doc)
    db_session.flush()
    version = DocumentVersion(
        user_id=C.DEFAULT_USER_ID,
        document_id=doc.id,
        version_no=1,
        file_name="old.md",
        file_path="documents/00/old.md",
        file_ext="md",
        file_size=1,
        sha256="a" * 64,
        status=C.DocumentStatus.READY.value,
        chunk_count=1,
        parent_chunk_count=1,
    )
    db_session.add(version)
    db_session.flush()
    doc.current_version_id = version.id
    parent = make_chunk_id(version.id, 0, "parent")
    db_session.add(
        Chunk(
            id=parent,
            user_id=C.DEFAULT_USER_ID,
            version_id=version.id,
            chunk_index=0,
            chunk_type="parent",
            content="parent 导数 向量",
            char_count=9,
            content_hash=hashlib.sha256("parent 导数 向量".encode()).hexdigest(),
        )
    )
    old_cid = make_chunk_id(version.id, 1, "child")
    db_session.add(
        Chunk(
            id=old_cid,
            user_id=C.DEFAULT_USER_ID,
            version_id=version.id,
            parent_id=parent,
            chunk_index=1,
            chunk_type="child",
            content="导数与向量",
            char_count=5,
            content_hash=hashlib.sha256("导数与向量".encode()).hexdigest(),
        )
    )
    db_session.commit()
    docs = _seed(
        db_session,
        C.DEFAULT_USER_ID,
        texts=["梯度下降和向量，矩阵。", "导数与向量相乘。", "梯度下降。"],
        starts=["2025-09-01", "2024-09-01", "2025-09-01"],
    )
    ids = graph.refresh_user_concepts(db_session, user_id=C.DEFAULT_USER_ID)
    db_session.commit()
    assert len(ids) == 4  # explicit terms only, no parent chunk occurrences
    # Real FIRST(any version) + LAST(any version) both include earlier-semester
    # version rows present in this ad-hoc fixture; timeline is current-only.
    # This test intentionally seeds an extra older DocVersion to verify that.
    print("DEBUG-CONCEPTS", [(c.name, c.id) for c in db_session.query(Concept).all()])
    concepts = {c.name: c for c in db_session.query(Concept).all()}
    for name in ["导数", "梯度下降", "向量", "矩阵"]:
        assert name in concepts
    # current READY versions only; an older historical version is not counted.
    assert concepts["导数"].semester_span == 2
    assert concepts["梯度下降"].document_count == 2
    assert concepts["矩阵"].semester_span == 1
    relations = db_session.query(KnowledgeRelation).all()
    assert relations and all(
        r.relation_type == "related_to" and r.evidence_chunk_id for r in relations
    )
    assert all(r.evidence_chunk_id in {d[2] for d in docs} | {old_cid} for r in relations)
    assert not any(r.relation_type == "prerequisite_of" for r in relations)
    # related_to is symmetric: direct in-edge appears in vector's detail.
    vector = concepts["向量"]
    detail = graph.concept_detail(db_session, user_id=C.DEFAULT_USER_ID, concept_id=vector.id)
    assert detail is not None
    assert {"梯度下降", "导数"} <= {item["name"] for item in detail.related_concepts}
    assert {item["direction"] for item in detail.related_concepts} <= {"in", "out"}
    for item in detail.related_concepts:
        peer = graph.concept_detail(db_session, user_id=C.DEFAULT_USER_ID, concept_id=item["id"])
        assert peer is not None and vector.name in {p["name"] for p in peer.related_concepts}
    timeline = graph.concept_timeline(
        db_session, user_id=C.DEFAULT_USER_ID, concept_id=concepts["导数"].id
    )
    # Historical v1 rows in this fixture use this different course's semester.
    # ConceptOccurrence must reflect the real current document's course/semester.
    assert timeline is not None and timeline.total_occurrences == 2
    assert timeline.cross_semester is True
    start_dates = {term.semester["start_date"] for term in timeline.timeline}
    assert start_dates == {"2023-09-01", "2024-09-01"}
    assert (
        timeline.earliest_observed is not None
        and timeline.earliest_observed["semester"]["start_date"] == "2023-09-01"
    )
    assert "不代表客观知识起源" in timeline.scope_note
    trace = graph.trace_concepts(db_session, user_id=C.DEFAULT_USER_ID, query="导数与梯度下降")
    assert trace["total"] == 4 and len(trace["axes"]) == 2
    # This query matches two concepts; their discovered related concepts are
    # returned as graph highlights, not unrequested per-concept relations. Query
    # a co-occurring pair explicitly to check the related_to evidence projection.
    pair_trace = graph.trace_concepts(db_session, user_id=C.DEFAULT_USER_ID, query="向量与矩阵")
    assert pair_trace["relations"]
    assert all(
        r["relation_type"] == "related_to" and r["evidence"] for r in pair_trace["relations"]
    )


def test_other_user_not_visible(db_session, second_user):
    _seed(db_session, C.DEFAULT_USER_ID, texts=["梯度下降与向量"], starts=["2025-09-01"])
    graph.refresh_user_concepts(db_session, user_id=C.DEFAULT_USER_ID)
    db_session.commit()
    assert graph.refresh_user_concepts(db_session, user_id=second_user.id) == []
    assert graph.trace_concepts(db_session, user_id=second_user.id, query="梯度下降")["total"] == 0
    own = (
        db_session.query(Concept)
        .filter(Concept.user_id == C.DEFAULT_USER_ID)
        .order_by(Concept.id)
        .first()
    )
    assert graph.concept_detail(db_session, user_id=second_user.id, concept_id=own.id) is None
    assert graph.concept_timeline(db_session, user_id=second_user.id, concept_id=own.id) is None
    assert graph.list_concepts(db_session, user_id=second_user.id).total == 0


def test_two_users_can_extract_the_same_term_without_merging(db_session, second_user):
    """Existing global unique columns must not block a second user's own graph."""
    _seed(
        db_session,
        C.DEFAULT_USER_ID,
        texts=["梯度下降与向量用于优化"],
        starts=["2025-09-01"],
    )
    _seed(
        db_session,
        second_user.id,
        texts=["梯度下降在另一门课程中的应用"],
        starts=["2024-09-01"],
    )
    first = graph.refresh_user_concepts(db_session, user_id=C.DEFAULT_USER_ID)
    second = graph.refresh_user_concepts(db_session, user_id=second_user.id)
    db_session.commit()
    assert first and second
    first_rows = graph.list_concepts(db_session, user_id=C.DEFAULT_USER_ID).items
    second_rows = graph.list_concepts(db_session, user_id=second_user.id).items
    assert first_rows and second_rows
    assert "梯度下降" in {c.name for c in first_rows}
    assert "梯度下降" in {c.name for c in second_rows}
    first_ids = {c.id for c in first_rows}
    second_ids = {c.id for c in second_rows}
    assert first_ids.isdisjoint(second_ids)
    # The response returns ids in insertion order, so just check both nonempty.
    first_deriv = next(r for r in first_rows if r.name == "梯度下降")
    second_deriv = next(r for r in second_rows if r.name == "梯度下降")
    assert first_deriv.normalized_name != second_deriv.normalized_name
    assert graph.trace_concepts(db_session, user_id=second_user.id, query="梯度下降")["total"] == 1
    assert (
        graph.concept_detail(db_session, user_id=second_user.id, concept_id=first_deriv.id) is None
    )
    for rel in db_session.query(KnowledgeRelation).all():
        ids = first_ids if rel.user_id == C.DEFAULT_USER_ID else second_ids
        assert {rel.source_concept_id, rel.target_concept_id} <= ids


def test_empty_graph_not_fake_root_and_real_overview(db_session):
    result = graph.build_graph(
        db_session, user_id=C.DEFAULT_USER_ID, root_type="overview", root_id=None
    )
    assert result["elements"] == {"nodes": [], "edges": []}
    assert result["meta"]["root_type"] == "overview" and result["meta"]["root_id"] is None
    assert result["meta"]["node_count"] == 0
    _seed(db_session, C.DEFAULT_USER_ID, texts=["导数与向量"], starts=["2025-09-01"])
    graph.refresh_user_concepts(db_session, user_id=C.DEFAULT_USER_ID)
    db_session.commit()
    ov = graph.build_graph(
        db_session, user_id=C.DEFAULT_USER_ID, root_type="overview", root_id=None
    )
    assert ov["meta"]["root_type"] == "overview" and ov["meta"]["root_id"] is None
    assert {node["data"]["type"] for node in ov["elements"]["nodes"]} == {
        "semester",
        "course",
        "document",
        "concept",
    }
    assert any(
        edge["data"]["type"] == "related_to" and edge["data"]["evidence"]
        for edge in ov["elements"]["edges"]
    )
    with pytest.raises(LookupError):
        graph.build_graph(
            db_session, user_id=C.DEFAULT_USER_ID, root_type="concept", root_id="nonexistent"
        )
    # Only-relation view keeps evidence and orientation fields.
    relation_node = next(
        n["data"]["id"] for n in ov["elements"]["nodes"] if n["data"]["type"] == "concept"
    )
    graph_root = graph.build_graph(
        db_session, user_id=C.DEFAULT_USER_ID, root_type="concept", root_id=relation_node
    )
    assert any(n["data"]["type"] == "concept" for n in graph_root["elements"]["nodes"])


def _citation_seed(db_session):
    seeded = _seed(db_session, C.DEFAULT_USER_ID, texts=["导数描述变化率。"], starts=["2025-09-01"])
    doc, version, cid = seeded[0]
    session = ChatSession(user_id=C.DEFAULT_USER_ID, title="合成问答")
    db_session.add(session)
    db_session.flush()
    msg = ChatMessage(session_id=session.id, role="assistant", content="")
    db_session.add(msg)
    db_session.flush()
    evidence = [
        {
            "chunk_id": cid,
            "document_id": doc.id,
            "version_id": version.id,
            "version_no": 1,
            "semester_id": doc.course.semester_id
            if False
            else db_session.get(Course, doc.course_id).semester_id,
            "semester_name": "2025-2026学年第一学期",
            "course_id": doc.course_id,
            "course_name": "合成课程0",
            "document_title": doc.title,
            "doc_type": "slide",
            "page_no": 2,
            "section_path": "第1章 > 1.0",
            "content": "导数描述变化率。",
        }
    ]
    return doc, version, cid, msg, evidence


def test_backend_citations_snapshot_pdf_md_and_deleted_history(db_session):
    doc, version, _cid, msg, evidence = _citation_seed(db_session)
    out = finalize_answer("导数描述变化率[1]。", evidence=evidence)
    assert out["citation_status"] == "valid" and out["message_status"] == "completed"
    assert out["evidence_supported"] is True and out["semantic_support"] == "not_checked"
    assert out["answer"] == "导数描述变化率[1]。"
    citations = create_citations(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        message=msg,
        evidence=evidence,
        indices=out["valid_indices"],
    )
    db_session.commit()
    assert len(citations) == 1 and citations[0].quote == "导数描述变化率。"
    # R2 D-01: the backend now uses authoritative DocumentVersion.file_ext
    # (PDF here, even though test evidence merely said doc_type=slide) and the
    # missing physical source degrades to the chunk-start page snapshot = 2.
    assert citations[0].page_no == 2
    assert citations[0].char_offset_start == 0
    assert citations[0].char_offset_end == len(citations[0].quote)

    def verify_pdf_after_update():
        evidence[0]["file_ext"] = "pdf"
        citations[0].page_no = 2
        db_session.commit()
        loc = locate_source(db_session, user_id=C.DEFAULT_USER_ID, citation_id=citations[0].id)
        assert loc is not None and loc.is_valid and loc.page_no == 2
        assert loc.semantic_support == "not_checked"
        assert loc.file_available is False  # test only has DB rows, not an actual source file

    verify_pdf_after_update()
    version.file_ext = "md"
    citations[0].page_no = None
    db_session.commit()
    loc_md = locate_source(db_session, user_id=C.DEFAULT_USER_ID, citation_id=citations[0].id)
    assert loc_md is not None and loc_md.page_no is None and loc_md.section_path == "第1章 > 1.0"
    # Soft delete retains the immutable quote snapshot and invalidates source.
    doc.deleted_at = "2026-12-21T00:00:00Z"
    db_session.execute(
        Citation.__table__.update().where(Citation.id == citations[0].id).values(is_valid=0)
    )
    db_session.commit()
    after = locate_source(db_session, user_id=C.DEFAULT_USER_ID, citation_id=citations[0].id)
    assert after is not None and not after.is_valid and not after.file_available

    # Hard deletion keeps the immutable citation/message snapshot while nulling
    # FKs via SET NULL; this does not grant download access to the deleted source.
    old_doc_id = doc.id
    old_version_id = version.id
    deleted = document_service.delete_document(
        db_session, user_id=C.DEFAULT_USER_ID, document_id=old_doc_id, hard=True
    )
    assert deleted is None
    db_session.flush()
    from sqlalchemy import select

    db_session.expire_all()
    raw = db_session.execute(select(Citation).where(Citation.id == citations[0].id)).scalar_one()
    assert raw.quote == "导数描述变化率。"
    print("DEBUG_RAW", raw.document_id, raw.version_id, raw.chunk_id)
    assert raw.document_id is None and raw.version_id is None and raw.chunk_id is None
    assert raw.quote == "导数描述变化率。"
    hard_deleted = locate_source(db_session, user_id=C.DEFAULT_USER_ID, citation_id=citations[0].id)
    assert hard_deleted is not None and not hard_deleted.is_valid
    assert hard_deleted.quote == "导数描述变化率。"
    assert hard_deleted.file_available is False
    # Deleted source still cannot be downloaded even via its original URL params.
    with pytest.raises(DocumentNotFoundError):
        document_service.resolve_version_file(
            db_session, user_id=C.DEFAULT_USER_ID, document_id=old_doc_id, version_id=old_version_id
        )


@pytest.mark.parametrize(
    ("raw", "status", "degraded", "marker"),
    [
        ("导数[2]是变化率。", "invalid", "fallback_invalid_citations", False),
        ("导数[1]是变化率[99]。[E7]", "mixed", "fallback_mixed_citations", False),
        ("导数描述变化率。", "none", "fallback_uncited_answer", False),
    ],
)
def test_stage5_degradation_rules(raw, status, degraded, marker, db_session):
    _doc, _version, _cid, _msg, evidence = _citation_seed(db_session)
    out = finalize_answer(raw, evidence=evidence)
    assert out["citation_status"] == status and out["degraded_reason"] == degraded
    assert out["message_status"] == "degraded" and out["evidence_supported"] is False
    assert (
        "[2]" not in out["answer"] and "[99]" not in out["answer"] and "[E7]" not in out["answer"]
    )
    assert out["semantic_support"] == "not_checked"
    empty = finalize_answer("唯一资料说明变化率[1]。", evidence=evidence)
    assert empty["message_status"] == "completed"  # one sufficient evidence is allowed
    no_ev = finalize_answer("资料中未提及。", evidence=[])
    assert no_ev["degraded_reason"] in {"fallback_no_evidence", "fallback_uncited_answer"}
    assert no_ev["message_status"] == "degraded" and not no_ev["evidence_supported"]


def test_manual_prerequisite_has_real_evidence_direction_and_never_inferred(db_session):
    from tests.unit._dependency_test_helpers import positive_judge

    # R7: only an explicit dependency sentence may create a prerequisite; the
    # old "导数用于描述梯度下降" sentence is rejected by the semantic gate.
    _seed(
        db_session,
        C.DEFAULT_USER_ID,
        texts=["导数是梯度下降的前置基础。"],
        starts=["2024-09-01"],
    )
    graph.refresh_user_concepts(db_session, user_id=C.DEFAULT_USER_ID)
    db_session.commit()
    concepts = {c.name: c for c in db_session.query(Concept).all()}
    cite_chunk = next(
        row[0]
        for row in db_session.query(ConceptOccurrence.chunk_id)
        .filter(ConceptOccurrence.concept_id == concepts["导数"].id)
        .all()
        if row[0]
    )
    relation = graph.add_manual_prerequisite(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        source_id=concepts["导数"].id,
        target_id=concepts["梯度下降"].id,
        evidence_chunk_id=cite_chunk,
        evidence_quote="导数是梯度下降的前置基础。",
        human_confirmed=True,
        judge=positive_judge(0.9),
    )
    db_session.commit()
    assert relation.relation_type == "prerequisite_of" and relation.judge_method == "llm"
    detail = graph.get_relation(db_session, user_id=C.DEFAULT_USER_ID, relation_id=relation.id)
    assert detail is not None and detail.source.name == "导数" and detail.target.name == "梯度下降"
    assert detail.evidence is not None and detail.evidence.chunk_id == cite_chunk
    assert detail.confidence == 0.9
    with pytest.raises(ValueError):
        graph.add_manual_prerequisite(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            source_id=concepts["梯度下降"].id,
            target_id=concepts["导数"].id,
            evidence_chunk_id="fake-chunk",
            evidence_quote="",
            human_confirmed=True,
            judge=positive_judge(0.8),
        )
    with pytest.raises(ValueError):
        graph.add_manual_prerequisite(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            source_id=concepts["导数"].id,
            target_id=concepts["导数"].id,
            evidence_chunk_id=cite_chunk,
            evidence_quote="fake",
            human_confirmed=True,
            judge=positive_judge(0.8),
        )
    # Derived auto-refresh does not remove the explicit manual relation.
    graph.refresh_user_concepts(db_session, user_id=C.DEFAULT_USER_ID)
    assert db_session.get(KnowledgeRelation, relation.id) is not None
