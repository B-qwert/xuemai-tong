"""Knowledge search API bound to the server-side current user."""

from __future__ import annotations

from app.api.deps import CurrentUserDep, DbSession
from app.core import constants as C
from app.core.exceptions import AppError
from app.rag.retrieval.hybrid import RetrievalError, retrieve
from app.schemas.search import (
    SearchFilterEcho,
    SearchRequest,
    SearchResponse,
    SearchResultItem,
    SearchTiming,
)
from fastapi import APIRouter

router = APIRouter(prefix="/search", tags=["search"])


def search_for_user(db, *, user_id: str, payload: SearchRequest) -> SearchResponse:
    """Shared service entry for the HTTP API and Agent search tool."""
    mode = payload.mode or ("hybrid" if payload.use_hybrid else "vector")
    # Explicit `mode` wins; legacy `use_hybrid` only influences defaulting.
    if payload.expand_semesters:
        raise AppError(
            "expand_semesters 本轮未实现，不会悄悄扩大检索范围；"
            "请显式给出 semester_ids 或使用 include_history + version_ids",
            code=C.ERR_VALIDATION,
            http_status=400,
        )
    try:
        hits, info = retrieve(
            db,
            user_id=user_id,
            query=payload.query,
            semester_ids=payload.semester_ids,
            course_ids=payload.course_ids,
            doc_types=[item.value for item in payload.doc_types] if payload.doc_types else None,
            mode=mode,  # type: ignore[arg-type]
            top_n=payload.top_n,
            rrf_k=payload.rrf_k,
            version_ids=payload.version_ids,
            include_history=payload.include_history,
        )
    except RetrievalError as exc:
        details: dict[str, object] = {
            "query_length": len(payload.query),
            "mode": mode,
        }
        if exc.reason:
            details.update(
                {
                    "field": "version_ids",
                    "reason": exc.reason,
                    "reason_code": exc.reason,
                }
            )
        raise AppError(
            exc.message,
            code=exc.code,
            details=details,
            http_status=exc.http_status,
        ) from exc
    return SearchResponse(
        query=payload.query,
        total=len(hits),
        results=[
            SearchResultItem(
                chunk_id=item.chunk_id,
                parent_id=item.parent_id,
                content=item.content,
                context=item.context,
                rrf_score=item.rrf_score,
                vector_rank=item.vector_rank,
                bm25_rank=item.bm25_rank,
                hit_sources=list(item.hit_sources),
                cosine_similarity=item.cosine_similarity,
                cosine_distance=item.cosine_distance,
                bm25_score=item.bm25_score,
                semester={"id": item.semester_id, "name": item.semester_name},
                course={"id": item.course_id, "name": item.course_name},
                document={"id": item.document_id, "title": item.document_title},
                version={"id": item.version_id, "version_no": item.version_no},
                page=item.page,
                section=item.section,
                doc_type=item.doc_type,  # type: ignore[arg-type]
            )
            for item in hits
        ],
        filters_applied=SearchFilterEcho(
            semester_ids=payload.semester_ids,
            course_ids=payload.course_ids,
            doc_types=payload.doc_types,
        ),
        timing=SearchTiming(**info["timing"]),
    )


@router.post("", response_model=SearchResponse, summary="知识检索（真实向量、BM25 与 RRF）")
def search_knowledge(db: DbSession, user: CurrentUserDep, payload: SearchRequest) -> SearchResponse:
    """Search current READY documents by default; history only on explicit scope."""
    return search_for_user(db, user_id=user.id, payload=payload)
