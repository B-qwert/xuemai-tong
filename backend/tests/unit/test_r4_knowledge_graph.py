"""R4 FR-KGP-01/05: concept provenance and evidence-backed prerequisite rules."""

from __future__ import annotations

import hashlib

import pytest
from app.core import constants as C
from app.knowledge_graph import service as graph
from app.models import (
    Chunk,
    Concept,
    ConceptOccurrence,
    Course,
    Document,
    DocumentVersion,
    KnowledgeRelation,
    Semester,
)
from app.utils.ids import make_chunk_id, make_concept_id, new_uuid

from tests.unit._dependency_test_helpers import positive_judge


def _add_child(
    session,
    *,
    user_id: str,
    version_id: str,
    content: str,
    section: str,
) -> str:
    parent_id = make_chunk_id(version_id, 0, "parent")
    session.add(
        Chunk(
            id=parent_id,
            user_id=user_id,
            version_id=version_id,
            chunk_index=0,
            chunk_type="parent",
            content=f"parent {content}",
            char_count=len(content) + 7,
            content_hash=hashlib.sha256(f"parent {content}".encode()).hexdigest(),
        )
    )
    child_id = make_chunk_id(version_id, 1, "child")
    session.add(
        Chunk(
            id=child_id,
            user_id=user_id,
            version_id=version_id,
            parent_id=parent_id,
            chunk_index=1,
            chunk_type="child",
            content=content,
            char_count=len(content),
            page_start=1,
            section_path=section,
            content_hash=hashlib.sha256(content.encode()).hexdigest(),
        )
    )
    session.flush()
    return child_id


def _add_version(
    session,
    *,
    user_id: str,
    document: Document,
    version_no: int,
    content: str,
    section: str,
    current: bool,
    status: str = C.DocumentStatus.READY.value,
) -> tuple[DocumentVersion, str]:
    version = DocumentVersion(
        user_id=user_id,
        document_id=document.id,
        version_no=version_no,
        file_name=f"r4-{document.id}-{version_no}.md",
        file_path=f"documents/00/r4-{document.id}-{version_no}.md",
        file_ext="md",
        file_size=len(content.encode("utf-8")),
        sha256=hashlib.sha256(f"{document.id}:{version_no}:{content}".encode()).hexdigest(),
        status=status,
        chunk_count=1,
        parent_chunk_count=1,
    )
    session.add(version)
    session.flush()
    if current:
        document.current_version_id = version.id
    child_id = _add_child(
        session, user_id=user_id, version_id=version.id, content=content, section=section
    )
    return version, child_id


def _add_occurrence(
    session,
    *,
    user_id: str,
    concept: Concept,
    chunk_id: str,
    version: DocumentVersion,
    course: Course,
) -> None:
    session.add(
        ConceptOccurrence(
            id=new_uuid(),
            user_id=user_id,
            concept_id=concept.id,
            chunk_id=chunk_id,
            version_id=version.id,
            semester_id=course.semester_id,
            course_id=course.id,
            occurrence_weight=1.0,
            extract_method="manual",
        )
    )


def _seed_context(db_session, *, user_id: str = C.DEFAULT_USER_ID) -> dict:
    sem_a = Semester(
        user_id=user_id,
        name="R4 先修学期 A",
        academic_year="2024-2025",
        term_no=1,
        start_date="2024-09-01",
    )
    sem_b = Semester(
        user_id=user_id,
        name="R4 先修学期 B",
        academic_year="2025-2026",
        term_no=1,
        start_date="2025-09-01",
    )
    db_session.add_all([sem_a, sem_b])
    db_session.flush()
    course_a = Course(user_id=user_id, semester_id=sem_a.id, name="R4 先修课程 A")
    course_b = Course(user_id=user_id, semester_id=sem_b.id, name="R4 先修课程 B")
    db_session.add_all([course_a, course_b])
    db_session.flush()

    doc_a = Document(
        user_id=user_id,
        course_id=course_a.id,
        title="R4 先修资料 A",
        doc_type="note",
        version_count=2,
    )
    doc_b = Document(
        user_id=user_id,
        course_id=course_b.id,
        title="R4 先修资料 B",
        doc_type="note",
        version_count=1,
    )
    db_session.add_all([doc_a, doc_b])
    db_session.flush()
    content_a = "先修概念甲是后继概念乙的前置基础，扩展概念丙用于后续说明。"
    version_a, chunk_a = _add_version(
        db_session,
        user_id=user_id,
        document=doc_a,
        version_no=1,
        content=content_a,
        section="第1章 先修概念甲",
        current=True,
    )
    version_a_old, chunk_a_old = _add_version(
        db_session,
        user_id=user_id,
        document=doc_a,
        version_no=2,
        content="旧版内容：先修概念甲、后继概念乙与扩展概念丙。",
        section="第1章 先修概念甲",
        current=False,
    )
    version_b, chunk_b = _add_version(
        db_session,
        user_id=user_id,
        document=doc_b,
        version_no=1,
        content="先修概念甲在另一门课程中复现。",
        section="第1章 先修概念甲",
        current=True,
    )
    concepts = {}
    for name in ("先修概念甲", "后继概念乙", "扩展概念丙"):
        concept = Concept(
            id=make_concept_id(),
            user_id=user_id,
            name=name,
            normalized_name=graph.normalized_key(user_id, graph.normalize_concept(name)),
            category="concept",
        )
        db_session.add(concept)
        concepts[name] = concept
    db_session.flush()
    for concept in concepts.values():
        _add_occurrence(
            db_session,
            user_id=user_id,
            concept=concept,
            chunk_id=chunk_a,
            version=version_a,
            course=course_a,
        )
    # R7: separate real chunks whose sentences genuinely assert the reverse
    # direction and a 3-node cycle. A swapped request without such evidence is
    # rejected by the deterministic direction gate.
    parent_b = make_chunk_id(version_b.id, 0, "parent")
    chunks_extra: dict[str, str] = {}
    extra_texts = {
        "rev_ba": "后继概念乙是先修概念甲的前置基础。",
        "b_c": "后继概念乙是扩展概念丙的前置基础。",
        "c_a": "扩展概念丙是先修概念甲的前置基础。",
    }
    extra_pairs = {
        "rev_ba": ("先修概念甲", "后继概念乙"),
        "b_c": ("后继概念乙", "扩展概念丙"),
        "c_a": ("扩展概念丙", "先修概念甲"),
    }
    for offset, (key, text) in enumerate(extra_texts.items(), start=2):
        extra_chunk_id = make_chunk_id(version_b.id, offset, "child")
        db_session.add(
            Chunk(
                id=extra_chunk_id,
                user_id=user_id,
                version_id=version_b.id,
                parent_id=parent_b,
                chunk_index=offset,
                chunk_type="child",
                content=text,
                char_count=len(text),
                page_start=offset,
                section_path=f"第{offset}章 {key}",
                content_hash=hashlib.sha256(text.encode()).hexdigest(),
            )
        )
        db_session.flush()
        chunks_extra[key] = extra_chunk_id
        for concept_name in extra_pairs[key]:
            _add_occurrence(
                db_session,
                user_id=user_id,
                concept=concepts[concept_name],
                chunk_id=extra_chunk_id,
                version=version_b,
                course=course_b,
            )
    _add_occurrence(
        db_session,
        user_id=user_id,
        concept=concepts["先修概念甲"],
        chunk_id=chunk_b,
        version=version_b,
        course=course_b,
    )
    db_session.commit()
    return {
        "docs": {"a": doc_a, "b": doc_b},
        "versions": {"a": version_a, "a_old": version_a_old, "b": version_b},
        "chunks": {"a": chunk_a, "a_old": chunk_a_old, "b": chunk_b, **chunks_extra},
        "concepts": concepts,
        "courses": {"a": course_a, "b": course_b},
    }


def _register(
    ctx,
    session,
    *,
    source: str,
    target: str,
    confidence: float = 0.9,
    evidence: str = "a",
    judge=None,
):
    return graph.register_prerequisite(
        session,
        user_id=C.DEFAULT_USER_ID,
        source_id=ctx["concepts"][source].id,
        target_id=ctx["concepts"][target].id,
        evidence_chunk_id=ctx["chunks"][evidence],
        human_confirmed=True,
        judge=judge if judge is not None else positive_judge(confidence),
    )


def test_manual_prerequisite_persists_direction_real_evidence_and_cross_flags(db_session):
    ctx = _seed_context(db_session)
    mutation = _register(ctx, db_session, source="先修概念甲", target="后继概念乙", confidence=0.9)
    db_session.commit()
    assert mutation.outcome == "created"
    relation = mutation.relation
    assert relation.relation_type == "prerequisite_of"
    assert relation.judge_method == "llm"
    assert relation.source_concept_id == ctx["concepts"]["先修概念甲"].id
    assert relation.target_concept_id == ctx["concepts"]["后继概念乙"].id
    assert relation.evidence_chunk_id == ctx["chunks"]["a"]
    assert relation.evidence_quote
    assert relation.cross_course == 1
    assert relation.cross_semester == 1

    detail = graph.get_relation(db_session, user_id=C.DEFAULT_USER_ID, relation_id=relation.id)
    assert detail is not None
    assert detail.source.name == "先修概念甲" and detail.target.name == "后继概念乙"
    assert detail.evidence is not None and detail.evidence.chunk_id == ctx["chunks"]["a"]
    assert detail.evidence.is_valid is True
    assert detail.confidence == 0.9
    assert detail.verification_status == "semantic_verified"

    overview = graph.build_graph(
        db_session, user_id=C.DEFAULT_USER_ID, root_type="overview", root_id=None
    )
    edge = next(
        item["data"]
        for item in overview["elements"]["edges"]
        if item["data"]["type"] == "prerequisite_of"
    )
    assert edge["source"] == ctx["concepts"]["先修概念甲"].id
    assert edge["target"] == ctx["concepts"]["后继概念乙"].id
    assert edge["directed"] is True
    assert edge["has_evidence"] is True
    assert edge["cycle"] is False
    assert edge["confidence"] == 0.9


def test_concept_detail_exposes_only_current_ready_occurrence_locations(db_session):
    ctx = _seed_context(db_session)
    db_session.add(
        ConceptOccurrence(
            id=new_uuid(),
            user_id=C.DEFAULT_USER_ID,
            concept_id=ctx["concepts"]["先修概念甲"].id,
            chunk_id=ctx["chunks"]["a_old"],
            version_id=ctx["versions"]["a_old"].id,
            semester_id=ctx["courses"]["a"].semester_id,
            course_id=ctx["courses"]["a"].id,
            occurrence_weight=1.0,
            extract_method="keyword",
        )
    )
    db_session.commit()
    detail = graph.concept_detail(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        concept_id=ctx["concepts"]["先修概念甲"].id,
    )
    assert detail is not None
    occurrence_ids = {item.chunk_id for item in detail.occurrences}
    assert {ctx["chunks"]["a"], ctx["chunks"]["b"]} <= occurrence_ids
    assert ctx["chunks"]["a_old"] not in occurrence_ids
    assert all(item.quote and item.section for item in detail.occurrences)
    # Conceptual locations are real child chunks, not parent blocks.
    assert all(not item.chunk_id.endswith("_parent") for item in detail.occurrences)


def test_self_loop_fake_old_wrong_and_unrelated_evidence_are_rejected(db_session):
    ctx = _seed_context(db_session)
    source = ctx["concepts"]["先修概念甲"].id
    target = ctx["concepts"]["后继概念乙"].id

    def _call(**overrides):
        kwargs = {
            "user_id": C.DEFAULT_USER_ID,
            "source_id": source,
            "target_id": target,
            "evidence_chunk_id": ctx["chunks"]["a"],
            "human_confirmed": True,
            "judge": positive_judge(),
        }
        kwargs.update(overrides)
        return graph.register_prerequisite(db_session, **kwargs)

    with pytest.raises(ValueError, match="不能自环"):
        _call(target_id=source)
    with pytest.raises(ValueError, match=r"真实证据|可定位"):
        _call(evidence_chunk_id="fake-chunk")
    with pytest.raises(ValueError, match="当前 READY"):
        _call(evidence_chunk_id=ctx["chunks"]["a_old"])
    # chunk_b contains only concept A, so it is related evidence at best, not
    # evidence for an A -> B prerequisite.
    with pytest.raises(ValueError, match="同时包含"):
        _call(evidence_chunk_id=ctx["chunks"]["b"])
    with pytest.raises(ValueError, match="原文"):
        _call(evidence_quote="伪造的原文引用")
    assert db_session.query(KnowledgeRelation).count() == 0


@pytest.mark.parametrize("confidence", [0.0, 0.59, 1.01, float("nan"), True])
def test_invalid_or_low_judge_confidence_never_creates_relation(db_session, confidence):
    ctx = _seed_context(db_session)
    with pytest.raises(ValueError):
        _register(ctx, db_session, source="先修概念甲", target="后继概念乙", confidence=confidence)
    assert db_session.query(KnowledgeRelation).count() == 0


def test_duplicate_forward_registration_is_idempotent_and_higher_confidence_updates(db_session):
    ctx = _seed_context(db_session)
    first = _register(ctx, db_session, source="先修概念甲", target="后继概念乙", confidence=0.8)
    second = _register(ctx, db_session, source="先修概念甲", target="后继概念乙", confidence=0.8)
    assert first.outcome == "created"
    assert second.outcome == "unchanged"
    assert second.relation.id == first.relation.id
    assert db_session.query(KnowledgeRelation).count() == 1

    higher = _register(ctx, db_session, source="先修概念甲", target="后继概念乙", confidence=0.95)
    assert higher.outcome == "updated"
    assert higher.relation.id == first.relation.id
    assert higher.relation.confidence == 0.95
    lower = _register(ctx, db_session, source="先修概念甲", target="后继概念乙", confidence=0.7)
    assert lower.outcome == "unchanged"
    assert lower.relation.confidence == 0.95
    assert (
        db_session.query(KnowledgeRelation)
        .filter(KnowledgeRelation.relation_type == "prerequisite_of")
        .count()
        == 1
    )


def test_reverse_conflict_keeps_higher_and_downgrades_the_other_to_related(db_session):
    ctx = _seed_context(db_session)
    first = _register(ctx, db_session, source="先修概念甲", target="后继概念乙", confidence=0.9)
    reverse = _register(
        ctx,
        db_session,
        source="后继概念乙",
        target="先修概念甲",
        confidence=0.8,
        evidence="rev_ba",
    )
    assert reverse.outcome == "reverse_conflict_kept_existing"
    assert reverse.relation.id == first.relation.id
    assert reverse.related_relation_id is not None
    prerequisites = (
        db_session.query(KnowledgeRelation)
        .filter(KnowledgeRelation.relation_type == "prerequisite_of")
        .all()
    )
    assert len(prerequisites) == 1
    assert prerequisites[0].source_concept_id == ctx["concepts"]["先修概念甲"].id
    assert prerequisites[0].target_concept_id == ctx["concepts"]["后继概念乙"].id
    related = db_session.get(KnowledgeRelation, reverse.related_relation_id)
    assert related is not None and related.relation_type == "related_to"
    assert related.source_concept_id != related.target_concept_id

    # A later refresh must not promote this downgraded related edge back into a
    # prerequisite, nor overwrite the explicit manual relation.
    graph.refresh_user_concepts(db_session, user_id=C.DEFAULT_USER_ID)
    db_session.commit()
    refreshed = db_session.get(KnowledgeRelation, related.id)
    assert refreshed is not None and refreshed.relation_type == "related_to"
    assert all(
        row.relation_type == "prerequisite_of"
        for row in db_session.query(KnowledgeRelation).filter(
            KnowledgeRelation.id == first.relation.id
        )
    )


def test_reverse_conflict_with_higher_new_confidence_replaces_direction(db_session):
    ctx = _seed_context(db_session)
    first = _register(ctx, db_session, source="先修概念甲", target="后继概念乙", confidence=0.7)
    replacement = _register(
        ctx,
        db_session,
        source="后继概念乙",
        target="先修概念甲",
        confidence=0.95,
        evidence="rev_ba",
    )
    assert replacement.outcome == "reverse_conflict_replaced_existing"
    assert replacement.relation.source_concept_id == ctx["concepts"]["后继概念乙"].id
    assert replacement.relation.target_concept_id == ctx["concepts"]["先修概念甲"].id
    assert replacement.related_relation_id is not None
    old = db_session.get(KnowledgeRelation, first.relation.id)
    assert old is not None and old.relation_type == "related_to"
    assert (
        db_session.query(KnowledgeRelation)
        .filter(KnowledgeRelation.relation_type == "prerequisite_of")
        .count()
        == 1
    )


def test_dependency_cycle_is_allowed_and_marked_on_graph_edges(db_session):
    ctx = _seed_context(db_session)
    a_b = _register(ctx, db_session, source="先修概念甲", target="后继概念乙", confidence=0.8)
    b_c = _register(
        ctx,
        db_session,
        source="后继概念乙",
        target="扩展概念丙",
        confidence=0.8,
        evidence="b_c",
    )
    assert a_b.outcome == "created" and b_c.outcome == "created"
    db_session.commit()

    acyclic = graph.build_graph(
        db_session, user_id=C.DEFAULT_USER_ID, root_type="overview", root_id=None
    )
    acyclic_edges = [
        edge["data"]
        for edge in acyclic["elements"]["edges"]
        if edge["data"]["type"] == "prerequisite_of"
    ]
    assert len(acyclic_edges) == 2
    assert all(edge["cycle"] is False for edge in acyclic_edges)

    c_a = _register(
        ctx,
        db_session,
        source="扩展概念丙",
        target="先修概念甲",
        confidence=0.8,
        evidence="c_a",
    )
    assert c_a.outcome == "created"
    db_session.commit()
    cyclic = graph.build_graph(
        db_session, user_id=C.DEFAULT_USER_ID, root_type="overview", root_id=None
    )
    cyclic_edges = [
        edge["data"]
        for edge in cyclic["elements"]["edges"]
        if edge["data"]["type"] == "prerequisite_of"
    ]
    assert len(cyclic_edges) == 3
    assert all(edge["cycle"] is True for edge in cyclic_edges)


def test_non_current_evidence_relation_is_not_rendered_as_prerequisite(db_session):
    ctx = _seed_context(db_session)
    mutation = _register(ctx, db_session, source="先修概念甲", target="后继概念乙", confidence=0.9)
    for concept in ctx["concepts"].values():
        _add_occurrence(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            concept=concept,
            chunk_id=ctx["chunks"]["a_old"],
            version=ctx["versions"]["a_old"],
            course=ctx["courses"]["a"],
        )
    ctx["docs"]["a"].current_version_id = ctx["versions"]["a_old"].id
    db_session.commit()
    db_session.expire_all()
    stored = db_session.get(KnowledgeRelation, mutation.relation.id)
    assert stored is not None and stored.evidence_chunk_id == ctx["chunks"]["a"]
    detail = graph.get_relation(db_session, user_id=C.DEFAULT_USER_ID, relation_id=stored.id)
    assert detail is not None and detail.evidence is None
    # The database still keeps the original real chunk pointer/quote snapshot for
    # audit, but the current-only read boundary does not present it as evidence.
    overview = graph.build_graph(
        db_session, user_id=C.DEFAULT_USER_ID, root_type="overview", root_id=None
    )
    assert not any(
        edge["data"]["type"] == "prerequisite_of" for edge in overview["elements"]["edges"]
    )


def test_other_user_cannot_register_with_foreign_concepts_or_evidence(db_session, second_user):
    ctx = _seed_context(db_session)
    with pytest.raises(ValueError, match="当前用户"):
        graph.register_prerequisite(
            db_session,
            user_id=second_user.id,
            source_id=ctx["concepts"]["先修概念甲"].id,
            target_id=ctx["concepts"]["后继概念乙"].id,
            evidence_chunk_id=ctx["chunks"]["a"],
            human_confirmed=True,
            judge=positive_judge(),
        )
    assert db_session.query(KnowledgeRelation).count() == 0
