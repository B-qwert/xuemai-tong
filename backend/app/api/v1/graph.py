"""User-scoped graph and evidence read APIs; empty graphs are valid."""

from __future__ import annotations

from app.api.deps import CurrentUserDep, DbSession, Pagination
from app.core import constants as C
from app.core.exceptions import AppError
from app.knowledge_graph import service as graph_service
from app.schemas.chat import GraphResponse
from app.schemas.knowledge import (
    ConceptDetail,
    ConceptListResponse,
    ConceptTimeline,
    RelationDetail,
)
from fastapi import APIRouter, Query
from sqlalchemy.orm import Session

router = APIRouter(prefix="/graph", tags=["graph"])


def _not_found(kind: str) -> AppError:
    mapping = {
        "concept": (C.ERR_CONCEPT_NOT_FOUND, "概念不存在"),
        "relation": ("RELATION_NOT_FOUND", "关系不存在"),
        "root": (C.ERR_VALIDATION, "图谱根节点不存在"),
    }
    code, message = mapping[kind]
    return AppError(message, code=code, http_status=404)


def concept_timeline_for_user(db: Session, *, user_id: str, concept_id: str) -> ConceptTimeline:
    """Current-only graph timeline; explicit-history UI is a separate future contract."""
    timeline = graph_service.concept_timeline(db, user_id=user_id, concept_id=concept_id)
    if timeline is None:
        raise _not_found("concept")
    return timeline


def get_graph_for_user(
    db: Session,
    *,
    user_id: str,
    root_type: str,
    root_id: str | None,
    depth: int,
    relation_types: str | None,
    min_confidence: float,
    max_nodes: int,
    max_edges: int,
    include_structural: bool,
) -> GraphResponse:
    try:
        parsed_types = (
            [item.strip() for item in relation_types.split(",") if item.strip()]
            if relation_types is not None
            else None
        )
        if parsed_types is not None and any(
            item
            not in {r.value for r in C.RelationType}
            | {"belongs_to_course", "belongs_to_semester", "appears_in"}
            for item in parsed_types
        ):
            raise ValueError("关系类型非法")
        data = graph_service.build_graph(
            db,
            user_id=user_id,
            root_type=root_type,
            root_id=root_id,
            depth=depth,
            relation_types=parsed_types,
            min_confidence=min_confidence,
            max_nodes=max_nodes,
            max_edges=max_edges,
            include_structural=include_structural,
        )
    except LookupError as exc:
        raise _not_found("root") from exc
    except ValueError as exc:
        raise AppError(str(exc), code=C.ERR_VALIDATION, http_status=400) from exc
    return GraphResponse.model_validate(data)


@router.get("", response_model=GraphResponse, summary="图谱查询（用户范围，overview 合法为空）")
def get_graph(
    db: DbSession,
    user: CurrentUserDep,
    root_type: str = Query(..., pattern="^(semester|course|concept|document|overview)$"),
    root_id: str | None = None,
    depth: int = Query(default=2, ge=1, le=3),
    relation_types: str | None = None,
    min_confidence: float = Query(default=0.4, ge=0, le=1),
    max_nodes: int = Query(default=300, ge=1, le=300),
    max_edges: int = Query(default=800, ge=1, le=800),
    include_structural: bool = True,
) -> GraphResponse:
    return get_graph_for_user(
        db,
        user_id=user.id,
        root_type=root_type,
        root_id=root_id,
        depth=depth,
        relation_types=relation_types,
        min_confidence=min_confidence,
        max_nodes=max_nodes,
        max_edges=max_edges,
        include_structural=include_structural,
    )


@router.get("/concepts", response_model=ConceptListResponse, summary="概念列表（P0 词典）")
def list_concepts(
    db: DbSession,
    user: CurrentUserDep,
    pagination: Pagination,
    keyword: str | None = None,
    category: str | None = Query(default=None, pattern="^(algorithm|concept|theorem|tool|other)$"),
    semester_id: str | None = None,
    min_importance: float | None = Query(default=None, ge=0, le=1),
    sort: str = "importance:desc",
) -> ConceptListResponse:
    try:
        return graph_service.list_concepts(
            db,
            user_id=user.id,
            keyword=keyword,
            category=category,
            semester_id=semester_id,
            min_importance=min_importance,
            page=pagination.page,
            page_size=pagination.page_size,
            sort=sort,
        )
    except ValueError as exc:
        raise AppError(str(exc), code=C.ERR_VALIDATION, http_status=400) from exc


@router.get("/concepts/{concept_id}", response_model=ConceptDetail, summary="概念详情及证据关系")
def get_concept(db: DbSession, user: CurrentUserDep, concept_id: str) -> ConceptDetail:
    detail = graph_service.concept_detail(db, user_id=user.id, concept_id=concept_id)
    if detail is None:
        raise _not_found("concept")
    return detail


@router.get("/concepts/{concept_id}/timeline", response_model=ConceptTimeline)
def get_concept_timeline(db: DbSession, user: CurrentUserDep, concept_id: str) -> ConceptTimeline:
    return concept_timeline_for_user(db, user_id=user.id, concept_id=concept_id)


@router.get("/relations/{relation_id}", response_model=RelationDetail)
def get_relation(db: DbSession, user: CurrentUserDep, relation_id: str) -> RelationDetail:
    detail = graph_service.get_relation(db, user_id=user.id, relation_id=relation_id)
    if detail is None:
        raise _not_found("relation")
    return detail
