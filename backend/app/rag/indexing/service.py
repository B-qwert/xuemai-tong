"""Index persisted child chunks and gate READY on verified real vectors.

SQLite is authoritative for document/version eligibility. Chroma is a separate
persistent store and cannot participate in SQLite transactions. Therefore:

* the worker indexes the authoritative child rows after the ingestion pipeline;
* vector IDs are the stable child chunk IDs (deterministic retries/upserts);
* all vectors are first written as ``staged`` and only published after the
  complete set is verified;
* a failure, cancellation or concurrent deletion never sets READY;
* READY is only published after the final SQLite flush/commit path, and search
  still rechecks SQLite eligibility and row content fingerprints;
* after an external write, rollback/cancel paths make a best-effort removal of
  the version's vectors. Even when physical removal fails, the SQLite gate makes
  them ineligible for normal search.

The embedding provider, store and guard are injectable for deterministic
temporary-database tests. Production uses the single existing embedding
provider and the configured persistent Chroma collection.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import constants as C
from app.core.logging import get_logger
from app.models import Chunk, Course, Document, DocumentVersion
from app.rag.embedding import EmbeddingProvider, EmbeddingResult, get_embedding_provider
from app.rag.indexing.store import ChromaVectorStore, get_vector_store
from app.utils.ids import make_vector_id
from app.utils.time import utc_now_iso

logger = get_logger(__name__)


class VectorIndexError(RuntimeError):
    """Safe indexing failure carrying a stable code and a display-only message."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


@dataclass(frozen=True)
class IndexVerification:
    """Verification result for one version's authoritative child chunks."""

    version_id: str
    child_ids: tuple[str, ...]
    vector_count: int
    dim: int


@dataclass(frozen=True)
class _VectorSpec:
    chunk_id: str
    content: str
    metadata: dict[str, str | int | float | bool]


@dataclass(frozen=True)
class _Source:
    version: DocumentVersion
    document: Document
    course: Course
    specs: list[_VectorSpec]


def _content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _load_source(session: Session, *, user_id: str, version_id: str) -> _Source | None:
    """Load owned child rows, or return None for stage-six's no-chunk compat state.

    A legacy/test pipeline result with no persisted chunks and zero chunk counts
    is not marked ready. It remains a successful stage-six chunk-complete record.
    Persisted parent-only blocks are not indexable and are an explicit error.
    """
    try:
        version = session.scalar(
            select(DocumentVersion)
            .join(Document, Document.id == DocumentVersion.document_id)
            .join(Course, Course.id == Document.course_id)
            .where(
                DocumentVersion.id == version_id,
                DocumentVersion.user_id == user_id,
                Document.user_id == user_id,
                Course.user_id == user_id,
                Document.deleted_at.is_(None),
            )
        )
        if version is None:
            raise VectorIndexError("DOCUMENT_DELETED", "资料已删除，任务终止")
        document = session.get(Document, version.document_id)
        if document is None or document.deleted_at is not None:
            raise VectorIndexError("DOCUMENT_DELETED", "资料已删除，任务终止")
        course = session.get(Course, document.course_id)
        if course is None or course.user_id != user_id:
            raise VectorIndexError("DOCUMENT_DELETED", "资料已删除，任务终止")
        count = session.scalar(
            select(func.count(Chunk.id)).where(
                Chunk.user_id == user_id, Chunk.version_id == version_id
            )
        )
        if int(count or 0) == 0:
            # Keep stage-six's "task succeeded, version chunking, no persisted
            # chunks" compatibility path. It never marks READY.
            return None
        rows = session.execute(
            select(Chunk.id, Chunk.content, Chunk.parent_id)
            .where(
                Chunk.user_id == user_id,
                Chunk.version_id == version_id,
                Chunk.chunk_type == C.ChunkType.CHILD.value,
                Chunk.parent_id.is_not(None),
            )
            .order_by(Chunk.chunk_index.asc())
        ).all()
        expected_total = int(version.parent_chunk_count) + len(rows)
        if not rows or int(version.chunk_count) not in {len(rows), expected_total}:
            raise VectorIndexError("INDEX_CHUNK_COUNT_MISMATCH", "文本块数量与版本记录不一致")
        specs: list[_VectorSpec] = []
        seen: set[str] = set()
        for chunk_id, content, parent_id in rows:
            if not content.strip() or chunk_id in seen or not parent_id:
                raise VectorIndexError("INDEX_CHUNK_INVALID", "文本块内容无效")
            seen.add(chunk_id)
            specs.append(
                _VectorSpec(
                    chunk_id=make_vector_id(chunk_id),
                    content=content,
                    metadata={
                        "user_id": user_id,
                        "document_id": version.document_id,
                        "version_id": version.id,
                        "chunk_id": chunk_id,
                        "parent_id": parent_id,
                        "semester_id": course.semester_id,
                        "course_id": course.id,
                        "doc_type": document.doc_type,
                        "file_ext": version.file_ext,
                        "content_hash": _content_hash(content),
                        "indexing_status": "staged",
                    },
                )
            )
    except VectorIndexError:
        raise
    except Exception as exc:
        raise VectorIndexError("INDEX_STORAGE_FAILED", "向量索引读取失败，请重试") from exc
    return _Source(version=version, document=document, course=course, specs=specs)


def _check_embedding(result: EmbeddingResult, *, expected_count: int) -> int:
    if result.count != expected_count or len(result.vectors) != expected_count:
        raise VectorIndexError("INDEX_VECTOR_COUNT_MISMATCH", "向量数量与子块数量不一致")
    if result.dim <= 0 or not result.vectors:
        raise VectorIndexError("INDEX_VECTOR_INVALID", "向量维度无效")
    try:
        dim = ChromaVectorStore.validate_vectors(result.vectors, expected_dim=result.dim)
    except Exception as exc:
        raise VectorIndexError("INDEX_VECTOR_INVALID", "向量包含非法数值") from exc
    return dim


def _expected_specs(
    source_meta: list[dict[str, Any]], dim: int, stage: str
) -> list[dict[str, Any]]:
    return [{**meta, "indexing_status": stage, "vector_dim": dim} for meta in source_meta]


def _verify_records(
    raw: dict[str, Any],
    *,
    specs: list[_VectorSpec],
    dim: int | None,
    stage: str,
) -> None:
    """Validate exact set, user/version ownership, hash and finite dimensions."""
    want = {spec.chunk_id for spec in specs}
    ids = list(raw.get("ids", []))
    if len(ids) != len(want) or set(ids) != want:
        raise VectorIndexError("INDEX_VERIFY_FAILED", "向量索引完整性校验失败")
    metas = raw.get("metadatas", [])
    if not isinstance(metas, list) or len(metas) != len(want):
        raise VectorIndexError("INDEX_VERIFY_FAILED", "向量索引完整性校验失败")
    by_id = {m.get("chunk_id"): m for m in metas if isinstance(m, dict)}
    for spec in specs:
        meta = by_id.get(spec.chunk_id)
        if meta is None:
            raise VectorIndexError("INDEX_VERIFY_FAILED", "向量索引完整性校验失败")
        for key, value in spec.metadata.items():
            if key != "indexing_status" and meta.get(key) != value:
                raise VectorIndexError("INDEX_VERIFY_FAILED", "向量归属、版本或内容哈希不一致")
        if meta.get("indexing_status") != stage:
            raise VectorIndexError("INDEX_VERIFY_FAILED", "向量索引状态不一致")
        if dim is not None and meta.get("vector_dim") != dim:
            raise VectorIndexError("INDEX_VECTOR_DIMENSION", "向量维度不一致")
    if dim is not None:
        try:
            embeddings = raw.get("embeddings", [])
            if len(embeddings) != len(want):
                raise ValueError("embedding count")
            ChromaVectorStore.validate_vectors(embeddings, expected_dim=dim)
        except Exception as exc:
            raise VectorIndexError("INDEX_VECTOR_INVALID", "已存向量维度或数值无效") from exc


def _upsert(
    store: ChromaVectorStore,
    *,
    specs: list[_VectorSpec],
    vectors: list[list[float]],
    dim: int,
    stage: str,
    guard: Callable[[], None] | None,
    batch_size: int | None,
) -> None:
    if len(specs) != len(vectors):
        raise VectorIndexError("INDEX_VECTOR_COUNT_MISMATCH", "向量数量与子块数量不一致")
    batch = max(1, min(batch_size or len(specs), len(specs)))
    metas = _expected_specs([spec.metadata for spec in specs], dim, stage)
    for start in range(0, len(specs), batch):
        if guard:
            guard()
        store.upsert(
            ids=[spec.chunk_id for spec in specs[start : start + batch]],
            embeddings=vectors[start : start + batch],
            metadatas=metas[start : start + batch],
        )


def _read_and_verify(
    store: ChromaVectorStore, *, specs: list[_VectorSpec], dim: int | None, stage: str
) -> None:
    raw = store.get([spec.chunk_id for spec in specs], include_embeddings=dim is not None)
    _verify_records(raw, specs=specs, dim=dim, stage=stage)


def index_version(
    session: Session,
    *,
    user_id: str,
    version_id: str,
    provider: EmbeddingProvider | None = None,
    store: ChromaVectorStore | None = None,
    guard: Callable[[], None] | None = None,
    batch_size: int | None = None,
) -> IndexVerification | None:
    """Embed all child rows with the unified provider and prepare READY.

    Returns ``None`` only for stage-six's no-persisted-chunks compatibility case.
    Does not commit the final READY state; the existing worker performs its
    cancel/delete post-check and commits task success + READY together. The
    embedding stage transition is committed beforehand so progress is observable.
    """
    source = _load_source(session, user_id=user_id, version_id=version_id)
    if source is None:
        return None
    if guard:
        guard()
    version = source.version
    try:
        version.status = C.DocumentStatus.EMBEDDING.value
        version.error_message = None
        session.flush()
        session.commit()
    except Exception as exc:
        raise VectorIndexError("INDEX_STORAGE_FAILED", "向量索引状态保存失败，请重试") from exc
    source = _load_source(session, user_id=user_id, version_id=version_id)
    if source is None:
        raise VectorIndexError("INDEX_CHUNK_COUNT_MISMATCH", "文本块数量与版本记录不一致")
    version = source.version
    specs = source.specs
    injected_provider = provider
    provider = provider or get_embedding_provider()
    store = store or get_vector_store()
    external_written = False

    def guarded() -> None:
        if guard:
            guard()

    try:
        guarded()
        try:
            result = provider.embed_documents([spec.content for spec in specs])
        except Exception as exc:
            raise VectorIndexError(
                "EMBEDDING_UNAVAILABLE", "本地向量模型暂时不可用，请稍后重试"
            ) from exc
        dim = _check_embedding(result, expected_count=len(specs))
        guarded()
        # Rebuild must not leave old published child vectors for this version.
        # READY is held back until the fresh complete set passes verification.
        try:
            store.delete(where={"$and": [{"version_id": version_id}, {"user_id": user_id}]})
        except Exception as exc:
            raise VectorIndexError("INDEX_VECTOR_WRITE_FAILED", "向量索引清理失败，请重试") from exc
        external_written = True
        _upsert(
            store,
            specs=specs,
            vectors=result.vectors,
            dim=dim,
            stage="staged",
            guard=guard,
            batch_size=batch_size,
        )
        _read_and_verify(store, specs=specs, dim=dim, stage="staged")
        guarded()
        _upsert(
            store,
            specs=specs,
            vectors=result.vectors,
            dim=dim,
            stage="published",
            guard=guard,
            batch_size=batch_size,
        )
        _read_and_verify(store, specs=specs, dim=dim, stage="published")
        guarded()
        # Release any long-lived read/write snapshot before checking the SQLite
        # source of truth again. No vector state is considered searchable yet.
        session.rollback()
        if guarded:
            guarded()
        current = _load_source(session, user_id=user_id, version_id=version_id)
        if current is None:
            raise VectorIndexError("INDEX_CHUNK_COUNT_MISMATCH", "文本块数量与版本记录不一致")
        version = current.version
        version.status = C.DocumentStatus.READY.value
        version.error_message = None
        version.ready_at = utc_now_iso()
        session.flush()
        logger.info(
            "索引校验通过 version=%s child=%d dim=%d provider=%s",
            version_id,
            len(specs),
            dim,
            "injected" if injected_provider is not None else "configured",
        )
        return IndexVerification(
            version_id=version_id,
            child_ids=tuple(spec.chunk_id for spec in specs),
            vector_count=len(specs),
            dim=dim,
        )
    except VectorIndexError:
        if external_written:
            try:
                # Partial staged/published batches are never searchable because
                # the version is not READY, but retries/rebuilds should start
                # clean. Cleanup failure remains safe via the SQLite gate.
                store.delete(where={"$and": [{"version_id": version_id}, {"user_id": user_id}]})
            except Exception:
                logger.warning("索引失败后清理未完成 version=%s（SQLite gate 仍生效）", version_id)
        raise
    except Exception as exc:
        if external_written:
            try:
                store.delete(where={"$and": [{"version_id": version_id}, {"user_id": user_id}]})
            except Exception:
                logger.warning("索引异常后清理未完成 version=%s（SQLite gate 仍生效）", version_id)
        logger.warning(
            "索引失败 version=%s phase=%s type=%s",
            version_id,
            "vector_write_or_read" if external_written else "embedding",
            type(exc).__name__,
        )
        raise VectorIndexError(
            "INDEX_VECTOR_WRITE_FAILED" if external_written else "EMBEDDING_UNAVAILABLE",
            "向量索引写入失败，请重试"
            if external_written
            else "本地向量模型暂时不可用，请稍后重试",
        ) from exc


def verify_version(
    session: Session,
    *,
    user_id: str,
    version_id: str,
    store: ChromaVectorStore | None = None,
) -> IndexVerification:
    """Verify a READY version's complete published vector set; no mutation."""
    source = _load_source(session, user_id=user_id, version_id=version_id)
    if source is None:
        raise VectorIndexError("INDEX_NOT_READY", "版本尚未就绪")
    if source.version.status != C.DocumentStatus.READY.value:
        raise VectorIndexError("INDEX_NOT_READY", "版本尚未就绪")
    store = store or get_vector_store()
    try:
        raw = store.get([spec.chunk_id for spec in source.specs], include_embeddings=True)
        _verify_records(raw, specs=source.specs, dim=None, stage="published")
        embeddings = raw.get("embeddings", [])
        dim = ChromaVectorStore.validate_vectors(embeddings)
        for meta in raw.get("metadatas", []):
            if meta.get("vector_dim") != dim:
                raise VectorIndexError("INDEX_VECTOR_DIMENSION", "向量维度不一致")
    except VectorIndexError:
        raise
    except Exception as exc:
        raise VectorIndexError("INDEX_VERIFY_FAILED", "向量索引完整性校验失败") from exc
    return IndexVerification(
        version_id=version_id,
        child_ids=tuple(spec.chunk_id for spec in source.specs),
        vector_count=len(source.specs),
        dim=dim,
    )


def delete_version_vectors(
    *, version_id: str, user_id: str, store: ChromaVectorStore | None = None
) -> bool:
    """Best-effort removal of non-eligible vectors after DB publish/rollback.

    No exception escapes; the SQLite eligibility gate is independent of whether
    this physical cleanup succeeds, and pending vectors are re-checked on search.
    """
    try:
        store = store or get_vector_store()
        # A database delete for a never-indexed/chunk-only legacy document must
        # remain a pure metadata operation. Opening/creating a fresh Chroma
        # collection merely to delete nothing would both create spurious state
        # and break the health "uninitialized collection is degraded" invariant.
        persist_dir = getattr(store, "persist_dir", None)
        if persist_dir is not None and not (Path(persist_dir) / "chroma.sqlite3").is_file():
            return True
        store.delete(where={"$and": [{"version_id": version_id}, {"user_id": user_id}]})
        return True
    except Exception:
        logger.warning("向量清理未完成 version=%s（检索仍由 SQLite 状态门槛排除）", version_id)
        return False


def cleanup_version_vectors(
    *, version_id: str, user_id: str, store: ChromaVectorStore | None = None
) -> bool:
    """Alias used by worker rollback and document deletion cleanup."""
    return delete_version_vectors(version_id=version_id, user_id=user_id, store=store)


def pending_version_ids(session: Session, *, user_id: str) -> list[str]:
    """Chunk-complete versions awaiting real embedding; read-only, never mutates."""
    rows = session.scalars(
        select(DocumentVersion.id)
        .join(Document, Document.id == DocumentVersion.document_id)
        .where(
            DocumentVersion.user_id == user_id,
            Document.user_id == user_id,
            Document.deleted_at.is_(None),
            DocumentVersion.id == Document.current_version_id,
            DocumentVersion.status == C.DocumentStatus.CHUNKING.value,
            DocumentVersion.chunk_count > 0,
        )
        .order_by(DocumentVersion.created_at.asc())
    ).all()
    return list(rows)


__all__ = [
    "IndexVerification",
    "VectorIndexError",
    "cleanup_version_vectors",
    "delete_version_vectors",
    "index_version",
    "pending_version_ids",
    "verify_version",
]
