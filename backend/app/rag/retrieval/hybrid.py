"""Hybrid retrieval over the real SQLite source of truth and persisted Chroma.

Vector and BM25 ranks are retained separately. RRF is ranking consensus only,
not a probability or confidence. Chroma returns candidates by user/version
scope; SQLite then authorizes every candidate against user, current/history
policy, READY, deletion and the persisted child content fingerprint. BM25 uses
the existing token intersection filter, never drops legitimate zero/negative
scores, and is bounded to the authorized corpus.
"""

from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.core import constants as C
from app.core.config import settings
from app.models import Chunk, Course, Document, DocumentVersion, Semester
from app.rag.embedding import EmbeddingProvider, get_embedding_provider
from app.rag.indexing.store import ChromaVectorStore, get_vector_store
from app.rag.retrieval.bm25 import BM25Index
from app.rag.retrieval.dedup import (
    CurrentVersionAuthorities,
    DedupCandidate,
    suppress_near_duplicates_report,
)
from app.rag.retrieval.history_scope import HistoryScopeError, resolve_history_scope
from app.rag.retrieval.rrf import RRFResult, rrf_fuse

RetrievalMode = Literal["vector", "bm25", "hybrid"]


class RetrievalError(RuntimeError):
    """Safe error carrying an existing contract error code."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        http_status: int = 503,
        reason: str | None = None,
    ) -> None:
        self.code = code
        self.message = message
        self.http_status = http_status
        self.reason = reason
        super().__init__(message)


@dataclass(frozen=True)
class RetrievalResult:
    """One authorized child hit with optional expanded parent context."""

    chunk_id: str
    parent_id: str | None
    content: str
    context: str | None
    semester_id: str
    semester_name: str
    course_id: str
    course_name: str
    document_id: str
    document_title: str
    version_id: str
    version_no: int
    doc_type: str
    page: int | None
    section: str | None
    rrf_score: float
    hit_sources: tuple[str, ...]
    vector_rank: int | None = None
    bm25_rank: int | None = None
    cosine_similarity: float | None = None
    cosine_distance: float | None = None
    bm25_score: float | None = None
    page_end: int | None = None
    file_ext: str | None = None

    @property
    def citation_evidence(self) -> dict[str, Any]:
        return {
            "chunk_id": self.chunk_id,
            "document_id": self.document_id,
            "version_id": self.version_id,
            "version_no": self.version_no,
            "semester_id": self.semester_id,
            "semester_name": self.semester_name,
            "course_id": self.course_id,
            "course_name": self.course_name,
            "document_title": self.document_title,
            "doc_type": self.doc_type,
            "page_no": self.page,
            "section_path": self.section,
            "content": self.content,
        }


@dataclass
class _BM25Cache:
    key: tuple[tuple[str, str, str], ...]
    index: BM25Index


_bm25_cache_lock = threading.Lock()
_bm25_cache: _BM25Cache | None = None


def _authorized_rows(
    session: Session,
    *,
    user_id: str,
    semester_ids: list[str],
    course_ids: list[str],
    doc_types: list[str],
    version_ids: list[str],
    include_history: bool,
) -> list[dict[str, Any]]:
    """Read exact persisted child rows eligible under the chosen policy.

    Default matches existing ``eligible_versions_statement``: current READY
    version, non-deleted owned document and owned course/semester.
    Historical mode is explicit and requires an actual owned ready version ID;
    it never falls back to an old version when the current version is not ready.
    """
    clauses = [
        Document.user_id == user_id,
        DocumentVersion.user_id == user_id,
        Chunk.user_id == user_id,
        Course.user_id == user_id,
        Semester.user_id == user_id,
        Document.deleted_at.is_(None),
        DocumentVersion.status == C.DocumentStatus.READY.value,
        DocumentVersion.chunk_count > 0,
        Chunk.chunk_type == C.ChunkType.CHILD.value,
        Chunk.parent_id.is_not(None),
    ]
    if include_history:
        if not version_ids:
            return []
        clauses.append(DocumentVersion.id.in_(version_ids))
    else:
        clauses.append(DocumentVersion.id == Document.current_version_id)
    if course_ids:
        clauses.append(Document.course_id.in_(course_ids))
    if semester_ids:
        clauses.append(Course.semester_id.in_(semester_ids))
    if doc_types:
        clauses.append(Document.doc_type.in_(doc_types))
    statement = (
        select(
            Chunk.id,
            Chunk.parent_id,
            Chunk.content,
            Semester.id,
            Semester.name,
            Course.id,
            Course.name,
            Document.id,
            Document.title,
            DocumentVersion.id,
            DocumentVersion.version_no,
            Document.doc_type,
            Chunk.page_start,
            Chunk.section_path,
            Chunk.content_hash,
            Chunk.page_end,
            DocumentVersion.file_ext,
        )
        .select_from(Chunk)
        .join(DocumentVersion, DocumentVersion.id == Chunk.version_id)
        .join(
            Document,
            and_(
                Document.id == DocumentVersion.document_id,
                Document.user_id == DocumentVersion.user_id,
            ),
        )
        .join(Course, Course.id == Document.course_id)
        .join(Semester, Semester.id == Course.semester_id)
        .where(*clauses)
        .order_by(Chunk.id.asc())
    )
    return [
        {
            "id": row[0],
            "parent_id": row[1],
            "content": row[2],
            "semester_id": row[3],
            "semester_name": row[4],
            "course_id": row[5],
            "course_name": row[6],
            "document_id": row[7],
            "document_title": row[8],
            "version_id": row[9],
            "version_no": int(row[10]),
            "doc_type": row[11],
            "page": row[12],
            "section": row[13],
            "hash": row[14],
            "page_end": row[15],
            "file_ext": row[16],
        }
        for row in session.execute(statement).all()
    ]


def _current_version_authorities(
    session: Session, *, user_id: str, document_ids: list[str]
) -> tuple[CurrentVersionAuthorities, list[dict[str, Any]]]:
    """Read the single authoritative current pointer for candidate documents.

    ``documents.current_version_id`` is the only current authority. An absent
    pointer, a missing/wrong-document target or a non-READY current version is
    returned as an unusable authority so dedup degrades to per-version rules.
    """
    if not document_ids:
        return {}, []
    rows = session.execute(
        select(
            Document.id,
            Document.current_version_id,
            DocumentVersion.id,
            DocumentVersion.document_id,
            DocumentVersion.status,
        )
        .outerjoin(
            DocumentVersion,
            and_(
                DocumentVersion.id == Document.current_version_id,
                DocumentVersion.user_id == Document.user_id,
            ),
        )
        .where(
            Document.id.in_(document_ids),
            Document.user_id == user_id,
            Document.deleted_at.is_(None),
        )
        .order_by(Document.id.asc())
    ).all()
    authorities: dict[str, frozenset[str] | None] = {}
    diagnostics: list[dict[str, Any]] = []
    for document_id, current_id, version_id, version_document_id, status in rows:
        if not current_id:
            authorities[document_id] = None
            diagnostics.append({"document_id": document_id, "reason": "current_version_missing"})
        elif version_id is None or version_document_id != document_id:
            authorities[document_id] = None
            diagnostics.append(
                {
                    "document_id": document_id,
                    "reason": "current_version_target_invalid",
                    "current_version_id": current_id,
                }
            )
        elif status != C.DocumentStatus.READY.value:
            # Keep the raw pointer so the pure dedup report records that the
            # current version is not among the READY candidates. The diagnostic
            # below records the more specific state for audit.
            authorities[document_id] = frozenset({current_id})
            diagnostics.append(
                {
                    "document_id": document_id,
                    "reason": "current_version_not_ready",
                    "current_version_id": current_id,
                    "status": status,
                }
            )
        else:
            authorities[document_id] = frozenset({current_id})
    return authorities, diagnostics


def _bm25_for(rows: list[dict[str, Any]]) -> BM25Index:
    """Cache only for the exact authorized child ID/content-hash/version set.

    Changes in eligibility or text force a new index. No UTF-8/jieba cache is
    built for unauthorized blocks. The built-in BM25 filter remains unchanged.
    """
    global _bm25_cache
    key = tuple((row["id"], row["hash"], row["version_id"]) for row in rows)
    with _bm25_cache_lock:
        if _bm25_cache is not None and _bm25_cache.key == key:
            return _bm25_cache.index
        index = BM25Index()
        index.build([(row["id"], row["content"]) for row in rows])
        _bm25_cache = _BM25Cache(key=key, index=index)
        return index


def clear_bm25_cache() -> None:
    """Release cached corpus after store/config changes (never touches SQLite)."""
    global _bm25_cache
    with _bm25_cache_lock:
        _bm25_cache = None


def _where(
    *,
    user_id: str,
    version_ids: list[str],
    course_ids: list[str],
    semester_ids: list[str],
    doc_types: list[str],
) -> dict[str, Any]:
    clauses: list[dict[str, Any]] = [
        {"user_id": user_id},
        {"version_id": {"$in": version_ids}},
        {"indexing_status": "published"},
    ]
    if course_ids:
        clauses.append({"course_id": {"$in": course_ids}})
    if semester_ids:
        clauses.append({"semester_id": {"$in": semester_ids}})
    if doc_types:
        clauses.append({"doc_type": {"$in": doc_types}})
    return {"$and": clauses}


def retrieve(
    session: Session,
    *,
    user_id: str,
    query: str,
    semester_ids: list[str] | None = None,
    course_ids: list[str] | None = None,
    doc_types: list[str] | None = None,
    mode: RetrievalMode = "hybrid",
    top_n: int = 8,
    version_ids: list[str] | None = None,
    include_history: bool = False,
    parent_context_chars: int = 2400,
    max_context_chars: int = 8000,
    vector_top_k: int | None = None,
    bm25_top_k: int | None = None,
    rrf_k: int | None = None,
    provider: EmbeddingProvider | None = None,
    store: ChromaVectorStore | None = None,
) -> tuple[list[RetrievalResult], dict[str, Any]]:
    """Retrieve authorized child hits with bounded deduplicated parent context.

    ``mode=vector/bm25/hybrid`` are stable comparison entry points. Only paths
    actually requested run; injecting provider/store is for controlled tests.
    No relevance/similarity value is interpreted as answer trustworthiness.
    """
    clean_query = query.strip()
    if (
        not clean_query
        or mode not in {"vector", "bm25", "hybrid"}
        or not isinstance(top_n, int)
        or isinstance(top_n, bool)
        or not 1 <= top_n <= 20
        or not 0 <= parent_context_chars <= max_context_chars
        or max_context_chars < 0
    ):
        raise RetrievalError("VALIDATION_ERROR", "检索参数非法")
    try:
        history_scope = resolve_history_scope(
            session,
            user_id=user_id,
            include_history=include_history,
            version_ids=version_ids,
            semester_ids=semester_ids,
            course_ids=course_ids,
            doc_types=doc_types,
            verify_index=True,
            store=store,
        )
    except HistoryScopeError as exc:
        raise RetrievalError(
            exc.code,
            exc.message,
            http_status=exc.http_status,
            reason=exc.reason,
        ) from exc
    include_history = history_scope.include_history
    version_ids = list(history_scope.version_ids)
    timings = {"preprocess_ms": 0, "vector_ms": 0, "bm25_ms": 0, "fusion_ms": 0, "total_ms": 0}
    started = time.perf_counter()
    rows = _authorized_rows(
        session,
        user_id=user_id,
        semester_ids=list(semester_ids or []),
        course_ids=list(course_ids or []),
        doc_types=list(doc_types or []),
        version_ids=list(version_ids or []),
        include_history=include_history,
    )
    by_id = {row["id"]: row for row in rows}
    timings["preprocess_ms"] = int((time.perf_counter() - started) * 1000)
    ranked_lists: dict[str, list[str]] = {}
    vector_stats: dict[str, tuple[float, int]] = {}
    bm25_stats: dict[str, tuple[float, int]] = {}
    if rows and mode in {"vector", "hybrid"}:
        t0 = time.perf_counter()
        provider = provider or get_embedding_provider()
        store = store or get_vector_store()
        try:
            qv = provider.embed_query(clean_query)
            ChromaVectorStore.validate_vectors([qv])
            candidate_limit = vector_top_k or settings.TOP_K_VECTOR
            results = store.query(
                embedding=qv,
                n_results=min(max(1, candidate_limit), len(rows)),
                where=_where(
                    user_id=user_id,
                    version_ids=list(dict.fromkeys(row["version_id"] for row in rows)),
                    course_ids=list(course_ids or []),
                    semester_ids=list(semester_ids or []),
                    doc_types=list(doc_types or []),
                ),
            )
        except Exception as exc:
            timings["vector_ms"] = int((time.perf_counter() - t0) * 1000)
            raise RetrievalError(
                "EMBEDDING_MODEL_UNAVAILABLE",
                "本地向量模型或向量索引暂不可用，请稍后重试",
            ) from exc
        accepted: list[str] = []
        for candidate_id, distance, meta in zip(
            results.get("ids", []),
            results.get("distances", []),
            results.get("metadatas", []),
            strict=True,
        ):
            row = by_id.get(candidate_id)
            if row is None or not isinstance(meta, dict):
                continue
            if (
                meta.get("user_id") != user_id
                or meta.get("version_id") != row["version_id"]
                or meta.get("chunk_id") != candidate_id
                or meta.get("parent_id") != row["parent_id"]
                or meta.get("content_hash") != row["hash"]
                or meta.get("indexing_status") != "published"
            ):
                continue
            if (
                not isinstance(distance, (int, float))
                or not math.isfinite(distance)
                or distance < -1e-6
                or distance > 2.0 + 1e-6
            ):
                continue
            accepted.append(candidate_id)
            vector_stats[candidate_id] = (float(distance), len(accepted))
        ranked_lists["vector"] = accepted
        timings["vector_ms"] = int((time.perf_counter() - t0) * 1000)
    if rows and mode in {"bm25", "hybrid"}:
        t0 = time.perf_counter()
        bm25_limit = bm25_top_k or settings.TOP_K_BM25
        raw_hits = _bm25_for(rows).search(clean_query, top_k=bm25_limit)
        accepted_bm25: list[str] = []
        for hit in raw_hits:
            if hit.doc_id not in by_id:
                continue
            accepted_bm25.append(hit.doc_id)
            bm25_stats[hit.doc_id] = (float(hit.score), len(accepted_bm25))
        ranked_lists["bm25"] = accepted_bm25
        timings["bm25_ms"] = int((time.perf_counter() - t0) * 1000)
    t0 = time.perf_counter()
    if mode == "hybrid":
        fused: list[RRFResult] = rrf_fuse(
            ranked_lists,
            k=rrf_k if rrf_k is not None else settings.RRF_K,
            top_k=None,
        )
    else:
        # Single-route comparison still uses the existing RRF formula over one
        # ranked list (only that route); retain its raw rank in sources. Never
        # present this as a probability or confidence.
        ranked = ranked_lists.get(mode, [])
        fused = rrf_fuse(
            {mode: ranked},
            k=rrf_k if rrf_k is not None else settings.RRF_K,
            top_k=None,
        )
    verified: list[tuple[RRFResult, dict[str, Any]]] = []
    for item in fused:
        row = by_id.get(item.doc_id)
        if row is None:
            continue
        actual_hash = session.scalar(
            select(Chunk.content_hash).where(
                Chunk.id == row["id"],
                Chunk.user_id == user_id,
                Chunk.version_id == row["version_id"],
            )
        )
        if actual_hash != row["hash"]:
            continue
        verified.append((item, row))
    dedup_input = [
        DedupCandidate(
            chunk_id=row["id"],
            document_id=row["document_id"],
            version_id=row["version_id"],
            content=row["content"],
            content_hash=row["hash"],
        )
        for _item, row in verified
    ]
    candidate_document_ids = sorted({row["document_id"] for _item, row in verified})
    current_authorities, current_authority_diagnostics = _current_version_authorities(
        session, user_id=user_id, document_ids=candidate_document_ids
    )
    requested_version_count = len(dict.fromkeys(version_ids or []))
    explicit_multi_version_history = bool(include_history and requested_version_count >= 2)
    dedup_report = suppress_near_duplicates_report(
        dedup_input,
        current_version_ids=current_authorities,
        preserve_explicit_history_versions=explicit_multi_version_history,
    )
    duplicate_drops = dedup_report.drops
    dropped_ids = {drop.dropped_chunk_id for drop in duplicate_drops}
    timings["fusion_ms"] = int((time.perf_counter() - t0) * 1000)
    out: list[RetrievalResult] = []
    seen_parents: set[str] = set()
    budget_used = 0
    for item, row in verified:
        if len(out) >= top_n:
            break
        if item.doc_id in dropped_ids:
            continue
        parent_text: str | None = None
        parent_id = row["parent_id"]
        if parent_id and parent_id not in seen_parents and budget_used < max_context_chars:
            parent = session.scalar(
                select(Chunk.content).where(
                    Chunk.id == parent_id,
                    Chunk.user_id == user_id,
                    Chunk.version_id == row["version_id"],
                    Chunk.chunk_type == "parent",
                )
            )
            if parent:
                allow = min(max_context_chars - budget_used, parent_context_chars)
                parent_text = parent[:allow] if len(parent) > allow else parent
                budget_used += len(parent_text)
                seen_parents.add(parent_id)
        vstat = vector_stats.get(item.doc_id)
        bstat = bm25_stats.get(item.doc_id)
        out.append(
            RetrievalResult(
                chunk_id=row["id"],
                parent_id=parent_id,
                content=row["content"],
                context=parent_text,
                semester_id=row["semester_id"],
                semester_name=row["semester_name"],
                course_id=row["course_id"],
                course_name=row["course_name"],
                document_id=row["document_id"],
                document_title=row["document_title"],
                version_id=row["version_id"],
                version_no=row["version_no"],
                doc_type=row["doc_type"],
                page=row["page"],
                section=row["section"],
                rrf_score=item.rrf_score,
                hit_sources=tuple(sorted(item.sources, key=lambda x: (x != "vector", x))),
                vector_rank=item.sources.get("vector"),
                bm25_rank=item.sources.get("bm25"),
                cosine_distance=vstat[0] if vstat else None,
                cosine_similarity=(max(-1.0, min(1.0, 1.0 - vstat[0])) if vstat else None),
                bm25_score=bstat[0] if bstat else None,
                page_end=row["page_end"],
                file_ext=row["file_ext"],
            )
        )
    timings["total_ms"] = int((time.perf_counter() - started) * 1000)
    info = {
        "mode": mode,
        "timing": timings,
        "eligible_children": len(rows),
        "parent_context_chars": budget_used,
        "near_duplicate_suppressed": len(duplicate_drops),
        "near_duplicate_policy": {
            **dedup_report.policy,
            "current_authority_diagnostics": current_authority_diagnostics,
            "explicit_multi_version_history": explicit_multi_version_history,
            "requested_history_version_count": requested_version_count,
        },
        "cross_version_dedup_degraded": dedup_report.degraded,
        "duplicate_drops": [
            {
                "dropped_chunk_id": drop.dropped_chunk_id,
                "kept_chunk_id": drop.kept_chunk_id,
                "document_id": drop.document_id,
                "version_id": drop.version_id,
                "kept_version_id": drop.kept_version_id,
                "reason": drop.reason,
                "similarity": drop.similarity,
                "scope": drop.scope,
            }
            for drop in duplicate_drops
        ],
        "filters": {
            "semester_ids": semester_ids or None,
            "course_ids": course_ids or None,
            "doc_types": doc_types or None,
            "include_history": include_history,
            "version_ids": version_ids or None,
            "scope": history_scope.echo(),
        },
    }
    return out, info


__all__ = ["RetrievalError", "RetrievalResult", "clear_bm25_cache", "retrieve"]
