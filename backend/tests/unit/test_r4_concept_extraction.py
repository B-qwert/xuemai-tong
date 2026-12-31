"""R4 FR-KGP-01: deterministic heading/keyword concept extraction and provenance."""

from __future__ import annotations

import hashlib

from app.core import constants as C
from app.knowledge_graph import service as graph
from app.models import (
    Chunk,
    Concept,
    ConceptOccurrence,
    Course,
    Document,
    DocumentVersion,
    Semester,
)
from app.utils.ids import make_chunk_id


def _make_doc(
    session,
    *,
    items: list[tuple[str, str | None]],
    doc_type: str = "note",
    title: str = "R4 抽取测试资料",
    user_id: str = C.DEFAULT_USER_ID,
) -> dict:
    semester = Semester(
        user_id=user_id,
        name="R4 抽取学期",
        academic_year="2025-2026",
        term_no=2,
        start_date="2026-02-20",
    )
    session.add(semester)
    session.flush()
    course = Course(user_id=user_id, semester_id=semester.id, name="R4 抽取课程")
    session.add(course)
    session.flush()
    document = Document(
        user_id=user_id,
        course_id=course.id,
        title=title,
        doc_type=doc_type,
        version_count=1,
    )
    session.add(document)
    session.flush()
    seed_text = "|".join(content for content, _section in items)
    version = DocumentVersion(
        user_id=user_id,
        document_id=document.id,
        version_no=1,
        file_name="r4-concepts.md",
        file_path="documents/00/r4-concepts.md",
        file_ext="md",
        file_size=max(1, len(seed_text.encode("utf-8"))),
        sha256=hashlib.sha256(f"{document.id}:{seed_text}".encode()).hexdigest(),
        status=C.DocumentStatus.READY.value,
        chunk_count=len(items),
        parent_chunk_count=1,
    )
    session.add(version)
    session.flush()
    document.current_version_id = version.id
    parent_id = make_chunk_id(version.id, 0, "parent")
    parent_text = " ".join(content for content, _section in items)
    session.add(
        Chunk(
            id=parent_id,
            user_id=user_id,
            version_id=version.id,
            chunk_index=0,
            chunk_type="parent",
            content=parent_text,
            char_count=len(parent_text),
            content_hash=hashlib.sha256(parent_text.encode()).hexdigest(),
        )
    )
    chunk_ids = []
    for index, (content, section) in enumerate(items, start=1):
        chunk_id = make_chunk_id(version.id, index, "child")
        chunk_ids.append(chunk_id)
        session.add(
            Chunk(
                id=chunk_id,
                user_id=user_id,
                version_id=version.id,
                parent_id=parent_id,
                chunk_index=index,
                chunk_type="child",
                content=content,
                char_count=len(content),
                page_start=index if section else None,
                section_path=section,
                content_hash=hashlib.sha256(content.encode()).hexdigest(),
            )
        )
    session.commit()
    return {
        "semester": semester,
        "course": course,
        "document": document,
        "version": version,
        "chunk_ids": chunk_ids,
    }


def _concept_map(session, user_id: str = C.DEFAULT_USER_ID) -> dict[str, Concept]:
    return {
        concept.name: concept
        for concept in session.query(Concept).filter(Concept.user_id == user_id).all()
    }


def _refresh_and_commit(session) -> list[str]:
    ids = graph.refresh_user_concepts(session, user_id=C.DEFAULT_USER_ID)
    session.commit()
    return ids


def test_section_heading_and_document_keywords_are_extracted_with_real_locations(db_session):
    seeded = _make_doc(
        db_session,
        items=[
            ("傅里叶变换把时域信号映射到频域，频谱分析依赖正交基。", "第2章 > 2.1 信号分析"),
            ("傅里叶级数是傅里叶分析的基础。", "第2章 > 2.2 频域分析"),
        ],
        title="R4 信号与频域笔记",
    )
    _refresh_and_commit(db_session)
    concepts = _concept_map(db_session)
    # Heading (not in BASE_TERMS) and deterministic TF-IDF/POS keyword candidate.
    assert "信号分析" in concepts
    assert "傅里叶" in concepts
    assert "傅里叶" not in graph.BASE_TERMS
    assert "信号分析" not in graph.BASE_TERMS

    heading = graph.concept_detail(
        db_session, user_id=C.DEFAULT_USER_ID, concept_id=concepts["信号分析"].id
    )
    assert heading is not None
    assert [item.chunk_id for item in heading.occurrences] == [seeded["chunk_ids"][0]]
    assert heading.occurrences[0].section == "第2章 > 2.1 信号分析"
    # R7: a heading-only concept returns its section explicitly, never a chunk
    # prefix masquerading as a sentence-level quote.
    assert heading.occurrences[0].quote_kind == "section"
    assert "信号分析" in heading.occurrences[0].quote

    keyword = graph.concept_detail(
        db_session, user_id=C.DEFAULT_USER_ID, concept_id=concepts["傅里叶"].id
    )
    assert keyword is not None and keyword.occurrences
    assert keyword.occurrences[0].chunk_id == seeded["chunk_ids"][0]
    assert keyword.occurrences[0].quote_kind == "sentence"
    assert "傅里叶" in keyword.occurrences[0].quote
    occ = (
        db_session.query(ConceptOccurrence)
        .filter(
            ConceptOccurrence.concept_id == concepts["傅里叶"].id,
            ConceptOccurrence.chunk_id == seeded["chunk_ids"][0],
        )
        .one()
    )
    assert occ.version_id == seeded["version"].id
    assert occ.course_id == seeded["course"].id
    assert occ.semester_id == seeded["semester"].id
    assert occ.extract_method == "keyword"

    timeline = graph.concept_timeline(
        db_session, user_id=C.DEFAULT_USER_ID, concept_id=concepts["信号分析"].id
    )
    assert timeline is not None and timeline.total_occurrences >= 1
    document_entry = timeline.timeline[0].courses[0]["documents"][0]
    assert document_entry["document"]["id"] == seeded["document"].id
    assert any(item["chunk_id"] == seeded["chunk_ids"][0] for item in document_entry["occurrences"])


def test_section_alias_merges_exact_canonical_and_does_not_create_duplicate_node(db_session):
    _make_doc(
        db_session,
        items=[("梯度下降通过迭代更新参数。", "第3章 > 3.2 梯度下降法")],
        title="R4 梯度下降笔记",
    )
    _refresh_and_commit(db_session)
    concepts = _concept_map(db_session)
    assert "梯度下降" in concepts
    assert "梯度下降法" not in concepts
    assert "梯度下降" in graph.BASE_TERMS.values()


def test_refresh_is_idempotent_with_stable_ids_and_no_duplicate_occurrences(db_session):
    _make_doc(
        db_session,
        items=[
            ("傅里叶变换把时域信号映射到频域。", "第2章 信号分析"),
            ("频谱分析依赖正交基做投影。", "第2章 信号分析"),
        ],
        title="R4 幂等笔记",
    )
    _refresh_and_commit(db_session)
    first = {name: concept.id for name, concept in _concept_map(db_session).items()}
    assert first
    concept_count = db_session.query(Concept).count()
    occurrence_count = db_session.query(ConceptOccurrence).count()

    _refresh_and_commit(db_session)
    second = {name: concept.id for name, concept in _concept_map(db_session).items()}
    assert second == first
    assert db_session.query(Concept).count() == concept_count
    assert db_session.query(ConceptOccurrence).count() == occurrence_count
    # Same concept is reused across two children and both locations survive.
    signal = _concept_map(db_session)["信号分析"]
    detail = graph.concept_detail(db_session, user_id=C.DEFAULT_USER_ID, concept_id=signal.id)
    assert detail is not None and len(detail.occurrences) == 2
    assert len({item.chunk_id for item in detail.occurrences}) == 2


def test_section_titles_strip_numbering_boilerplate_and_reject_numeric_only():
    assert graph.extract_section_title("第1章 > 1.0") is None
    assert graph.extract_section_title("第3章 > 3.2 二叉树") == "二叉树"
    assert graph.extract_section_title("第三章 核函数") == "核函数"
    assert graph.extract_section_title("3.2.1 对偶问题") == "对偶问题"
    assert graph.extract_section_title("本章小结") is None
    assert graph.extract_section_title("第2章 > 2.1 梯度下降法") == "梯度下降"
    assert graph.extract_section_title("") is None
    assert graph.extract_section_title(None) is None


def test_empty_content_and_generic_stopword_only_text_create_no_concepts(db_session):
    _make_doc(db_session, items=[("", None)], title="R4 空内容")
    assert _refresh_and_commit(db_session) == []
    assert db_session.query(Concept).count() == 0


def test_generic_stopword_sentence_does_not_create_noise_concepts(db_session):
    _make_doc(
        db_session,
        items=[("我们使用方法分析系统问题，结果很重要。", None)],
        title="R4 噪声文本",
    )
    assert _refresh_and_commit(db_session) == []
    assert db_session.query(Concept).count() == 0


def test_generated_concepts_respect_per_document_limit(db_session):
    items = [(f"第{index}段说明。", f"第1章 > 知识点{index:02d}甲") for index in range(1, 13)]
    _make_doc(
        db_session,
        items=items,
        doc_type="exercise",
        title="R4 每文档上限",
    )
    _refresh_and_commit(db_session)
    concepts = _concept_map(db_session)
    # exercise limit is 8 from frozen 06 §3.4; no dictionary terms exist here.
    assert len(concepts) == 8
    assert all(name.startswith("知识点") for name in concepts)
