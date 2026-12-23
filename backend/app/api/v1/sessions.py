"""User-scoped session and message CRUD, citation detail and agent trace reads."""

from __future__ import annotations

from typing import Annotated

from app.api.deps import CurrentUserDep, DbSession, Pagination
from app.schemas.chat import (
    AgentRun,
    CitationDetail,
    DocumentCitationPage,
    SessionCreate,
    SessionDetail,
    SessionListResponse,
    SessionMessageListResponse,
    SessionSummary,
    SessionUpdate,
)
from app.services import chat_service
from fastapi import APIRouter, Query, Response, status

router = APIRouter()


@router.get("/sessions", response_model=SessionListResponse, tags=["sessions"])
def list_sessions(
    db: DbSession, user: CurrentUserDep, pagination: Pagination, keyword: str | None = None
) -> SessionListResponse:
    return chat_service.list_sessions(
        db, user_id=user.id, keyword=keyword, page=pagination.page, page_size=pagination.page_size
    )


@router.post(
    "/sessions",
    response_model=SessionSummary,
    status_code=status.HTTP_201_CREATED,
    tags=["sessions"],
)
def create_session(
    db: DbSession, user: CurrentUserDep, payload: SessionCreate | None = None
) -> SessionSummary:
    return chat_service.create_session(db, user_id=user.id, payload=payload or SessionCreate())


@router.get("/sessions/{session_id}", response_model=SessionDetail, tags=["sessions"])
def get_session(
    db: DbSession,
    user: CurrentUserDep,
    session_id: str,
    include_messages: bool = True,
    message_limit: int = Query(default=50, ge=1, le=200),
) -> SessionDetail:
    return chat_service.get_session_detail(
        db,
        user_id=user.id,
        session_id=session_id,
        include_messages=include_messages,
        message_limit=message_limit,
    )


@router.patch("/sessions/{session_id}", response_model=SessionSummary, tags=["sessions"])
def update_session(
    db: DbSession, user: CurrentUserDep, session_id: str, payload: SessionUpdate
) -> SessionSummary:
    return chat_service.update_session(
        db, user_id=user.id, session_id=session_id, title=payload.title
    )


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["sessions"])
def delete_session(db: DbSession, user: CurrentUserDep, session_id: str) -> Response:
    chat_service.delete_session(db, user_id=user.id, session_id=session_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/sessions/{session_id}/messages", response_model=SessionMessageListResponse, tags=["sessions"]
)
def list_messages(
    db: DbSession,
    user: CurrentUserDep,
    session_id: str,
    pagination: Pagination,
    order: Annotated[str, Query(pattern="^(asc|desc)$")] = "asc",
) -> SessionMessageListResponse:
    return chat_service.list_messages(
        db,
        user_id=user.id,
        session_id=session_id,
        order=order,
        page=pagination.page,
        page_size=pagination.page_size,
    )


citation_router = APIRouter(tags=["citations"])


@citation_router.get("/citations/{citation_id}", response_model=CitationDetail, tags=["citations"])
def get_citation(db: DbSession, user: CurrentUserDep, citation_id: str) -> CitationDetail:
    return chat_service.get_citation_detail(db, user_id=user.id, citation_id=citation_id)


@citation_router.get("/documents/{document_id}/citations", response_model=DocumentCitationPage)
def list_document_citations(
    db: DbSession,
    user: CurrentUserDep,
    document_id: str,
    pagination: Pagination,
    valid_only: bool = False,
) -> DocumentCitationPage:
    return chat_service.list_document_citations(
        db,
        user_id=user.id,
        document_id=document_id,
        valid_only=valid_only,
        page=pagination.page,
        page_size=pagination.page_size,
    )


@router.get("/agent/runs/{run_id}", response_model=AgentRun, tags=["agent"])
def get_agent_run(db: DbSession, user: CurrentUserDep, run_id: str) -> AgentRun:
    return chat_service.get_agent_run(db, user_id=user.id, run_id=run_id)
