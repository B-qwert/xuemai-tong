"""Stage-seven A: real-shape SQLite + temporary persistent Chroma indexing tests.

The deterministic fake provider is labelled as a test double and is only used
to exercise finite vectors, dimensions, failure and retries without real Ollama.
Real-provider tests remain separately opt-in (XUEMAI_TEST_OLLAMA).
"""

from __future__ import annotations

import math

import pytest
from app.core import constants as C
from app.models import Chunk, Document, DocumentVersion, ProcessingTask
from app.rag.embedding import EmbeddingResult
from app.rag.indexing.service import (
    VectorIndexError,
    index_version,
    pending_version_ids,
    verify_version,
)
from app.rag.indexing.store import ChromaVectorStore, vector_count
from app.services import task_service, task_worker
from app.services.ingest_service import PipelineResult
from sqlalchemy.orm import sessionmaker


class DeterministicEmbedding:
    """Clearly a test double; not an Ollama replacement and not random vectors."""

    model_name = "test-double-embedding"

    def __init__(self, *, dim: int = 1024, outputs: int | None = None, bad: str = "") -> None:
        self.dim = dim
        self.outputs = outputs
        self.bad = bad
        self.calls: list[list[str]] = []

    def embed_documents(self, texts: list[str]) -> EmbeddingResult:
        self.calls.append(list(texts))
        vectors: list[list[float]] = []
        for text in texts[: self.outputs]:
            value = 1.0 / math.sqrt(self.dim)
            vec = [value] * self.dim
            if "导数" in text:
                vec[0] = 0.8
                vec[1] = 0.6
            if self.bad == "nan":
                vec[0] = float("nan")
            vector_dim = self.dim - 1 if self.bad == "dim" else self.dim
            vectors.append(vec[:vector_dim])
        return EmbeddingResult(
            vectors=vectors, dim=self.dim, model=self.model_name, normalized=True
        )

    def embed_query(self, query: str) -> list[float]:
        return self.embed_documents([query]).vectors[0]

    def health(self) -> dict[str, object]:
        return {"status": "test-double", "model": self.model_name}


def _seed(session):
    import hashlib

    from app.core.schema_init import ensure_default_user
    from app.models import Course, Semester
    from app.utils.ids import make_chunk_id

    ensure_default_user(session)
    sem = Semester(
        user_id=C.DEFAULT_USER_ID, name="合成测试学期", academic_year="2024-2025", term_no=1
    )
    session.add(sem)
    session.flush()
    course = Course(user_id=C.DEFAULT_USER_ID, semester_id=sem.id, name="合成课")
    session.add(course)
    session.flush()
    doc = Document(user_id=C.DEFAULT_USER_ID, course_id=course.id, title="合成资料")
    session.add(doc)
    session.flush()
    version = DocumentVersion(
        user_id=C.DEFAULT_USER_ID,
        document_id=doc.id,
        version_no=1,
        file_name="synthetic.pdf",
        file_path="documents/00/synthetic.pdf",
        file_ext="pdf",
        file_size=123,
        sha256="0" * 64,
        status=C.DocumentStatus.CHUNKING.value,
        chunk_count=2,
        parent_chunk_count=1,
    )
    session.add(version)
    session.flush()
    doc.current_version_id = version.id
    doc.version_count = 1
    for index, kind, content, parent in [
        (0, "parent", "父块：合成资料。", None),
        (1, "child", "合成资料第一节：导数的定义。", make_chunk_id(version.id, 0, "parent")),
        (2, "child", "合成资料第二节：向量和矩阵。", make_chunk_id(version.id, 0, "parent")),
    ]:
        session.add(
            Chunk(
                id=make_chunk_id(version.id, index, kind),
                user_id=C.DEFAULT_USER_ID,
                version_id=version.id,
                parent_id=parent,
                chunk_index=index,
                chunk_type=kind,
                content=content,
                char_count=len(content),
                content_hash=hashlib.sha256(content.encode()).hexdigest(),
            )
        )
    session.commit()
    return doc, version


def test_index_real_shape_chroma_dimension_count_and_idempotence(db_session, tmp_path):
    _doc, version = _seed(db_session)
    store = ChromaVectorStore(persist_dir=tmp_path / "chroma", collection_name="index_test")
    provider = DeterministicEmbedding()
    result = index_version(
        db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id, provider=provider, store=store
    )
    db_session.commit()
    assert result is not None and result.vector_count == 2 and result.dim == 1024
    assert len(provider.calls) == 1 and len(provider.calls[0]) == 2  # children only, not the parent
    stored = store.get(result.child_ids, include_embeddings=True)
    assert len(stored["ids"]) == 2 and all(len(v) == 1024 for v in stored["embeddings"])
    assert all(math.isfinite(v) for vector in stored["embeddings"] for v in vector)
    assert (
        verify_version(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id, store=store
        ).dim
        == 1024
    )
    before = vector_count(store)
    # No duplicate vectors after rebuilding from unchanged persisted child rows.
    result2 = index_version(
        db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id, provider=provider, store=store
    )
    db_session.commit()
    assert before == vector_count(store) == 2
    assert result2.child_ids == result.child_ids
    # Chroma reopened against the same temporary persistence directory.
    store.close()
    reopened = ChromaVectorStore(persist_dir=tmp_path / "chroma", collection_name="index_test")
    assert (
        verify_version(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id, store=reopened
        ).vector_count
        == 2
    )
    assert len(stored["metadatas"]) == 2


@pytest.mark.parametrize("bad", ["nan", "dim"])
def test_invalid_vectors_never_publish_ready(db_session, tmp_path, bad):
    _doc, version = _seed(db_session)
    store = ChromaVectorStore(persist_dir=tmp_path / "chroma", collection_name="bad")
    provider = DeterministicEmbedding(bad=bad)
    with pytest.raises(VectorIndexError):
        index_version(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            version_id=version.id,
            provider=provider,
            store=store,
        )
    db_session.rollback()
    db_session.refresh(version)
    assert version.status != C.DocumentStatus.READY.value
    assert vector_count(store) == 0


def test_worker_ready_is_committed_with_success_only_after_real_index(
    db_session, tmp_path, monkeypatch
):
    """Real worker + SQLite + Chroma; only provider and parser are test doubles."""
    _doc, version = _seed(db_session)
    version.status = C.DocumentStatus.PENDING.value
    db_session.commit()
    task = task_service.enqueue_ingest_task(
        db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
    )
    db_session.commit()
    factory = sessionmaker(bind=db_session.bind)
    monkeypatch.setattr(task_worker, "get_session_factory", lambda: factory)
    store = ChromaVectorStore(persist_dir=tmp_path / "chroma", collection_name="worker_test")
    provider = DeterministicEmbedding()
    monkeypatch.setattr("app.rag.indexing.service.get_vector_store", lambda: store)
    monkeypatch.setattr("app.rag.indexing.service.get_embedding_provider", lambda: provider)

    def synthetic_pipeline(session, *, user_id, version_id):
        v = session.get(DocumentVersion, version_id)
        assert v is not None
        v.status = C.DocumentStatus.CHUNKING.value
        session.flush()
        return PipelineResult(parent_count=1, child_count=2, char_count=10)

    monkeypatch.setattr(task_worker, "run_pipeline", synthetic_pipeline)
    worker = task_worker.TaskWorker(enabled=False)
    claimed = worker._claim_one()
    assert claimed is not None
    worker._execute(claimed)
    db_session.expire_all()
    task_row = db_session.get(ProcessingTask, task.id)
    version_row = db_session.get(DocumentVersion, version.id)
    assert task_row is not None and task_row.status == C.TaskStatus.SUCCEEDED.value
    assert version_row is not None and version_row.status == C.DocumentStatus.READY.value
    assert version_row.ready_at is not None
    assert vector_count(store) == 2
    assert '"embedding_done": true' in (task_row.meta_json or "")
    # The knowledge-graph contract says ingestion READY triggers the derived
    # concept index. The worker must actually populate it, not just READY.
    from app.models import ConceptOccurrence

    assert db_session.query(ConceptOccurrence).count() > 0


def test_worker_embedding_failure_failed_and_not_ready(db_session, tmp_path, monkeypatch):
    _doc, version = _seed(db_session)
    version.status = C.DocumentStatus.PENDING.value
    db_session.commit()
    task = task_service.enqueue_ingest_task(
        db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
    )
    db_session.commit()
    factory = sessionmaker(bind=db_session.bind)
    monkeypatch.setattr(task_worker, "get_session_factory", lambda: factory)
    store = ChromaVectorStore(persist_dir=tmp_path / "chroma", collection_name="worker_fail_test")
    provider = DeterministicEmbedding()
    provider.embed_documents = lambda texts: (_ for _ in ()).throw(RuntimeError("offline"))  # type: ignore[method-assign]
    monkeypatch.setattr("app.rag.indexing.service.get_vector_store", lambda: store)
    monkeypatch.setattr("app.rag.indexing.service.get_embedding_provider", lambda: provider)
    monkeypatch.setattr(
        task_worker,
        "run_pipeline",
        lambda session, *, user_id, version_id: (
            setattr(session.get(DocumentVersion, version_id), "status", "chunking"),
            session.flush(),
            PipelineResult(parent_count=1, child_count=2, char_count=10),
        )[-1],
    )
    worker = task_worker.TaskWorker(enabled=False)
    claimed = worker._claim_one()
    assert claimed is not None
    worker._execute(claimed)
    db_session.expire_all()
    task_row = db_session.get(ProcessingTask, task.id)
    version_row = db_session.get(DocumentVersion, version.id)
    assert task_row is not None and task_row.status == C.TaskStatus.FAILED.value
    assert task_row.error_code == C.ERR_EMBEDDING_UNAVAILABLE
    assert version_row is not None and version_row.status == C.DocumentStatus.FAILED.value
    assert vector_count(store) == 0


def test_provider_failure_and_partial_write_then_clean_retry(db_session, tmp_path):
    _doc, version = _seed(db_session)
    store = ChromaVectorStore(persist_dir=tmp_path / "chroma", collection_name="attempt")

    def fail(texts):
        raise RuntimeError("ollama unavailable")

    failed = DeterministicEmbedding()
    failed.embed_documents = fail  # type: ignore[method-assign]
    with pytest.raises(VectorIndexError, match="向量模型"):
        index_version(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            version_id=version.id,
            provider=failed,
            store=store,
        )
    db_session.rollback()
    db_session.refresh(version)
    assert version.status != C.DocumentStatus.READY.value and vector_count(store) == 0
    # Real persistent adapter succeeds on retry instead of caching a failed index.
    result = index_version(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        version_id=version.id,
        provider=DeterministicEmbedding(),
        store=store,
        batch_size=1,
    )
    db_session.commit()
    assert result and result.vector_count == 2 and vector_count(store) == 2
    assert version.status == C.DocumentStatus.READY.value
    assert version.id not in pending_version_ids(db_session, user_id=C.DEFAULT_USER_ID)


def test_version_chunks_removed_means_no_index(db_session, tmp_path):
    _doc, version = _seed(db_session)
    db_session.query(Chunk).filter(Chunk.chunk_type == "child").delete(synchronize_session=False)
    db_session.commit()
    store = ChromaVectorStore(persist_dir=tmp_path / "chroma", collection_name="nochildren")
    with pytest.raises(VectorIndexError):
        index_version(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            version_id=version.id,
            provider=DeterministicEmbedding(),
            store=store,
        )
    assert vector_count(store) == 0
