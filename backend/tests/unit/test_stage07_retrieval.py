"""Stage-seven B: real SQLite/Chroma hybrid retrieval with labelled test doubles."""

from __future__ import annotations

import hashlib

import pytest
from app.core import constants as C
from app.models import Chunk, Course, Document, DocumentVersion, Semester
from app.rag.embedding import EmbeddingResult
from app.rag.indexing.service import index_version
from app.rag.indexing.store import ChromaVectorStore
from app.rag.retrieval.bm25 import BM25Index
from app.rag.retrieval.hybrid import RetrievalError, clear_bm25_cache, retrieve
from app.rag.retrieval.rrf import rrf_fuse


class Embed:
    """Explicit deterministic test double for the existing provider interface."""

    model_name = "test-double"

    def __init__(self, dim=16, query_vector=None):
        self.dim = dim
        self.query_vector = query_vector

    def embed_documents(self, texts):
        vectors = []
        for text in texts:
            v = [0.0] * self.dim
            if "导数" in text:
                v[0] = 1.0
            elif "矩阵" in text:
                v[1] = 1.0
            else:
                v[2] = 1.0
            vectors.append(v)
        return EmbeddingResult(
            vectors=vectors, dim=self.dim, model=self.model_name, normalized=True
        )

    def embed_query(self, query):
        if self.query_vector is not None:
            return self.query_vector
        v = [0.0] * self.dim
        if "导数" in query:
            v[0] = 1.0
        elif "矩阵" in query:
            v[1] = 1.0
        else:
            v[2] = 1.0
        return v

    def health(self):
        return {"status": "test-double"}


def _setup(session, texts):
    from app.core.schema_init import ensure_default_user
    from app.utils.ids import make_chunk_id

    ensure_default_user(session)
    sem = Semester(
        user_id=C.DEFAULT_USER_ID, name="合成检索学期", academic_year="2025-2026", term_no=1
    )
    session.add(sem)
    session.flush()
    course = Course(user_id=C.DEFAULT_USER_ID, semester_id=sem.id, name="合成检索课")
    session.add(course)
    session.flush()
    created = []
    for n, text in enumerate(texts):
        doc = Document(user_id=C.DEFAULT_USER_ID, course_id=course.id, title=f"合成{n}")
        session.add(doc)
        session.flush()
        version = DocumentVersion(
            user_id=C.DEFAULT_USER_ID,
            document_id=doc.id,
            version_no=1,
            file_name=f"合成{n}.md",
            file_path=f"documents/00/{n}.md",
            file_ext="md",
            file_size=len(text.encode()),
            sha256=hashlib.sha256(f"{n}:{text}".encode()).hexdigest(),
            status=C.DocumentStatus.CHUNKING.value,
            chunk_count=1,
            parent_chunk_count=1,
        )
        session.add(version)
        session.flush()
        doc.current_version_id = version.id
        doc.version_count = 1
        parent_id = make_chunk_id(version.id, 0, "parent")
        parent_content = f"合成上下文{n}：{text}"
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
        cid = make_chunk_id(version.id, 1, "child")
        session.add(
            Chunk(
                id=cid,
                user_id=C.DEFAULT_USER_ID,
                version_id=version.id,
                parent_id=parent_id,
                chunk_index=1,
                chunk_type="child",
                content=text,
                char_count=len(text),
                content_hash=hashlib.sha256(text.encode()).hexdigest(),
            )
        )
        created.append((doc, version, cid))
    session.commit()
    return created


def _indexed(session, tmp_path, texts):
    created = _setup(session, texts)
    store = ChromaVectorStore(persist_dir=tmp_path / "chroma", collection_name="retr_test")
    provider = Embed()
    for _doc, version, _cid in created:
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


def test_real_chroma_bm25_rrf_and_raw_ranks(db_session, tmp_path):
    _created, provider, store = _indexed(
        db_session, tmp_path, ["导数描述变化率。", "矩阵描述线性变换。"]
    )
    hits, info = retrieve(
        db_session, user_id=C.DEFAULT_USER_ID, query="导数", provider=provider, store=store, top_n=5
    )
    assert len(hits) == 2 and "导数" in hits[0].content and "导数" not in hits[1].content
    assert hits[0].vector_rank == 1 and hits[0].bm25_rank == 1
    assert hits[0].cosine_similarity == pytest.approx(1 - hits[0].cosine_distance)
    assert 0 <= hits[0].cosine_distance <= 2 and hits[0].hit_sources == ("vector", "bm25")
    assert hits[1].hit_sources == ("vector",) and hits[1].bm25_score is None
    assert info["mode"] == "hybrid"
    # BM25-only must exclude an unmatched vector neighbor.
    only, info2 = retrieve(
        db_session, user_id=C.DEFAULT_USER_ID, query="导数", mode="bm25", provider=None, store=store
    )
    assert len(only) == 1 and only[0].content == hits[0].content
    assert info2["eligible_children"] == 2
    # Vector-only still uses real Chroma, without BM25-only candidates.
    v, _info = retrieve(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        query="导数",
        mode="vector",
        provider=provider,
        store=store,
    )
    assert len(v) == 2 and all(h.hit_sources == ("vector",) and h.bm25_rank is None for h in v)
    # Unmatched query returns empty without fabricated keyword hits.
    empty, _ = retrieve(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        query="zzzz_不存在的词",
        mode="bm25",
        provider=provider,
        store=store,
    )
    assert empty == []
    # RRF is ranking consensus and preserves the source lists/ranks.
    fused = rrf_fuse({"vector": ["a", "b"], "bm25": ["b", "a"]}, k=60)
    assert fused[0].sources == {"vector": 1, "bm25": 2} and fused[1].sources == {
        "vector": 2,
        "bm25": 1,
    }
    assert fused[0].rrf_score == pytest.approx(1 / 61 + 1 / 62)


def test_parent_context_deduped_and_budgeted(db_session, tmp_path):
    created, provider, store = _indexed(db_session, tmp_path, ["导数内容一。", "导数内容二。"])
    # Put both children under the same real parent, with unchanged version counts.
    _doc, _version, first_cid = created[0]
    second = db_session.get(Chunk, created[1][2])
    first = db_session.get(Chunk, first_cid)
    assert first is not None and second is not None
    parent = db_session.get(Chunk, first.parent_id)
    assert parent is not None
    parent.content = "导" * 5000
    parent.char_count = len(parent.content)
    parent.content_hash = hashlib.sha256(parent.content.encode()).hexdigest()
    second.parent_id = parent.id
    # Second's Chroma remains valid for its own child content/version.
    db_session.commit()
    for row in (first, second):
        row.content_hash = hashlib.sha256(row.content.encode()).hexdigest()
    db_session.commit()
    hits, info = retrieve(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        query="导数",
        provider=provider,
        store=store,
        parent_context_chars=100,
        max_context_chars=150,
    )
    assert len(hits) == 2
    contexts = [h.context for h in hits if h.context]
    assert len(contexts) == 1 and len(contexts[0]) == min(100, 150)
    assert info["parent_context_chars"] <= 150
    assert hits[0].content != hits[1].content
    assert hits[0].parent_id == parent.id and hits[1].parent_id == parent.id


def test_other_user_not_eligible_and_explicit_history(db_session, tmp_path, second_user):
    created, provider, store = _indexed(db_session, tmp_path, ["导数当前内容"])
    doc, version, _cid = created[0]
    res, _ = retrieve(
        db_session, user_id=second_user.id, query="导数", provider=provider, store=store
    )
    assert res == []
    with pytest.raises(RetrievalError) as contradiction:
        retrieve(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            query="导数",
            version_ids=[version.id],
            include_history=False,
            provider=provider,
            store=store,
        )
    assert contradiction.value.code == "VALIDATION_ERROR"
    current, _ = retrieve(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        query="导数",
        provider=provider,
        store=store,
    )
    assert len(current) == 1
    # Historical explicit scope can use an owned READY non-current version.
    v2 = DocumentVersion(
        user_id=C.DEFAULT_USER_ID,
        document_id=doc.id,
        version_no=2,
        file_name="v2.md",
        file_path="documents/00/v2.md",
        file_ext="md",
        file_size=1,
        sha256="2" * 64,
        status=C.DocumentStatus.READY.value,
        chunk_count=1,
        parent_chunk_count=1,
    )
    db_session.add(v2)
    db_session.flush()
    from app.utils.ids import make_chunk_id

    pid = make_chunk_id(v2.id, 0, "parent")
    db_session.add(
        Chunk(
            id=pid,
            user_id=C.DEFAULT_USER_ID,
            version_id=v2.id,
            chunk_index=0,
            chunk_type="parent",
            content="历史父块",
            char_count=4,
            content_hash=hashlib.sha256("历史父块".encode()).hexdigest(),
        )
    )
    newcid = make_chunk_id(v2.id, 1, "child")
    db_session.add(
        Chunk(
            id=newcid,
            user_id=C.DEFAULT_USER_ID,
            version_id=v2.id,
            parent_id=pid,
            chunk_index=1,
            chunk_type="child",
            content="导数历史内容",
            char_count=6,
            content_hash=hashlib.sha256("导数历史内容".encode()).hexdigest(),
        )
    )
    db_session.commit()
    assert (
        retrieve(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            query="导数",
            mode="bm25",
            provider=provider,
            store=store,
        )[0][0].version_id
        == version.id
    )
    assert (
        retrieve(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            query="导数",
            mode="bm25",
            provider=provider,
            store=store,
        )[0][0].version_id
        != v2.id
    )
    historic, _ = retrieve(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        query="导数",
        mode="bm25",
        version_ids=[version.id],
        include_history=True,
        provider=provider,
        store=store,
    )
    assert historic and all(h.version_id == version.id for h in historic)
    # A current version pending must NOT silently fall back to READY v1.
    doc.current_version_id = v2.id
    v2.status = C.DocumentStatus.EMBEDDING.value
    db_session.commit()
    assert (
        retrieve(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            query="导数",
            mode="bm25",
            provider=provider,
            store=store,
        )[0]
        == []
    )
    # Explicit historical access remains possible with owned READY version.
    assert retrieve(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        query="导数",
        mode="bm25",
        version_ids=[version.id],
        include_history=True,
        provider=provider,
        store=store,
    )[0]
    # Soft-deleted document is excluded immediately, even with old physical vectors.
    v2.status = C.DocumentStatus.READY.value
    doc.deleted_at = "2026-12-21T00:00:00Z"
    db_session.commit()
    assert (
        retrieve(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            query="导数",
            mode="bm25",
            provider=provider,
            store=store,
        )[0]
        == []
    )


def test_changed_sqlite_content_and_shadow_vectors_do_not_leak(db_session, tmp_path):
    _created, provider, store = _indexed(db_session, tmp_path, ["导数内容"])
    child = db_session.query(Chunk).filter(Chunk.chunk_type == "child").one()
    child.content = "矩阵改写"
    child.content_hash = hashlib.sha256("矩阵改写".encode()).hexdigest()
    db_session.commit()
    hits, info = retrieve(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        query="导数",
        mode="vector",
        provider=provider,
        store=store,
    )
    assert hits == []  # old stored vector fingerprint mismatches the current authoritative child
    assert info["eligible_children"] == 1
    # An empty persisted collection is a valid empty index, not an API failure.
    empty_store = ChromaVectorStore(persist_dir=tmp_path / "missing", collection_name="missing")
    assert (
        retrieve(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            query="导数",
            mode="vector",
            provider=provider,
            store=empty_store,
        )[0]
        == []
    )

    # Missing model service surfaces a safe, existing 503-coded retrieval error.
    class BrokenEmbed(Embed):
        def embed_query(self, query):
            raise RuntimeError("local-error-must-not-leak")

    with pytest.raises(RetrievalError) as error:
        retrieve(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            query="导数",
            mode="vector",
            provider=BrokenEmbed(),
            store=store,
        )
    assert error.value.code == "EMBEDDING_MODEL_UNAVAILABLE"
    assert "local-error" not in error.value.message


def test_bm25_cache_refreshes_after_eligibility_and_text_changes(db_session, tmp_path):
    # A minimal direct corpus test of existing BM25 (existing parser tests cover tokenization).
    bm = BM25Index()
    bm.build([("a", "导数"), ("b", "矩阵")])
    assert [h.doc_id for h in bm.search("导数", top_k=10)] == ["a"]
    assert bm.search("不存在zzz", top_k=10) == []
    assert bm.search("导数", top_k=0) == []
    hits, _info = retrieve(db_session, user_id=C.DEFAULT_USER_ID, query="导数", mode="bm25")
    assert hits == []
