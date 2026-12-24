"""Round-2 cross-semester trace without relying only on the fixed dictionary."""

from __future__ import annotations

import hashlib

from app.core import constants as C
from app.knowledge_graph import service as graph
from app.models import Chunk, Course, Document, DocumentVersion, Semester
from app.rag.indexing.service import index_version
from app.rag.indexing.store import ChromaVectorStore
from app.rag.retrieval.hybrid import clear_bm25_cache
from app.utils.ids import make_chunk_id

from tests.unit.test_stage07_retrieval import Embed

QUERY = "星轨校准法"  # deliberately absent from the fixed deterministic lexicon


def _seed(session, tmp_path):
    from app.core.schema_init import ensure_default_user

    ensure_default_user(session)
    store = ChromaVectorStore(persist_dir=tmp_path / "chroma", collection_name="trace_fallback")
    provider = Embed(dim=16)
    created = []
    for n, (year, content) in enumerate(
        [
            ("2023", "早期课堂记录：星轨校准法通过锚点误差迭代完成校准。"),
            ("2024", "后续课程：星轨校准法扩展到多传感器漂移场景。"),
        ]
    ):
        sem = Semester(
            user_id=C.DEFAULT_USER_ID,
            name=f"{year}-{int(year) + 1} 第一学期",
            academic_year=f"{year}-{int(year) + 1}",
            term_no=1,
            start_date=f"{year}-09-01",
        )
        session.add(sem)
        session.flush()
        course = Course(user_id=C.DEFAULT_USER_ID, semester_id=sem.id, name=f"合成课程{n}")
        session.add(course)
        session.flush()
        doc = Document(user_id=C.DEFAULT_USER_ID, course_id=course.id, title=f"合成资料{n}")
        session.add(doc)
        session.flush()
        version = DocumentVersion(
            user_id=C.DEFAULT_USER_ID,
            document_id=doc.id,
            version_no=1,
            file_name=f"s{n}.md",
            file_path=f"documents/00/synth{n}.md",
            file_ext="md",
            file_size=len(content.encode()),
            sha256=hashlib.sha256(f"trace-{n}-{content}".encode()).hexdigest(),
            status=C.DocumentStatus.CHUNKING.value,
            chunk_count=1,
            parent_chunk_count=1,
        )
        session.add(version)
        session.flush()
        doc.current_version_id = version.id
        doc.version_count = 1
        parent_id = make_chunk_id(version.id, 0, "parent")
        session.add(
            Chunk(
                id=parent_id,
                user_id=C.DEFAULT_USER_ID,
                version_id=version.id,
                chunk_index=0,
                chunk_type="parent",
                content="父块 " + content,
                char_count=len(content) + 3,
                content_hash=hashlib.sha256((content + "parent").encode()).hexdigest(),
            )
        )
        child_id = make_chunk_id(version.id, 1, "child")
        session.add(
            Chunk(
                id=child_id,
                user_id=C.DEFAULT_USER_ID,
                version_id=version.id,
                parent_id=parent_id,
                chunk_index=1,
                chunk_type="child",
                content=content,
                char_count=len(content),
                content_hash=hashlib.sha256(content.encode()).hexdigest(),
            )
        )
        session.commit()
        created.append((doc, version, child_id, sem))
    for _doc, version, _child, _sem in created:
        index_version(
            session,
            user_id=C.DEFAULT_USER_ID,
            version_id=version.id,
            provider=provider,
            store=store,
        )
    session.commit()
    clear_bm25_cache()
    return created, provider, store


def test_dictionary_uncovered_concept_gets_cross_semester_hybrid_evidence(db_session, tmp_path):
    created, provider, store = _seed(db_session, tmp_path)
    assert graph.matched_concepts(QUERY) == []
    result = graph.trace_concepts(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        query=QUERY,
        top_n=3,
        provider=provider,
        store=store,
    )
    assert result["axes"] == [] and result["concepts"] == []
    assert result["relations"] == []
    retrieval = result["retrieval"]
    assert retrieval["mode"] == "hybrid" and retrieval["cross_semester"] is True
    assert retrieval["semesters"][0]["start_date"] == "2023-09-01"
    assert retrieval["semesters"][1]["start_date"] == "2024-09-01"
    hits = retrieval["hits"]
    assert len(hits) == 2 and result["total"] == 2
    assert {hit["document_id"] for hit in hits} == {doc.id for doc, *_rest in created}
    assert {hit["chunk_id"] for hit in hits} == {child for _doc, _v, child, _sem in created}
    assert any("早期课堂记录" in hit["content"] for hit in hits)
    assert any("后续课程" in hit["content"] for hit in hits)
    assert "earliest" not in retrieval
    assert "仅本次" in retrieval["scope_note"]


def test_retrieval_fallback_revalidates_supplied_hits_and_does_not_leak_users(db_session, tmp_path):
    _created, _provider, _store = _seed(db_session, tmp_path)
    forged = [
        {
            "chunk_id": "a" * 40 + "_00001_child",
            "document_id": "forged-doc",
            "version_id": "forged-version",
            "content": "伪造原文",
        }
    ]
    foreign = graph.trace_concepts(
        db_session, user_id="foreign-user", query=QUERY, retrieval_hits=forged
    )
    assert foreign["total"] == 0 and foreign["retrieval"]["hits"] == []
    assert foreign["axes"] == []
    # No automatic retrieval call when explicitly disabled (offline graph tests).
    disabled = graph.trace_concepts(
        db_session, user_id=C.DEFAULT_USER_ID, query=QUERY, use_retrieval=False
    )
    assert disabled["total"] == 0 and disabled["axes"] == []
