"""R2 D-03 integration: post-RRF suppression refills Top-K inside one version."""

from __future__ import annotations

import hashlib

from app.core import constants as C
from app.models import Chunk, Course, Document, DocumentVersion, Semester
from app.rag.embedding import EmbeddingResult
from app.rag.indexing.service import index_version
from app.rag.indexing.store import ChromaVectorStore
from app.rag.retrieval.hybrid import clear_bm25_cache, retrieve
from app.utils.ids import make_chunk_id


class _UniformEmbed:
    model_name = "r2-test-double"
    dim = 4

    def embed_documents(self, texts):
        return EmbeddingResult(
            vectors=[[1.0, 0.0, 0.0, 0.0] for _ in texts],
            dim=self.dim,
            model=self.model_name,
            normalized=True,
        )

    def embed_query(self, _query):
        return [1.0, 0.0, 0.0, 0.0]

    def health(self):
        return {"status": "r2-test-double"}


def _setup_single_version(session):
    from app.core.schema_init import ensure_default_user

    ensure_default_user(session)
    semester = Semester(
        user_id=C.DEFAULT_USER_ID,
        name="R2 去重学期",
        academic_year="2025-2026",
        term_no=1,
    )
    session.add(semester)
    session.flush()
    course = Course(user_id=C.DEFAULT_USER_ID, semester_id=semester.id, name="R2 去重课程")
    session.add(course)
    session.flush()
    doc = Document(user_id=C.DEFAULT_USER_ID, course_id=course.id, title="R2 去重资料")
    session.add(doc)
    session.flush()
    version = DocumentVersion(
        user_id=C.DEFAULT_USER_ID,
        document_id=doc.id,
        version_no=1,
        file_name="r2-dedup.md",
        file_path="documents/00/r2-dedup.md",
        file_ext="md",
        file_size=10,
        sha256=hashlib.sha256(b"r2-dedup").hexdigest(),
        status=C.DocumentStatus.CHUNKING.value,
        chunk_count=4,
        parent_chunk_count=1,
    )
    session.add(version)
    session.flush()
    doc.current_version_id = version.id
    doc.version_count = 1
    parent_id = make_chunk_id(version.id, 0, "parent")
    parent_content = "R2 去重父块上下文"
    session.add(
        Chunk(
            id=parent_id,
            user_id=C.DEFAULT_USER_ID,
            version_id=version.id,
            parent_id=None,
            chunk_index=0,
            chunk_type="parent",
            content=parent_content,
            char_count=len(parent_content),
            content_hash=hashlib.sha256(parent_content.encode()).hexdigest(),
        )
    )
    texts = [
        "导数" + "A" * 100,
        "导数" + "A" * 96 + "B" * 4,
        "导数" + "A" * 100,
        "导数" + "Z" * 100,
    ]
    for index, text in enumerate(texts, start=1):
        session.add(
            Chunk(
                id=make_chunk_id(version.id, index, "child"),
                user_id=C.DEFAULT_USER_ID,
                version_id=version.id,
                parent_id=parent_id,
                chunk_index=index,
                chunk_type="child",
                content=text,
                char_count=len(text),
                content_hash=hashlib.sha256(text.encode()).hexdigest(),
            )
        )
    session.commit()
    return version, texts


def test_retrieve_refills_top_n_after_near_duplicate_suppression(db_session, tmp_path):
    _version, texts = _setup_single_version(db_session)
    store = ChromaVectorStore(persist_dir=tmp_path / "chroma", collection_name="r2_dedup_pipeline")
    provider = _UniformEmbed()
    index_version(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        version_id=_version.id,
        provider=provider,
        store=store,
    )
    db_session.commit()
    clear_bm25_cache()
    hits, info = retrieve(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        query="导数",
        mode="hybrid",
        top_n=2,
        provider=provider,
        store=store,
    )
    assert len(hits) == 2
    assert info["near_duplicate_suppressed"] >= 2
    assert any(hit.content == texts[3] for hit in hits)
    assert sum(hit.content in {texts[0], texts[1], texts[2]} for hit in hits) == 1
    assert info["near_duplicate_policy"]["stage"] == "post_rrf_before_top_n"
    assert all(
        item["reason"] in {"content_hash", "rapidfuzz_ratio_gt_95"}
        for item in info["duplicate_drops"]
    )


def test_cross_version_identical_text_keeps_current_only_in_retrieval(db_session, tmp_path):
    first_version, texts = _setup_single_version(db_session)
    from app.models import Document

    first_doc = db_session.get(Document, first_version.document_id)
    assert first_doc is not None
    # A second version of the same document becomes current. R7 D-03/B keeps
    # ordinary retrieval current-only, while an explicit multi-version history
    # request must preserve exact/near evidence from each requested version.
    version2 = DocumentVersion(
        user_id=C.DEFAULT_USER_ID,
        document_id=first_doc.id,
        version_no=2,
        file_name="r2-dedup-v2.md",
        file_path="documents/00/r2-dedup-v2.md",
        file_ext="md",
        file_size=10,
        sha256=hashlib.sha256(b"r2-dedup-v2").hexdigest(),
        status=C.DocumentStatus.CHUNKING.value,
        chunk_count=1,
        parent_chunk_count=1,
    )
    db_session.add(version2)
    db_session.flush()
    parent_id = make_chunk_id(version2.id, 0, "parent")
    db_session.add(
        Chunk(
            id=parent_id,
            user_id=C.DEFAULT_USER_ID,
            version_id=version2.id,
            parent_id=None,
            chunk_index=0,
            chunk_type="parent",
            content="R2 v2 parent",
            char_count=12,
            content_hash=hashlib.sha256(b"R2 v2 parent").hexdigest(),
        )
    )
    db_session.add(
        Chunk(
            id=make_chunk_id(version2.id, 1, "child"),
            user_id=C.DEFAULT_USER_ID,
            version_id=version2.id,
            parent_id=parent_id,
            chunk_index=1,
            chunk_type="child",
            content=texts[0],
            char_count=len(texts[0]),
            content_hash=hashlib.sha256(texts[0].encode()).hexdigest(),
        )
    )
    first_doc.current_version_id = version2.id
    db_session.commit()
    # Function-scoped DB: index both ready versions explicitly.
    store = ChromaVectorStore(persist_dir=tmp_path / "chroma2", collection_name="r2_dedup_versions")
    provider = _UniformEmbed()
    for version_id in (first_version.id, version2.id):
        index_version(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            version_id=version_id,
            provider=provider,
            store=store,
        )
    db_session.commit()
    clear_bm25_cache()
    hits, info = retrieve(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        query="导数",
        mode="bm25",
        top_n=10,
        include_history=True,
        version_ids=[first_version.id, version2.id],
        provider=provider,
        store=store,
    )
    assert version2.id in {hit.version_id for hit in hits}
    assert first_version.id in {hit.version_id for hit in hits}
    # Explicit [v1, v2] history: the exact text survives in each version (one
    # version-internal representative each); no cross-version drop is applied.
    assert texts[0] in {hit.content for hit in hits if hit.version_id == first_version.id}
    assert texts[0] in {hit.content for hit in hits if hit.version_id == version2.id}
    assert sum(hit.content == texts[0] for hit in hits) == 2
    assert not any(drop["scope"] == "cross_version" for drop in info["duplicate_drops"])
    assert any(hit.version_id == first_version.id and hit.content == texts[3] for hit in hits)
    assert info["near_duplicate_policy"]["explicit_multi_version_history"] is True
    assert (
        info["near_duplicate_policy"]["cross_version_exact"]
        == "preserved_in_explicit_history_multi_version"
    )
    assert info["near_duplicate_policy"]["scope"] == "same_document_with_current_authority"

    # The ordinary query (include_history=false) still returns current v2 only.
    normal_hits, normal_info = retrieve(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        query="导数",
        mode="bm25",
        top_n=10,
        include_history=False,
        provider=provider,
        store=store,
    )
    assert normal_hits
    assert {hit.version_id for hit in normal_hits} == {version2.id}
    assert texts[0] in {hit.content for hit in normal_hits}
    assert normal_info["near_duplicate_policy"]["explicit_multi_version_history"] is False
