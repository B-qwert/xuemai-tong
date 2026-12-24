"""Opt-in real embedding + temporary real SQLite/Chroma verification."""

from __future__ import annotations

import math
import os

import pytest
from app.core import constants as C
from app.rag.embedding import get_embedding_provider
from app.rag.indexing.service import index_version, verify_version
from app.rag.indexing.store import ChromaVectorStore, vector_count

pytestmark = pytest.mark.skipif(
    os.getenv("XUEMAI_TEST_OLLAMA") != "1",
    reason="真实本地 Ollama 集成测试需显式设置 XUEMAI_TEST_OLLAMA=1（不下载模型）",
)


def test_real_ollama_index_persists_and_reopens(db_session, tmp_path):
    """Only synthetic text, real provider + temp stores (no DeepSeek)."""
    import hashlib

    from app.core.schema_init import ensure_default_user
    from app.models import Chunk, Course, Document, DocumentVersion, Semester
    from app.utils.ids import make_chunk_id

    ensure_default_user(db_session)
    sem = Semester(
        user_id=C.DEFAULT_USER_ID,
        name="真实向量验证合成学期",
        academic_year="2025-2026",
        term_no=1,
    )
    db_session.add(sem)
    db_session.flush()
    course = Course(user_id=C.DEFAULT_USER_ID, semester_id=sem.id, name="真实向量验证合成课程")
    db_session.add(course)
    db_session.flush()
    doc = Document(user_id=C.DEFAULT_USER_ID, course_id=course.id, title="合成验证笔记")
    db_session.add(doc)
    db_session.flush()
    version = DocumentVersion(
        user_id=C.DEFAULT_USER_ID,
        document_id=doc.id,
        version_no=1,
        file_name="real-vector-synthetic.md",
        file_path="documents/00/synthetic.md",
        file_ext="md",
        file_size=100,
        sha256="1" * 64,
        status=C.DocumentStatus.CHUNKING.value,
        chunk_count=2,
        parent_chunk_count=1,
    )
    db_session.add(version)
    db_session.flush()
    doc.current_version_id = version.id
    doc.version_count = 1
    parent = make_chunk_id(version.id, 0, "parent")
    texts = ["合成例题：导数是函数变化率。", "合成例题：矩阵乘法与向量线性变换。"]
    for index, (kind, content, parent_id) in enumerate(
        [
            ("parent", "合成验证资料。", None),
            ("child", texts[0], parent),
            ("child", texts[1], parent),
        ]
    ):
        db_session.add(
            Chunk(
                id=make_chunk_id(version.id, index, kind),
                user_id=C.DEFAULT_USER_ID,
                version_id=version.id,
                parent_id=parent_id,
                chunk_index=index,
                chunk_type=kind,
                content=content,
                char_count=len(content),
                content_hash=hashlib.sha256(content.encode()).hexdigest(),
            )
        )
    db_session.commit()
    store = ChromaVectorStore(persist_dir=tmp_path / "chroma_real", collection_name="real_stage07")
    provider = get_embedding_provider()
    result = index_version(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        version_id=version.id,
        provider=provider,
        store=store,
        batch_size=1,
    )
    db_session.commit()
    assert result is not None and result.vector_count == 2
    assert result.dim == 1024
    stored = store.get(result.child_ids, include_embeddings=True)
    assert all(len(v) == result.dim for v in stored["embeddings"])
    assert all(math.isfinite(x) for v in stored["embeddings"] for x in v)
    q = provider.embed_query("导数的定义")
    assert len(q) == result.dim
    hits = store.query(embedding=q, n_results=2, where={"user_id": C.DEFAULT_USER_ID})
    assert len(hits["ids"]) == 2 and hits["ids"][0] == result.child_ids[0]
    assert all(0.0 <= d <= 2.0 for d in hits["distances"])
    store.close()
    reopened = ChromaVectorStore(
        persist_dir=tmp_path / "chroma_real", collection_name="real_stage07"
    )
    assert (
        verify_version(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id, store=reopened
        ).dim
        == result.dim
    )
    assert vector_count(reopened) == 2
    # Cross-user visibility is denied at the Chroma filter boundary as well.
    other = reopened.query(embedding=q, n_results=2, where={"user_id": "other-user"})
    assert other["ids"] == []
    db_session.commit()
