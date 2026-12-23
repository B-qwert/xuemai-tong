"""Round-2 targeted index consistency tests using temporary real Chroma/SQLite."""

from __future__ import annotations

import hashlib

import pytest
from app.core import constants as C
from app.models import Chunk, DocumentVersion, ProcessingTask
from app.rag.indexing.service import VectorIndexError, index_version, verify_version
from app.rag.indexing.store import ChromaVectorStore, vector_count
from app.services import task_service, task_worker
from app.services.ingest_service import PipelineResult
from sqlalchemy.orm import sessionmaker

from tests.unit.test_stage07_indexing import DeterministicEmbedding, _seed


class FlakyStore:
    """First failure after real partial write(s); otherwise delegates to real store."""

    def __init__(self, inner: ChromaVectorStore, *, fail_on: int = 2) -> None:
        self.inner = inner
        self.fail_on = fail_on
        self.upsert_calls = 0

    def upsert(self, **kwargs):
        self.upsert_calls += 1
        if self.upsert_calls == self.fail_on:
            raise RuntimeError("synthetic partial vector write failure")
        return self.inner.upsert(**kwargs)

    def delete(self, **kwargs):
        return self.inner.delete(**kwargs)

    def get(self, *args, **kwargs):
        return self.inner.get(*args, **kwargs)


def test_count_records_reopens_persisted_collection_without_chroma_060_name_error(tmp_path):
    """Real Chroma 0.6 list_collections returns names, not Collection objects."""
    store = ChromaVectorStore(persist_dir=tmp_path / "chroma", collection_name="persisted_count")
    store.upsert(
        ids=["chunk-a", "chunk-b"],
        embeddings=[[0.1, 0.2], [0.3, 0.4]],
        metadatas=[{"user_id": "u1"}, {"user_id": "u1"}],
    )
    store.close()
    reopened = ChromaVectorStore(persist_dir=tmp_path / "chroma", collection_name="persisted_count")
    assert reopened.count_records() == 2
    assert reopened.count_records(where={"user_id": "u1"}) == 2
    assert reopened.count_records(where={"user_id": "u2"}) == 0
    reopened.close()


def test_partial_staged_write_failure_cleans_written_vectors_and_retry_succeeds(
    db_session, tmp_path
):
    _doc, version = _seed(db_session)
    inner = ChromaVectorStore(persist_dir=tmp_path / "chroma", collection_name="partial_fail")
    store = FlakyStore(inner, fail_on=2)
    with pytest.raises(VectorIndexError) as error:
        index_version(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            version_id=version.id,
            provider=DeterministicEmbedding(),
            store=store,
            batch_size=1,
        )
    assert error.value.code == "INDEX_VECTOR_WRITE_FAILED"
    assert store.upsert_calls == 2 and vector_count(inner) == 0
    db_session.rollback()
    db_session.refresh(version)
    assert version.status != C.DocumentStatus.READY.value
    retried = index_version(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        version_id=version.id,
        provider=DeterministicEmbedding(),
        store=inner,
    )
    db_session.commit()
    assert retried is not None and retried.vector_count == 2
    assert vector_count(inner) == 2 and version.status == C.DocumentStatus.READY.value


def test_guard_cancel_after_first_staged_batch_cleans_partial_vectors(db_session, tmp_path):
    _doc, version = _seed(db_session)
    store = ChromaVectorStore(persist_dir=tmp_path / "chroma", collection_name="guard_cancel")

    class CancelAfterFirstBatch:
        def __init__(self) -> None:
            self.calls = 0

        def __call__(self) -> None:
            self.calls += 1
            if self.calls >= 5:
                raise VectorIndexError("TASK_CANCELED", "任务已取消，索引终止")

    guard = CancelAfterFirstBatch()
    with pytest.raises(VectorIndexError) as error:
        index_version(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            version_id=version.id,
            provider=DeterministicEmbedding(),
            store=store,
            guard=guard,
            batch_size=1,
        )
    assert error.value.code == "TASK_CANCELED" and guard.calls == 5
    # First staged batch was really written before the guard fired, then removed;
    # the version cannot be READY/searchable after the cancelled operation.
    assert vector_count(store) == 0
    db_session.rollback()
    db_session.refresh(version)
    assert version.status != C.DocumentStatus.READY.value


def test_rebuild_removes_stale_old_records_and_rewrites_content_hash(db_session, tmp_path):
    _doc, version = _seed(db_session)
    store = ChromaVectorStore(persist_dir=tmp_path / "chroma", collection_name="rebuild")
    provider = DeterministicEmbedding()
    first = index_version(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        version_id=version.id,
        provider=provider,
        store=store,
    )
    db_session.commit()
    assert first is not None and vector_count(store) == 2
    # Simulate an older orphan/stale physical vector belonging to the same version.
    stale_id = first.child_ids[0] + "_stale"
    dim = 1024
    stale_vec = [1.0 / (dim**0.5)] * dim
    store.upsert(
        ids=[stale_id],
        embeddings=[stale_vec],
        metadatas=[
            {
                "user_id": C.DEFAULT_USER_ID,
                "version_id": version.id,
                "chunk_id": stale_id,
                "indexing_status": "published",
                "vector_dim": dim,
            }
        ],
    )
    assert vector_count(store) == 3
    child = (
        db_session.query(Chunk)
        .filter(Chunk.version_id == version.id, Chunk.chunk_type == "child")
        .order_by(Chunk.chunk_index.asc())
        .first()
    )
    assert child is not None
    child.content = "重写后的导数定义：变化率与瞬时变化。"
    child.char_count = len(child.content)
    child.content_hash = hashlib.sha256(child.content.encode()).hexdigest()
    db_session.commit()
    rebuilt = index_version(
        db_session,
        user_id=C.DEFAULT_USER_ID,
        version_id=version.id,
        provider=provider,
        store=store,
    )
    db_session.commit()
    assert rebuilt is not None and rebuilt.vector_count == 2 and vector_count(store) == 2
    assert store.get([stale_id], include_embeddings=False)["ids"] == []
    verify_version(db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id, store=store)
    current = db_session.query(Chunk).filter(Chunk.id == child.id).one()
    stored = store.get([child.id], include_embeddings=False)
    assert stored["metadatas"][0]["content_hash"] == current.content_hash


def test_worker_real_cancel_during_vector_write_persists_canceled_and_cleans(
    db_session, tmp_path, monkeypatch
):
    _doc, version = _seed(db_session)
    version.status = C.DocumentStatus.PENDING.value
    db_session.commit()
    task = task_service.enqueue_ingest_task(
        db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
    )
    db_session.commit()
    factory = sessionmaker(bind=db_session.bind)
    monkeypatch.setattr(task_worker, "get_session_factory", lambda: factory)
    store = ChromaVectorStore(persist_dir=tmp_path / "chroma", collection_name="worker_cancel")

    class CancelInsideFirstWrite:
        def __init__(self, inner: ChromaVectorStore) -> None:
            self.inner = inner

        def upsert(self, **kwargs):
            result = self.inner.upsert(**kwargs)
            with factory() as other:
                row = other.get(ProcessingTask, task.id)
                assert row is not None
                row.status = C.TaskStatus.CANCELED.value
                other.commit()
            return result

        def delete(self, **kwargs):
            return self.inner.delete(**kwargs)

        def get(self, *args, **kwargs):
            return self.inner.get(*args, **kwargs)

    wrapped = CancelInsideFirstWrite(store)
    monkeypatch.setattr("app.rag.indexing.service.get_vector_store", lambda: wrapped)
    monkeypatch.setattr(
        "app.rag.indexing.service.get_embedding_provider", lambda: DeterministicEmbedding()
    )

    def synthetic_pipeline(session, *, user_id, version_id):
        current = session.get(DocumentVersion, version_id)
        assert current is not None
        current.status = C.DocumentStatus.CHUNKING.value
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
    assert task_row is not None and task_row.status == C.TaskStatus.CANCELED.value
    assert version_row is not None and version_row.status != C.DocumentStatus.READY.value
    assert vector_count(store) == 0
