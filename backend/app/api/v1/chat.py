"""Chat and SSE endpoints. Uses server-side user only and private generator scope."""

from __future__ import annotations

import threading
from typing import Any

from app.api.deps import CurrentUserDep, DbSession
from app.schemas.chat import ChatRequest, ChatResponse
from app.services import chat_service
from fastapi import APIRouter
from fastapi.responses import StreamingResponse

router = APIRouter(prefix="/chat", tags=["chat"])


def _client() -> Any | None:
    # Test boundary may override this dependency; the real gate is off unless
    # both environment authorization and a real key are explicitly present.
    paid = chat_service.paid_client_if_authorized_else_none()
    if paid is not None:
        return paid
    # Separate engineering-only gate: explicit loopback HTTP model stand-in,
    # never enabled by the paid/formal flags. All default runs still get None.
    return chat_service.local_standin_client_if_authorized_else_none()


@router.post("", response_model=ChatResponse, summary="智能问答（非流式，真实持久化）")
def chat(db: DbSession, user: CurrentUserDep, payload: ChatRequest) -> ChatResponse:
    """Returns complete persisted outcome, including honest failed/degraded states."""
    client = _client()
    _prepared, response = chat_service.run_chat(
        db,
        user_id=user.id,
        payload=payload,
        client=client,
    )
    return response


@router.post(
    "/stream",
    summary="智能问答（SSE：agent_start 首事件，done 终态）",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": "UTF-8 SSE stream",
            "content": {"text/event-stream": {"schema": {"type": "string"}}},
        },
        404: {"description": "会话不存在"},
        400: {"description": "参数校验失败"},
    },
)
def chat_stream(db: DbSession, user: CurrentUserDep, payload: ChatRequest) -> StreamingResponse:
    """Validate ownership before the response begins; do no work in the request session."""
    if payload.session_id:
        chat_service.get_session_detail(
            db, user_id=user.id, session_id=payload.session_id, include_messages=False
        )
    # Reject malformed/foreign/non-ready explicit-history scopes before the
    # StreamingResponse begins, so callers receive the normal JSON error body.
    chat_service.validate_chat_request_scope(db, user_id=user.id, payload=payload)
    client = _client()
    # In API tests get_db is overridden to a temporary engine while the global
    # factory is unset. Use the request session's bound factory for the private
    # streaming scope, never the production session.
    from sqlalchemy.orm import sessionmaker

    bind = db.get_bind()
    factory = sessionmaker(bind=bind, autoflush=False, autocommit=False, expire_on_commit=True)
    cancel_event = threading.Event()

    def stream_with_disconnect_signal():
        try:
            yield from chat_service.run_stream(
                factory,
                user_id=user.id,
                payload=payload,
                client=client,
                cancel_event=cancel_event,
            )
        finally:
            # Starlette closes the sync body iterator when the client cancels
            # or the request task is cancelled. The graph then stops before the
            # next tool/LLM call; an in-flight synchronous HTTP call can finish
            # (documented cooperative cancellation, no hard-kill claim).
            cancel_event.set()

    generator = stream_with_disconnect_signal()
    return StreamingResponse(
        generator,
        media_type="text/event-stream; charset=utf-8",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
