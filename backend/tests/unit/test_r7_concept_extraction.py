"""R7 FR-KGP-01: unified quality gate, pool quotas, global cap, symbols and quotes."""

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
    Semester,
)
from app.utils.ids import make_chunk_id, make_concept_id, new_uuid

_CTR = 0


def _make_doc(
    session,
    *,
    items: list[tuple[str, str | None]],
    doc_type: str = "note",
    title: str = "R7 抽取资料",
    user_id: str = C.DEFAULT_USER_ID,
) -> dict:
    global _CTR
    _CTR += 1
    suffix = _CTR
    semester = Semester(
        user_id=user_id,
        name=f"R7 抽取学期{suffix}",
        academic_year="2026-2027",
        term_no=2,
        start_date="2027-02-20",
    )
    session.add(semester)
    session.flush()
    course = Course(user_id=user_id, semester_id=semester.id, name=f"R7 抽取课程{suffix}")
    session.add(course)
    session.flush()
    document = Document(
        user_id=user_id,
        course_id=course.id,
        title=f"{title}{suffix}",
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
        file_name="r7-concepts.md",
        file_path="documents/00/r7-concepts.md",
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


def _refresh(session, *, user_id: str = C.DEFAULT_USER_ID, global_limit: int = 3000):
    ids, report = graph.refresh_user_concepts_with_report(
        session, user_id=user_id, global_limit=global_limit
    )
    session.commit()
    return ids, report


def _concepts(session, *, user_id: str = C.DEFAULT_USER_ID) -> dict[str, Concept]:
    return {
        concept.name: concept
        for concept in session.query(Concept).filter(Concept.user_id == user_id).all()
    }


def test_ambiguous_dictionary_terms_and_r5_noise_are_filtered_for_all_sources(db_session):
    items = [
        (
            "本文件为第一版复习提纲：关系、条件、图、变量、函数、优化、循环、分支、数组、"
            "程序设计、排序、文件、算法、元素、合理、专属、历史、核验、章节、顺序、编号、"
            "调整、旧版、综合、证据均属说明。",
            None,
        ),
        (
            "二叉树是二叉搜索树的前置基础。",
            "第1章 > 1.1 二叉树",
        ),
    ]
    _make_doc(db_session, items=items, title="R7 噪声过滤")
    _ids, report = _refresh(db_session)
    concepts = set(_concepts(db_session))
    assert "二叉树" in concepts
    assert "二叉搜索树" in concepts
    forbidden = {
        "关系",
        "条件",
        "图",
        "变量",
        "函数",
        "优化",
        "循环",
        "分支",
        "数组",
        "程序设计",
        "排序",
        "文件",
        "算法",
        "元素",
        "合理",
        "专属",
        "历史",
        "核验",
        "章节",
        "顺序",
        "编号",
        "调整",
        "旧版",
        "综合",
        "证据",
        "第一版",
        "复习提纲",
    }
    assert not (concepts & forbidden)
    # Every source (including the dictionary) is recorded when rejected.
    filtered = {(item["display"], item["reason_code"]) for item in report.filtered}
    assert any(display == "关系" and reason == "generic_or_noise" for display, reason in filtered)
    assert all(item["reason_code"] for item in report.filtered)
    assert report.filtered


def test_note_pool_caps_dictionary_at_70_percent_and_reserves_generated(db_session):
    dictionary_text = (
        "梯度下降、导数、矩阵、概率、期望、方差、标准差、极限、积分、偏导数、损失函数、"
        "学习率、线性回归、队列、动态规划、递归、时间复杂度、空间复杂度、最短路径、SQL、"
        "范式、函数依赖、主键、外键、事务、索引、数据库。"
    )
    items = [(dictionary_text, None)] + [
        (f"第{index}段说明。", f"第1章 > 1.{index} 子主题{index:02d}") for index in range(1, 9)
    ]
    _make_doc(db_session, items=items, doc_type="note", title="R7 note 配额")
    _ids, report = _refresh(db_session)
    concepts = _concepts(db_session)
    assert len(concepts) == 15
    generated = [name for name in concepts if name.startswith("子主题")]
    assert len(generated) == 5
    per_doc = report.per_document[0]
    assert per_doc["limit"] == 15
    assert per_doc["dictionary_cap"] == 10
    assert per_doc["dictionary_selected"] == 10
    assert per_doc["generated_selected"] == 5
    assert per_doc["total_selected"] == 15
    assert report.selected_by_source.get("dictionary") == 10
    assert report.selected_by_source.get("heading") == 5


def test_dictionary_borrows_unused_slots_when_generated_is_insufficient(db_session):
    dictionary_text = (
        "梯度下降、矩阵、概率、方差、极限、积分、学习率、线性回归、二叉树、哈希表、队列、动态规划。"
    )
    items = [(dictionary_text, None)] + [
        (f"第{index}段说明。", f"第1章 > 1.{index} 子主题{index:02d}") for index in range(1, 3)
    ]
    _make_doc(db_session, items=items, doc_type="note", title="R7 词典借回空额")
    _ids, report = _refresh(db_session)
    assert len(_concepts(db_session)) == 14
    per_doc = report.per_document[0]
    assert per_doc["dictionary_selected"] == 12
    assert per_doc["generated_selected"] == 2
    assert per_doc["dictionary_selected"] > per_doc["dictionary_cap"]


def test_dictionary_alone_still_respects_document_limit(db_session):
    dictionary_text = (
        "梯度下降、导数、矩阵、概率、期望、方差、标准差、极限、积分、偏导数、损失函数、"
        "学习率、线性回归、队列、动态规划、递归、时间复杂度、空间复杂度、最短路径。"
    )
    _make_doc(db_session, items=[(dictionary_text, None)], doc_type="note", title="R7 上限")
    _ids, report = _refresh(db_session)
    assert len(_concepts(db_session)) == 15
    per_doc = report.per_document[0]
    assert per_doc["dictionary_selected"] == 15
    assert per_doc["generated_selected"] == 0


@pytest.mark.parametrize(
    ("doc_type", "limit"),
    [("slide", 20), ("note", 15), ("paper", 10), ("exercise", 8), ("other", 10)],
)
def test_all_doc_type_limits_are_hard_limits(db_session, doc_type: str, limit: int):
    items = [
        (f"第{index}段说明。", f"第1章 > 1.{index} 知识主题{index:02d}") for index in range(1, 26)
    ]
    _make_doc(db_session, items=items, doc_type=doc_type, title="R7 各类型上限")
    _ids, _report = _refresh(db_session)
    concepts = _concepts(db_session)
    assert len(concepts) == limit
    assert all(name.startswith("知识主题") for name in concepts)


def test_global_cap_blocks_new_concepts_and_auto_occurrences_but_keeps_manual(db_session):
    seeded = _make_doc(
        db_session,
        items=[("二叉树是二叉搜索树的前置基础。", "第1章 > 1.1 二叉树")],
        doc_type="note",
        title="R7 全局上限",
    )
    auto_concepts = [
        Concept(
            id=make_concept_id(),
            user_id=C.DEFAULT_USER_ID,
            name=f"库存词汇{index:04d}",
            normalized_name=graph.normalized_key(
                C.DEFAULT_USER_ID, graph.normalize_concept(f"库存词汇{index:04d}")
            ),
            category="concept",
        )
        for index in range(3000)
    ]
    db_session.add_all(auto_concepts)
    manual = Concept(
        id=make_concept_id(),
        user_id=C.DEFAULT_USER_ID,
        name="人工保留概念",
        normalized_name=graph.normalized_key(C.DEFAULT_USER_ID, "人工保留概念"),
        category="concept",
    )
    db_session.add(manual)
    db_session.flush()
    manual_occurrence = ConceptOccurrence(
        id=new_uuid(),
        user_id=C.DEFAULT_USER_ID,
        concept_id=manual.id,
        chunk_id=seeded["chunk_ids"][0],
        version_id=seeded["version"].id,
        semester_id=seeded["semester"].id,
        course_id=seeded["course"].id,
        occurrence_weight=1.0,
        extract_method="manual",
    )
    db_session.add(manual_occurrence)
    db_session.commit()
    before = db_session.query(Concept).count()
    assert before == 3001

    _ids, report = _refresh(db_session, global_limit=3000)
    concepts = _concepts(db_session)
    assert db_session.query(Concept).count() == before
    assert "二叉树" not in concepts
    assert any(
        item["display"] == "二叉树" and item["reason_code"] == "global_concept_limit_reached"
        for item in report.skipped_by_global_cap
    )
    assert report.new_concepts_admitted == 0
    kept_manual = db_session.get(Concept, manual.id)
    kept_occurrence = db_session.get(ConceptOccurrence, manual_occurrence.id)
    assert kept_manual is not None and kept_occurrence is not None
    assert kept_occurrence.extract_method == "manual"

    _ids2, report2 = _refresh(db_session, global_limit=3000)
    assert db_session.query(Concept).count() == before
    assert report2.new_concepts_admitted == 0
    assert db_session.get(ConceptOccurrence, manual_occurrence.id) is not None


def test_global_cap_ranks_reviewed_dictionary_before_keyword(db_session):
    items = [
        ("二叉树是二叉搜索树的前置基础。傅里叶变换把时域信号映射到频域。", None),
        ("傅里叶变换与频域分析。", None),
    ]
    _make_doc(db_session, items=items, doc_type="note", title="R7 全局排序")
    _ids, report = _refresh(db_session, global_limit=2)
    concepts = _concepts(db_session)
    assert len(concepts) == 2
    assert {"二叉树", "二叉搜索树"} <= set(concepts)
    assert "傅里叶" not in concepts
    assert report.new_concepts_admitted == 2
    skipped = {item["display"] for item in report.skipped_by_global_cap}
    assert "傅里叶" in skipped


def test_symbol_sensitive_normalization_and_heap_sort_longest_match(db_session):
    assert graph.normalize_concept("C++") == "c++"
    assert graph.normalize_concept("C#") == "c#"
    assert graph.normalize_concept("C") == "c"
    assert (
        len(
            {
                graph.normalize_concept("C"),
                graph.normalize_concept("C++"),
                graph.normalize_concept("C#"),
            }
        )
        == 3
    )

    _make_doc(
        db_session,
        items=[
            (
                "堆排序是一种高效排序算法。C++ 与 C# 是不同语言，C 也不能与 C++ 混同。",
                "第1章 > 1.1 堆排序",
            )
        ],
        doc_type="note",
        title="R7 符号规范化",
    )
    _ids, _report = _refresh(db_session)
    concepts = set(_concepts(db_session))
    assert "堆排序" in concepts
    assert "堆" not in concepts
    assert "排序" not in concepts
    assert "C++" in concepts and "C#" in concepts and "C" not in concepts


def test_section_title_quality_rules_reject_multi_topic_and_sentence_titles():
    assert graph.extract_section_title("第1章 > 1.1 变量与控制结构") is None
    assert graph.extract_section_title("第1章 > 1.2 函数与数组") is None
    assert graph.extract_section_title("第1章 > 1.3 算法初步与后续课程衔接") is None
    assert graph.extract_section_title("第1章 > 1.4 第一版 复习提纲") is None
    assert graph.extract_section_title("第1章 > 1.5 R7 跨版本去重与回补 v1") is None
    assert graph.extract_section_title("第1章 > 1.6 知识点是学科术语。") is None
    assert graph.extract_section_title("第3章 > 3.2 二叉树") == "二叉树"
    assert graph.extract_section_title("第2章 > 2.1 梯度下降法") == "梯度下降"


def test_keyword_minimum_evidence_and_title_too_short_rules():
    assert (
        graph._quality_rejection("傅里叶", source="keyword", count=1, definition_hit=False)
        == "insufficient_keyword_evidence"
    )
    assert graph._quality_rejection("傅里叶", source="keyword", count=2) is None
    assert (
        graph._quality_rejection("傅里叶", source="keyword", count=1, definition_hit=True) is None
    )
    assert graph._quality_rejection("堆", source="dictionary") == "too_short"
    assert graph._quality_rejection("关系", source="dictionary") == "generic_or_noise"
    assert graph._quality_rejection("元素", source="dictionary") == "generic_or_noise"
    assert graph._quality_rejection("梯度下降", source="dictionary", reviewed=True) is None
    assert graph._quality_rejection("a" * 5, source="heading", reviewed=True) is None
    assert graph._quality_rejection("a" * 31, source="heading", reviewed=True) == "too_long"


def test_quote_kinds_and_cross_course_semester_provenance(db_session):
    first = _make_doc(
        db_session,
        items=[("二叉树是一种树结构。", "第1章 > 1.1 二叉树")],
        doc_type="note",
        title="R7 交叉课程 A",
    )
    second = _make_doc(
        db_session,
        items=[("二叉树在另一门课中用于检索。", "第2章 > 2.1 树结构")],
        doc_type="note",
        title="R7 交叉课程 B",
    )
    _ids, _report = _refresh(db_session)
    concepts = _concepts(db_session)
    assert "二叉树" in concepts
    concept = concepts["二叉树"]
    detail = graph.concept_detail(db_session, user_id=C.DEFAULT_USER_ID, concept_id=concept.id)
    assert detail is not None
    assert len(detail.occurrences) == 2
    assert {item.chunk_id for item in detail.occurrences} == {
        first["chunk_ids"][0],
        second["chunk_ids"][0],
    }
    assert all(
        item.quote_kind == "sentence" and "二叉树" in item.quote for item in detail.occurrences
    )
    assert len(detail.semesters) == 2

    occurrences = (
        db_session.query(ConceptOccurrence).filter(ConceptOccurrence.concept_id == concept.id).all()
    )
    by_chunk = {occ.chunk_id: occ for occ in occurrences}
    for seeded in (first, second):
        occ = by_chunk[seeded["chunk_ids"][0]]
        assert occ.version_id == seeded["version"].id
        assert occ.course_id == seeded["course"].id
        assert occ.semester_id == seeded["semester"].id
