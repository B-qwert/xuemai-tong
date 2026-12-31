"""P0 persistent chat/sessions, citation APIs and SSE stream preparation.

SQLite owns sessions, messages, citations, runs and steps. User identity is
always supplied by the server-side dependency. A question is persisted before
generation; final status is set only after the run reaches a real terminal
state. No hidden reasoning is persisted or streamed. The optional real LLM
client must be explicitly supplied after a separate paid-verification gate.
"""

from __future__ import annotations

import json
import queue
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agent.production import AgentServices, AgentState
from app.core import constants as C
from app.core.budget import TaskBudget
from app.core.exceptions import AppError
from app.core.logging import get_logger
from app.models import (
    AgentRun,
    AgentStep,
    ChatMessage,
    ChatSession,
    Citation,
    Document,
    DocumentVersion,
)
from app.models.agent import AGENT_INTENTS
from app.rag.citation.service import citation_version_is_current, locate_source
from app.rag.retrieval.history_scope import (
    HistoryScope,
    HistoryScopeError,
    ensure_owned_scope_ids,
    resolve_history_scope,
)
from app.schemas.chat import AgentRun as AgentRunOut
from app.schemas.chat import AgentStep as AgentStepOut
from app.schemas.chat import ChatMessage as ChatMessageOut
from app.schemas.chat import (
    ChatRequest,
    ChatResponse,
    CitationDetail,
    CitationSummary,
    DocumentCitationItem,
    DocumentCitationPage,
    HistoryScopeEcho,
    RequestFiltersEcho,
    SessionCreate,
    SessionDetail,
    SessionListResponse,
    SessionMessageListResponse,
    SessionSummary,
)
from app.services import document_service
from app.services.knowledge_ports import list_document_status
from app.utils.ids import make_prefixed_id, new_uuid
from app.utils.time import utc_now_iso

logger = get_logger(__name__)
LIVE_CLIENTS = {"_allow_direct": True}


def _not_found(code: str, message: str) -> AppError:
    return AppError(message, code=code, http_status=404)


def normalized_title(value: str, *, fallback: str = "新会话") -> str:
    value = value.strip()
    if not value:
        return fallback
    return value[:200]


def _message_citations(session: Session, *, user_id: str, message_id: str) -> list[Citation]:
    return list(
        session.scalars(
            select(Citation)
            .join(ChatMessage, ChatMessage.id == Citation.message_id)
            .join(ChatSession, ChatSession.id == ChatMessage.session_id)
            .where(
                Citation.message_id == message_id,
                Citation.user_id == user_id,
                ChatSession.user_id == user_id,
            )
            .order_by(Citation.citation_index.asc())
        ).all()
    )


def _file_url(citation: Citation, *, valid: bool, available: bool) -> str | None:
    if not valid or not available or not citation.document_id or not citation.version_id:
        return None
    return f"/api/v1/documents/{citation.document_id}/versions/{citation.version_id}/file"


def _summary(session: Session, *, user_id: str, c: Citation) -> CitationSummary:
    locate_source_for_snapshot(c)
    available = bool(c.is_valid and _file_availability(session, user_id=user_id, c=c))
    loc = (
        locate_source(session, user_id=user_id, citation_id=c.id)
        if c.chunk_id and c.version_id and c.document_id
        else None
    )
    is_pdf = bool(c.page_no is not None or (loc is not None and loc.page_no is not None))
    if loc is not None and loc.is_valid:
        page_no = loc.page_no
        page_end = loc.page_end
        precision = loc.location_precision
        reason = loc.location_reason
        complete = loc.highlight_complete
    elif is_pdf:
        page_no = c.page_no
        page_end = None
        precision = "snapshot_only"
        reason = "citation_source_unavailable"
        complete = False
    else:
        page_no = None
        page_end = None
        precision = "not_applicable"
        reason = None
        complete = False
    return CitationSummary(
        citation_index=c.citation_index,
        citation_id=c.id,
        document_title=c.document_title,
        semester_name=c.semester_name,
        course_name=c.course_name,
        page_no=page_no,
        page_end=page_end,
        location_precision=precision,  # type: ignore[arg-type]
        location_reason=reason,
        highlight_complete=complete,
        section_path=c.section_path,
        quote=c.quote,
        relevance=c.relevance if c.relevance in {"high", "medium", "low"} else None,
        chunk_id=c.chunk_id,
        document_id=c.document_id,
        version_id=c.version_id,
        is_current=citation_version_is_current(
            session,
            user_id=user_id,
            document_id=c.document_id,
            version_id=c.version_id,
        ),
        is_valid=bool(c.is_valid),
        file_available=available,
        semantic_support="not_checked",
    )


def locate_source_for_snapshot(citation: Citation):
    """Availability from the current DB; never reads or exposes a filesystem path."""
    from app.rag.citation.service import SUPPORT_STATUS_NOT_CHECKED, SourceLocation

    return SourceLocation(
        chunk_id=citation.chunk_id or "",
        document_id=citation.document_id or "",
        version_id=citation.version_id or "",
        version_no=citation.version_no or 0,
        document_title=citation.document_title,
        semester_id=citation.semester_id or "",
        semester_name=citation.semester_name,
        course_id=citation.course_id or "",
        course_name=citation.course_name,
        page_no=citation.page_no,
        section_path=citation.section_path,
        quote=citation.quote,
        char_offset_start=citation.char_offset_start,
        char_offset_end=citation.char_offset_end,
        is_valid=bool(citation.is_valid),
        file_available=False,
        semantic_support=SUPPORT_STATUS_NOT_CHECKED,
    )


def _file_availability(session: Session, *, user_id: str, c: Citation) -> bool:
    if not c.document_id or not c.version_id:
        return False
    try:
        document_service.resolve_version_file(
            session, user_id=user_id, document_id=c.document_id, version_id=c.version_id
        )
        return True
    except Exception:
        return False


def citation_detail(
    session: Session, *, user_id: str, citation: Citation, include_file_check: bool = True
) -> CitationDetail:
    """Assemble the nested detail from authoritative rows plus safe snapshots."""
    document = version = semester = course = None
    doc_type = "other"
    if c_doc := c_document(session, user_id=user_id, c=citation):
        document, doc_type = c_doc
    if citation.version_id:
        version_row = session.scalar(
            select(DocumentVersion).where(
                DocumentVersion.id == citation.version_id,
                DocumentVersion.user_id == user_id,
                DocumentVersion.document_id == citation.document_id,
            )
        )
        if version_row is not None:
            version = {
                "id": version_row.id,
                "version_no": version_row.version_no,
                "file_ext": version_row.file_ext,
                "is_current": citation_version_is_current(
                    session,
                    user_id=user_id,
                    document_id=citation.document_id,
                    version_id=version_row.id,
                ),
            }
    if citation.semester_id or citation.course_id:
        from app.models import Course, Semester

        if citation.semester_id:
            s = session.scalar(
                select(Semester).where(
                    Semester.id == citation.semester_id, Semester.user_id == user_id
                )
            )
            if s is not None:
                semester = {"id": s.id, "name": s.name}
        if citation.course_id:
            co = session.scalar(
                select(Course).where(Course.id == citation.course_id, Course.user_id == user_id)
            )
            if co is not None:
                course = {"id": co.id, "name": co.name}
    # Stored is_valid is updated on document deletion. On read also require
    # currently available source so stale legacy snapshots aren't labeled live.
    is_valid = False
    loc = None
    if citation.chunk_id and citation.version_id and citation.document_id:
        loc = locate_source(session, user_id=user_id, citation_id=citation.id)
        is_valid = bool(citation.is_valid and loc is not None and loc.is_valid)
    available = bool(
        include_file_check and is_valid and _file_availability(session, user_id=user_id, c=citation)
    )
    is_pdf = bool(version is not None and version.get("file_ext") == "pdf")
    if loc is not None and loc.is_valid:
        page_no = loc.page_no
        page_end = loc.page_end
        precision = loc.location_precision
        reason = loc.location_reason
        complete = loc.highlight_complete
        segments = [
            {"page_no": segment.page_no, "text": segment.text} for segment in loc.highlight_segments
        ]
    elif is_pdf:
        page_no = citation.page_no
        page_end = None
        precision = "snapshot_only"
        reason = "citation_source_unavailable"
        complete = False
        segments = []
    else:
        page_no = None
        page_end = None
        precision = "not_applicable"
        reason = None
        complete = False
        segments = []
    return CitationDetail(
        id=citation.id,
        message_id=citation.message_id,
        citation_index=citation.citation_index,
        chunk_id=citation.chunk_id,
        document=(
            {"id": document.id, "title": document.title, "doc_type": doc_type}
            if document is not None
            else None
        ),
        version=version if version is not None else None,
        semester=semester,
        course=course,
        page_no=page_no,
        page_end=page_end,
        location_precision=precision,  # type: ignore[arg-type]
        location_reason=reason,
        highlight_complete=complete,
        highlight_segments=segments,
        section_path=citation.section_path,
        quote=citation.quote,
        char_offset_start=citation.char_offset_start,
        char_offset_end=citation.char_offset_end,
        relevance=citation.relevance if citation.relevance in {"high", "medium", "low"} else None,
        is_valid=is_valid,
        file_available=available,
        document_title=citation.document_title,
        file_url=_file_url(citation, valid=is_valid, available=available),
        semantic_support="not_checked",
        created_at=citation.created_at,
    )


def c_document(session: Session, *, user_id: str, c: Citation):
    if not c.document_id:
        return None
    document = session.scalar(
        select(Document).where(Document.id == c.document_id, Document.user_id == user_id)
    )
    return (document, document.doc_type) if document is not None else None


def message_out(session: Session, *, user_id: str, m: ChatMessage) -> ChatMessageOut:
    if m.role != "assistant":
        return ChatMessageOut(
            id=m.id,
            role=m.role,
            content=m.content,
            status=m.status,
            agent_run_id=m.agent_run_id,
            token_count=m.token_count,
            latency_ms=m.latency_ms,
            created_at=m.created_at,
        )
    citations = _message_citations(session, user_id=user_id, message_id=m.id)
    summary = [_summary(session, user_id=user_id, c=c) for c in citations]
    run = (
        session.scalar(
            select(AgentRun).where(AgentRun.id == m.agent_run_id, AgentRun.user_id == user_id)
        )
        if m.agent_run_id
        else None
    )
    plan = None
    if run is not None and run.plan_json:
        try:
            parsed = json.loads(run.plan_json)
            if isinstance(parsed, dict):
                plan = parsed
        except ValueError:
            plan = None
    # Persisted public trust results live in the new optional columns? No DB
    # schema change: private per-message metadata is kept under plan_json in
    # AgentRun; answer flags come from actual citations + status.
    trust = (plan or {}).get("trust") if isinstance(plan, dict) else None
    if isinstance(trust, dict):
        citation_status = trust.get("citation_status")
        evidence_supported = trust.get("evidence_supported")
        semantic_support = trust.get("semantic_support")
        invalid = trust.get("invalid_citations", [])
        degraded_reason = trust.get("degraded_reason")
    else:
        citation_status = (
            "valid"
            if citations and m.status == "completed"
            else ("none" if m.status == "completed" else None)
        )
        evidence_supported = (
            True
            if m.status == "completed" and citations
            else (False if m.status != "completed" else None)
        )
        semantic_support = "not_checked" if m.role == "assistant" else None
        invalid = []
        degraded_reason = (
            None
            if m.status == "completed"
            else ("insufficient_evidence" if m.status != "failed" else "failed")
        )
    return ChatMessageOut(
        id=m.id,
        role=m.role,
        content=m.content,
        status=m.status,
        agent_run_id=m.agent_run_id,
        token_count=m.token_count,
        latency_ms=m.latency_ms,
        created_at=m.created_at,
        citation_status=citation_status,
        semantic_support=semantic_support,
        evidence_supported=evidence_supported,
        invalid_citations=invalid,
        degraded_reason=degraded_reason,
        citations=summary,
    )


def session_summary(session: Session) -> SessionSummary:
    return SessionSummary(
        id=session.id,
        title=session.title,
        message_count=session.message_count,
        created_at=session.created_at,
        updated_at=session.updated_at,
    )


def _session_page(items: list[SessionSummary], total: int, page: int, page_size: int):
    return SessionListResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=(total + page_size - 1) // page_size,
    )


def list_sessions(
    session: Session, *, user_id: str, keyword: str | None, page: int, page_size: int
) -> SessionListResponse:
    query = select(ChatSession).where(ChatSession.user_id == user_id)
    count_stmt = select(func.count(ChatSession.id)).where(ChatSession.user_id == user_id)
    if keyword:
        escaped = keyword.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        predicate = ChatSession.title.like(f"%{escaped}%", escape="\\")
        query = query.where(predicate)
        count_stmt = count_stmt.where(predicate)
    total = int(session.scalar(count_stmt) or 0)
    rows = session.scalars(
        query.order_by(ChatSession.updated_at.desc(), ChatSession.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return _session_page([session_summary(row) for row in rows], total, page, page_size)


def create_session(session: Session, *, user_id: str, payload: SessionCreate) -> SessionSummary:
    row = ChatSession(id=new_uuid(), user_id=user_id, title=normalized_title(payload.title))
    session.add(row)
    session.flush()
    return session_summary(row)


def _owned_session(session: Session, *, user_id: str, session_id: str) -> ChatSession:
    row = session.scalar(
        select(ChatSession).where(ChatSession.id == session_id, ChatSession.user_id == user_id)
    )
    if row is None:
        raise _not_found(C.ERR_SESSION_NOT_FOUND, "会话不存在")
    return row


def get_session_detail(
    session: Session,
    *,
    user_id: str,
    session_id: str,
    include_messages: bool = True,
    message_limit: int = 50,
) -> SessionDetail:
    row = _owned_session(session, user_id=user_id, session_id=session_id)
    messages: list[ChatMessageOut] = []
    if include_messages:
        rows = session.scalars(
            select(ChatMessage)
            .where(ChatMessage.session_id == row.id)
            .order_by(ChatMessage.created_at.asc(), ChatMessage.id.asc())
            .limit(message_limit)
        ).all()
        messages = [message_out(session, user_id=user_id, m=m) for m in rows]
    return SessionDetail(**session_summary(row).model_dump(), messages=messages)


def update_session(
    session: Session, *, user_id: str, session_id: str, title: str
) -> SessionSummary:
    row = _owned_session(session, user_id=user_id, session_id=session_id)
    row.title = normalized_title(title)
    row.updated_at = utc_now_iso()
    session.flush()
    return session_summary(row)


def delete_session(session: Session, *, user_id: str, session_id: str) -> None:
    row = _owned_session(session, user_id=user_id, session_id=session_id)
    session.delete(row)
    session.flush()


def list_messages(
    session: Session, *, user_id: str, session_id: str, order: str, page: int, page_size: int
) -> SessionMessageListResponse:
    _owned_session(session, user_id=user_id, session_id=session_id)
    total = int(
        session.scalar(
            select(func.count(ChatMessage.id)).where(ChatMessage.session_id == session_id)
        )
        or 0
    )
    reversed_order = order == "desc"
    rows = session.scalars(
        select(ChatMessage)
        .where(ChatMessage.session_id == session_id)
        .order_by(
            ChatMessage.created_at.desc() if reversed_order else ChatMessage.created_at.asc(),
            ChatMessage.role.asc(),
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    items = [message_out(session, user_id=user_id, m=m) for m in rows]
    return SessionMessageListResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=(total + page_size - 1) // page_size,
    )


def get_citation_detail(session: Session, *, user_id: str, citation_id: str) -> CitationDetail:
    row = session.scalar(
        select(Citation)
        .join(ChatMessage, ChatMessage.id == Citation.message_id)
        .join(ChatSession, ChatSession.id == ChatMessage.session_id)
        .where(
            Citation.id == citation_id, Citation.user_id == user_id, ChatSession.user_id == user_id
        )
    )
    if row is None:
        raise _not_found(C.ERR_CITATION_NOT_FOUND, "引用不存在")
    return citation_detail(session, user_id=user_id, citation=row)


def list_document_citations(
    session: Session, *, user_id: str, document_id: str, valid_only: bool, page: int, page_size: int
) -> DocumentCitationPage:
    document = session.scalar(
        select(Document).where(Document.id == document_id, Document.user_id == user_id)
    )
    if document is None:
        raise _not_found(C.ERR_DOCUMENT_NOT_FOUND, "文档不存在")
    predicates = [
        Citation.user_id == user_id,
        Citation.document_id == document.id,
        ChatSession.user_id == user_id,
    ]
    if valid_only:
        predicates.append(Citation.is_valid == 1)
    base = (
        select(
            Citation.id,
            Citation.message_id,
            ChatMessage.session_id,
            Citation.citation_index,
            Citation.quote,
            Citation.page_no,
            Citation.is_valid,
            Citation.version_id,
            Citation.created_at,
        )
        .select_from(Citation)
        .join(ChatMessage, ChatMessage.id == Citation.message_id)
        .join(ChatSession, ChatSession.id == ChatMessage.session_id)
    )
    total = int(
        session.scalar(
            select(func.count(Citation.id))
            .select_from(Citation)
            .join(ChatMessage, ChatMessage.id == Citation.message_id)
            .join(ChatSession, ChatSession.id == ChatMessage.session_id)
            .where(*predicates)
        )
        or 0
    )
    rows = session.execute(
        base.where(*predicates)
        .order_by(Citation.created_at.desc(), Citation.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return DocumentCitationPage(
        items=[
            DocumentCitationItem(
                citation_id=r[0],
                message_id=r[1],
                session_id=r[2],
                citation_index=r[3],
                quote=r[4],
                page_no=r[5],
                is_valid=bool(r[6]),
                version_id=r[7],
                is_current=citation_version_is_current(
                    session,
                    user_id=user_id,
                    document_id=document.id,
                    version_id=r[7],
                ),
                created_at=r[8],
            )
            for r in rows
        ],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=(total + page_size - 1) // page_size,
    )


def _run_out(session: Session, run: AgentRun) -> AgentRunOut:
    steps = list(
        session.scalars(
            select(AgentStep)
            .where(AgentStep.run_id == run.id)
            .order_by(AgentStep.step_index.asc(), AgentStep.id.asc())
        ).all()
    )
    run_scope: HistoryScopeEcho | None = None
    requested_scope: HistoryScopeEcho | None = None
    requested_filters: RequestFiltersEcho | None = None
    retrieved_version_ids: list[str] | None = None
    if run.plan_json:
        try:
            stored_plan = json.loads(run.plan_json)
            if isinstance(stored_plan, dict):
                raw_scope = stored_plan.get("scope")
                raw_requested_scope = stored_plan.get("requested_scope")
                raw_filters = stored_plan.get("requested_filters")
                raw_retrieved = stored_plan.get("retrieved_version_ids")
                if isinstance(raw_scope, dict):
                    run_scope = HistoryScopeEcho.model_validate(raw_scope)
                if isinstance(raw_requested_scope, dict):
                    requested_scope = HistoryScopeEcho.model_validate(raw_requested_scope)
                if isinstance(raw_filters, dict):
                    requested_filters = RequestFiltersEcho.model_validate(raw_filters)
                if isinstance(raw_retrieved, list) and all(
                    isinstance(item, str) for item in raw_retrieved
                ):
                    retrieved_version_ids = list(dict.fromkeys(raw_retrieved))
        except ValueError:
            run_scope = requested_scope = requested_filters = retrieved_version_ids = None
    return AgentRunOut(
        id=run.id,
        session_id=run.session_id,
        user_message_id=run.user_message_id,
        assistant_message_id=run.assistant_message_id,
        intent=run.intent if run.intent in AGENT_INTENTS else None,  # type: ignore[arg-type]
        status=run.status,
        tool_call_count=run.tool_call_count,
        retry_count=run.retry_count,
        llm_call_count=run.llm_call_count,
        total_tokens=run.total_tokens,
        total_latency_ms=run.total_latency_ms,
        degraded_reason=run.degraded_reason,
        created_at=run.created_at,
        finished_at=run.finished_at,
        scope=run_scope,
        requested_scope=requested_scope,
        requested_filters=requested_filters,
        retrieved_version_ids=retrieved_version_ids,
        steps=[
            AgentStepOut(
                step_index=s.step_index,
                step_type=s.step_type,
                node_name=s.node_name,
                node_label=s.node_name,
                tool_name=s.tool_name,
                tool_label=s.tool_name,
                input_json=_safe_json_object(s.input_json),
                output_summary=s.output_summary,
                status=s.status,
                latency_ms=s.latency_ms,
                prompt_tokens=s.prompt_tokens,
                completion_tokens=s.completion_tokens,
                summary=s.output_summary,
                error_message=s.error_message,
            )
            for s in steps
        ],
    )


def _safe_json_object(raw: str | None) -> dict[str, object] | None:
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else None
    except ValueError:
        return None


def _run_degraded_reason(state: AgentState, *, status: str, decision: str | None) -> str | None:
    """Map safe failure/citation details into the existing AgentRun DB CHECK set."""
    reason = (state.get("degraded_reason") or "").lower()
    failure_map = {
        "agent_tool_failed": "tool_failed",
        "agent_tool_invalid": "tool_failed",
        "tool_partial_failure": "tool_failed",
        "tool_budget_exceeded": "tool_budget_exceeded",
        "budget_exceeded": "budget_exceeded",
        "task_timeout": "timeout",
        "llm_timeout": "llm_timeout",
        "llm_unavailable": "llm_unavailable",
        "no_api_key": "no_api_key",
    }
    if reason in failure_map:
        return failure_map[reason]
    if reason in {
        "empty_model_answer",
        "invalid_model_response",
        "empty_response",
        "invalid_response",
    }:
        return "llm_unavailable"
    if status == "failed":
        return "llm_unavailable"
    if status == "no_evidence":
        return "insufficient_evidence"
    if status == "degraded" and decision:
        # No dedicated citation fallback reason in existing SQLite enum; the
        # detailed fallback string remains in messages / done / run.plan_json.
        return "none"
    return None if status == "completed" else "llm_unavailable"


def get_agent_run(session: Session, *, user_id: str, run_id: str) -> AgentRunOut:
    run = session.scalar(select(AgentRun).where(AgentRun.id == run_id, AgentRun.user_id == user_id))
    if run is None:
        raise _not_found(C.ERR_RUN_NOT_FOUND, "执行记录不存在")
    return _run_out(session, run)


@dataclass
class PreparedRun:
    session_id: str
    run_id: str
    user_message_id: str
    assistant_message_id: str
    request_question: str
    history: list[dict[str, str]]
    scope: HistoryScope
    requested_scope: HistoryScope
    requested_filters: RequestFiltersEcho


def prepare_run(session: Session, *, user_id: str, payload: ChatRequest) -> PreparedRun:
    """Create or verify owned session and persist user/assistant placeholders."""
    history_scope = validate_chat_request_scope(session, user_id=user_id, payload=payload)
    requested_filters = RequestFiltersEcho(
        semester_ids=list(payload.semester_ids or []),
        course_ids=list(payload.course_ids or []),
        doc_types=[item.value for item in (payload.doc_types or [])],
    )
    if payload.session_id:
        chat_session = _owned_session(session, user_id=user_id, session_id=payload.session_id)
    else:
        chat_session = ChatSession(
            id=new_uuid(),
            user_id=user_id,
            title=normalized_title(payload.question, fallback="新会话"),
        )
        session.add(chat_session)
        session.flush()
    if chat_session.title == "新会话" and chat_session.message_count == 0:
        chat_session.title = normalized_title(payload.question)
    existing = session.scalars(
        select(ChatMessage)
        .where(ChatMessage.session_id == chat_session.id)
        .order_by(ChatMessage.created_at.asc())
    ).all()
    history = [
        {"role": m.role, "content": m.content[:1500]}
        for m in existing[-6:]
        if m.role in {"user", "assistant"}
    ]
    now = utc_now_iso()
    # Same-second user/assistant placeholders need deterministic chronological
    # ordering (created_at is second-resolution); use an explicit microsecond
    # suffix and ULID-assigned user id prefix below for persisted list ordering.
    user_id_msg = new_uuid()
    assistant_id_msg = new_uuid()
    run_id = make_prefixed_id("run")
    user_msg = ChatMessage(
        id=user_id_msg,
        session_id=chat_session.id,
        role="user",
        content=payload.question,
        status="completed",
        created_at=now[:-1] + ".000001Z",
    )
    assistant_msg = ChatMessage(
        id=assistant_id_msg,
        session_id=chat_session.id,
        role="assistant",
        content="",
        status="streaming",
        agent_run_id=run_id,
        created_at=now[:-1] + ".000002Z",
    )
    run = AgentRun(
        id=run_id,
        user_id=user_id,
        session_id=chat_session.id,
        user_message_id=None,
        assistant_message_id=None,
        status="running",
        plan_json=json.dumps(
            {
                "plan": [],
                "trust": {},
                "scope": history_scope.echo(),
                "requested_scope": history_scope.echo(),
                "requested_filters": requested_filters.model_dump(mode="json"),
                "retrieved_version_ids": [],
            },
            ensure_ascii=False,
        ),
    )
    # Assistant references AgentRun via FK; insert run first, then assistant,
    # then update the circular links in the same transaction.
    session.add(run)
    session.flush()
    session.add_all([user_msg, assistant_msg])
    session.flush()
    run.user_message_id = user_id_msg
    run.assistant_message_id = assistant_id_msg
    session.flush()
    chat_session.message_count += 2
    chat_session.updated_at = now
    session.flush()
    return PreparedRun(
        session_id=chat_session.id,
        run_id=run_id,
        user_message_id=user_id_msg,
        assistant_message_id=assistant_id_msg,
        request_question=payload.question,
        history=history,
        scope=history_scope,
        requested_scope=history_scope,
        requested_filters=requested_filters,
    )


def _scope_validate_ids(
    session: Session, *, user_id: str, ids: list[str] | None, model: Any
) -> None:
    try:
        ensure_owned_scope_ids(session, user_id=user_id, ids=ids, model=model)
    except HistoryScopeError as exc:
        raise AppError(
            exc.message,
            code=exc.code,
            http_status=exc.http_status,
            details={
                "field": "semester_ids"
                if model is not None and model.__name__ == "Semester"
                else "course_ids",
                "reason": exc.reason,
                "reason_code": exc.reason,
            },
        ) from exc


def validate_chat_request_scope(
    session: Session, *, user_id: str, payload: ChatRequest
) -> HistoryScope:
    """Validate request scope before persisting any placeholder/message."""
    from app.models import Course, Semester

    _scope_validate_ids(session, user_id=user_id, ids=payload.semester_ids, model=Semester)
    _scope_validate_ids(session, user_id=user_id, ids=payload.course_ids, model=Course)
    try:
        return resolve_history_scope(
            session,
            user_id=user_id,
            include_history=payload.include_history,
            version_ids=payload.version_ids,
            semester_ids=payload.semester_ids,
            course_ids=payload.course_ids,
            doc_types=[item.value for item in payload.doc_types] if payload.doc_types else None,
            verify_index=True,
        )
    except HistoryScopeError as exc:
        raise AppError(
            exc.message,
            code=exc.code,
            http_status=exc.http_status,
            details={
                "field": "version_ids",
                "reason": exc.reason,
                "reason_code": exc.reason,
            },
        ) from exc


def _execute(
    session: Session,
    *,
    user_id: str,
    payload: ChatRequest,
    prepared: PreparedRun,
    client: Any | None = None,
    batch_budget: Any | None = None,
    on_event: Any | None = None,
    cancel_event: Any | None = None,
) -> tuple[AgentServices, AgentState, TaskBudget, AgentRun, ChatMessage]:
    from app.models import Course, Semester

    _scope_validate_ids(session, user_id=user_id, ids=payload.semester_ids, model=Semester)
    _scope_validate_ids(session, user_id=user_id, ids=payload.course_ids, model=Course)
    services = AgentServices(
        db=session,
        user_id=user_id,
        semester_ids=list(payload.semester_ids or []),
        course_ids=list(payload.course_ids or []),
        doc_types=[d.value for d in payload.doc_types] if payload.doc_types else [],
        include_history=prepared.scope.include_history,
        version_ids=list(prepared.scope.version_ids),
        documents=[
            {
                "title": d.title,
                "searchable": d.searchable,
                "version_status": d.version_status,
            }
            for d in list_document_status(session, user_id=user_id)
        ],
        history=[*prepared.history, {"role": "user", "content": payload.question}],
    )
    budget = TaskBudget(
        max_llm_calls=C_settings_agent("AGENT_MAX_LLM_CALLS", 3),
        max_tool_calls=C_settings_agent("AGENT_MAX_TOOL_CALLS", 6),
        max_retries=C_settings_agent("AGENT_MAX_RETRIES", 1),
        max_seconds=float(C_settings_agent("AGENT_TOTAL_TIMEOUT", 90)),
    )
    # Without an explicitly gated client the Agent fails honestly; tests inject
    # a controlled DeepSeekClient with MockTransport or a labelled test double.
    from app.agent.production import ProductionAgent as Agent

    agent = Agent(services, budget, client=client, batch_budget=batch_budget)
    state = agent.run(on_event=on_event, cancel_event=cancel_event)
    # End the old read snapshot before final source/citation checks. A separate
    # session may have soft/hard-deleted the source during the model call.
    session.rollback()
    run = session.get(AgentRun, prepared.run_id)
    assistant = session.get(ChatMessage, prepared.assistant_message_id)
    assert run is not None and assistant is not None
    outcome = final_state_outcome(state)
    source_by_label = {s["evidence_id"]: s for s in services.sources}
    valid_indices = list(outcome["valid_indices"])
    # Pin citation_index to the original marker. create_citation_at_index
    # handles each cited position so gaps (e.g. only [2]) never renumber to [1].
    from app.rag.citation.service import create_citation_at_index

    created: list[Citation] = []
    source_stale = False
    for index in valid_indices:
        evidence = source_by_label.get(f"E{index}")
        if evidence is None:
            source_stale = True
            continue
        citation_evidence = {
            **evidence,
            "_r2_question": payload.question,
            "_r2_answer": outcome["answer"],
        }
        citation = create_citation_at_index(
            session,
            user_id=user_id,
            message=assistant,
            evidence=citation_evidence,
            index=index,
        )
        if citation is None:
            source_stale = True
        else:
            created.append(citation)
    if source_stale:
        # A source was deleted/retired between retrieval/generation and
        # snapshot persistence. Do not show markers without persisted citations
        # and never keep a completed status for this answer.
        for citation in created:
            session.delete(citation)
        state["status"] = "degraded"
        state["final_answer"] = "当前资料在回答生成后发生变化，未能保存可核验的引用。请重新提问。"
        state["citations"] = []
        state["invalid_citations"] = list(valid_indices)
        state["citation_status"] = "invalid"
        state["evidence_supported"] = False
        state["degraded_reason"] = "citation_source_invalidated"
        state["error_code"] = None
        outcome = final_state_outcome(state)
    assistant.content = outcome["answer"]
    assistant.status = outcome["message_status"]
    assistant.token_count = state.get("total_tokens", 0)
    assistant.latency_ms = state.get("latency_ms")
    run.status = outcome["run_status"]
    run.intent = state.get("intent") or None
    run.total_tokens = state.get("total_tokens", 0)
    run.total_latency_ms = state.get("latency_ms")
    run.llm_call_count = state.get("llm_call_count", budget.llm.used)
    run.tool_call_count = state.get("tool_call_count", budget.tool.used)
    run.retry_count = state.get("retry_count", budget.retry.used)
    run.finished_at = utc_now_iso()
    session.flush()
    run.plan_json = json.dumps(
        {
            "scope": prepared.scope.echo(),
            "requested_scope": prepared.requested_scope.echo(),
            "requested_filters": prepared.requested_filters.model_dump(mode="json"),
            "retrieved_version_ids": list(dict.fromkeys(state.get("retrieved_version_ids") or [])),
            "plan": state.get("plan", [])
            or (
                (
                    state.get("trace_events")
                    and next(
                        (
                            e["data"].get("plan", [])
                            for e in state["trace_events"]
                            if e["type"] == "plan_ready"
                        ),
                        [],
                    )
                )
                or []
            ),
            "trust": {
                "citation_status": outcome["citation_status"],
                "evidence_supported": outcome["evidence_supported"],
                "semantic_support": "not_checked",
                "invalid_citations": outcome["invalid_citations"],
                "degraded_reason": outcome["degraded_reason"],
                "error_code": outcome["error_code"],
                "error_message": outcome["error_message"],
                "tool_failures": list(state.get("tool_failures", [])),
            },
            "diagnostics": list(state.get("diagnostics") or []),
        },
        ensure_ascii=False,
    )
    _persist_steps(session, run=run, state=state)
    run.degraded_reason = _run_degraded_reason(
        state, status=outcome["message_status"], decision=outcome.get("degraded_reason")
    )
    session.flush()
    return services, state, budget, run, assistant


def C_settings_agent(name: str, default: int) -> int:
    from app.core.config import settings

    return int(getattr(settings, name, default))


def final_state_outcome(state: AgentState) -> dict[str, Any]:
    status = state.get("status", "failed")
    if status == "completed":
        message_status, run_status, done_status = "completed", "succeeded", "succeeded"
    elif status == "failed":
        message_status, run_status, done_status = "failed", "failed", "failed"
    else:
        message_status, run_status, done_status = "degraded", "degraded", "degraded"
    answer = state.get("final_answer", "")
    if status != "completed" and not answer:
        answer = (
            "当前未能完成 AI 回答，未生成可信答案。请稍后重试。"
            if status == "failed"
            else "当前资料不足以回答。"
        )
    return {
        "answer": answer,
        "message_status": message_status,
        "run_status": run_status,
        "done_status": done_status,
        "degraded_reason": state.get("degraded_reason")
        or ("llm_unavailable" if status == "failed" else None),
        "citation_status": state.get("citation_status", "none"),
        "evidence_supported": bool(state.get("evidence_supported", False)),
        "valid_indices": list(state.get("citations", [])),
        "invalid_indices": list(state.get("invalid_citations", [])),
        "invalid_citations": [f"E{i}" for i in state.get("invalid_citations", [])],
        "error_code": state.get("error_code"),
        "error_message": state.get("error_message"),
        "error_recoverable": bool(state.get("error_recoverable", False)),
    }


_TOOL_LABELS = {
    "search_knowledge": "知识检索",
    "trace_knowledge": "跨学期追溯",
    "locate_source": "来源定位",
}


def _persist_steps(session: Session, *, run: AgentRun, state: AgentState) -> None:
    events = state.get("trace_events", [])
    calls: list[dict[str, Any]] = []
    for event in events:
        if event["type"] == "plan_ready":
            plan = event["data"].get("plan", [])
            calls.append(
                {
                    "kind": "plan",
                    "tool": None,
                    "summary": "已制定公开执行计划",
                    "input": {"intent": event["data"].get("intent"), "plan": plan[:3]},
                    "status": "succeeded",
                    "latency_ms": None,
                }
            )
        elif event["type"] == "tool_result":
            d = event["data"]
            step_input = {"tool": d.get("tool", ""), "step": d.get("step", 1)}
            error_message = None
            if not d.get("ok"):
                step_input.update(
                    {
                        "error_code": d.get("error_code"),
                        "error_category": d.get("error_category"),
                        "error_class": d.get("error_class"),
                        "reason_code": d.get("reason_code"),
                    }
                )
                error_message = d.get("safe_summary") or d.get("summary") or "资料工具执行失败。"
            calls.append(
                {
                    "kind": "tool",
                    "tool": d.get("tool", ""),
                    "summary": d.get("summary", "")[:500],
                    "input": step_input,
                    "status": "succeeded" if d.get("ok") else "failed",
                    "latency_ms": d.get("latency_ms"),
                    "error_message": error_message,
                }
            )
    if not calls:
        calls.append(
            {
                "kind": "plan",
                "tool": None,
                "summary": "已返回安全失败或降级结果",
                "input": {"tool": state.get("selected_tool") or None},
                "status": "failed",
                "latency_ms": None,
            }
        )
    for i, call in enumerate(calls[:12]):
        session.add(
            AgentStep(
                id=new_uuid(),
                run_id=run.id,
                step_index=i,
                step_type="tool" if call["kind"] == "tool" else "node",
                node_name="plan" if call["kind"] == "plan" else None,
                tool_name=call["tool"] or None,
                input_json=json.dumps(call["input"], ensure_ascii=False),
                output_summary=call["summary"],
                status=call["status"],
                latency_ms=call["latency_ms"],
                error_message=call.get("error_message"),
            )
        )


def run_chat(
    session: Session,
    *,
    user_id: str,
    payload: ChatRequest,
    client: Any | None = None,
    batch_budget: Any | None = None,
) -> tuple[PreparedRun, ChatResponse]:
    prepared = prepare_run(session, user_id=user_id, payload=payload)
    # Commit placeholder/history to survive the external LLM call.
    from app.core.database import _run_after_commit_cleanup

    session.commit()
    _run_after_commit_cleanup(session)
    try:
        _services, _state, _budget, run, assistant = _execute(
            session,
            user_id=user_id,
            payload=payload,
            prepared=prepared,
            client=client,
            batch_budget=batch_budget,
        )
        session.commit()
        _run_after_commit_cleanup(session)
    except Exception:
        session.rollback()
        with session.begin():
            run_row = session.get(AgentRun, prepared.run_id)
            msg_row = session.get(ChatMessage, prepared.assistant_message_id)
            if run_row is not None:
                run_row.status = "failed"
                run_row.degraded_reason = "llm_unavailable"
                run_row.finished_at = utc_now_iso()
            if msg_row is not None:
                msg_row.status = "failed"
                msg_row.content = "当前未能完成处理，未生成可信回答。"
        raise
    session.expire_all()
    user_msg = session.get(ChatMessage, prepared.user_message_id)
    assistant = session.get(ChatMessage, prepared.assistant_message_id)
    run = session.get(AgentRun, prepared.run_id)
    assert user_msg is not None and assistant is not None and run is not None
    return prepared, ChatResponse(
        run_id=run.id,
        session_id=prepared.session_id,
        user_message=message_out(session, user_id=user_id, m=user_msg),
        assistant_message=message_out(session, user_id=user_id, m=assistant),
        citations=[
            citation_detail(session, user_id=user_id, citation=c)
            for c in _message_citations(session, user_id=user_id, message_id=assistant.id)
        ],
        agent_run=_run_out(session, run),
        steps=_run_out(session, run).steps,
        scope=HistoryScopeEcho.model_validate(prepared.scope.echo()),
    )


def sse_encode(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _stream_event_sse(event: dict[str, Any]) -> str | None:
    """Translate one live public agent event; no replay after completion."""
    kind = event.get("type")
    data = event.get("data", {})
    if not isinstance(data, dict):
        return None
    if kind == "plan_ready":
        return sse_encode(
            "plan_ready",
            {"intent": data.get("intent", "search"), "plan": data.get("plan", [])},
        )
    if kind == "tool_start":
        return sse_encode(
            "tool_start",
            {
                "step": data.get("step", 1),
                "tool": data.get("tool", ""),
                "args_summary": data.get("args_summary", ""),
            },
        )
    if kind == "tool_result":
        return sse_encode(
            "tool_result",
            {
                "step": data.get("step", 1),
                "tool": data.get("tool", ""),
                "ok": bool(data.get("ok")),
                "summary": data.get("summary", ""),
                "latency_ms": data.get("latency_ms", 0),
                "count": data.get("count", 0),
            },
        )
    if kind == "retrieval_result":
        return sse_encode("retrieval_result", data)
    if kind == "graph_update":
        return sse_encode(
            "graph_update",
            {
                "highlight_ids": data.get("highlight_ids", []),
                "mode": data.get("mode", "highlight"),
            },
        )
    return None


def run_stream(
    session_factory: Any,
    *,
    user_id: str,
    payload: ChatRequest,
    client: Any | None = None,
    batch_budget: Any | None = None,
    is_disconnected: Any | None = None,
    cancel_event: Any | None = None,
) -> Iterator[str]:
    """Yield bounded public SSE events and persist real terminal state.

    The graph runs in a worker thread with its own session. Public plan/tool
    events are forwarded through a queue at the moment the node emits them.
    Final answer text remains buffered until whole-answer citation validation
    and durable persistence. A sync ``is_disconnected`` callback, or generator
    close via ``cancel_event``, cooperatively stops *new* tools/LLM attempts;
    an in-flight synchronous HTTP call cannot be hard-cancelled.
    """

    with session_factory() as session:
        prepared = prepare_run(session, user_id=user_id, payload=payload)
        session.commit()
        from app.core.database import _run_after_commit_cleanup

        _run_after_commit_cleanup(session)
        session_id = prepared.session_id
        run_id = prepared.run_id
    yield sse_encode(
        "agent_start",
        {
            "run_id": run_id,
            "session_id": session_id,
            "user_message_id": prepared.user_message_id,
            "degraded_mode": False,
            "scope": prepared.scope.echo(),
        },
    )
    stop = cancel_event if cancel_event is not None else threading.Event()
    events_queue: queue.Queue[tuple[str, Any]] = queue.Queue()
    result_box: dict[str, Any] = {}

    def worker() -> None:
        with session_factory() as work_session:
            try:
                value = _execute(
                    work_session,
                    user_id=user_id,
                    payload=payload,
                    prepared=prepared,
                    client=client,
                    batch_budget=batch_budget,
                    on_event=lambda event: events_queue.put(("event", event)),
                    cancel_event=stop,
                )
                work_session.commit()
                _run_after_commit_cleanup(work_session)
                result_box["value"] = value
            except Exception as exc:
                work_session.rollback()
                result_box["error"] = exc
            finally:
                events_queue.put(("done", None))

    threading.Thread(target=worker, name=f"chat-run-{run_id}", daemon=True).start()
    worker_finished = False
    try:
        while True:
            if not stop.is_set() and is_disconnected is not None:
                try:
                    if is_disconnected():
                        stop.set()
                        break
                except Exception:
                    pass
            try:
                kind, value = events_queue.get(timeout=0.05)
            except queue.Empty:
                if stop.is_set():
                    break
                continue
            if kind == "done":
                worker_finished = True
                break
            text = _stream_event_sse(value)
            if text is not None:
                yield text
    finally:
        if not worker_finished:
            stop.set()
    if not worker_finished:
        # Client disconnected; the worker will stop before its next tool/LLM
        # attempt and persist its honest terminal state. No further SSE yields.
        return
    if "error" in result_box:
        logger.warning("chat execution failed run=%s", run_id)
        with session_factory() as err_session:
            run_row = err_session.get(AgentRun, run_id)
            msg = err_session.get(ChatMessage, prepared.assistant_message_id)
            if run_row is not None:
                run_row.status = "failed"
                run_row.degraded_reason = "llm_unavailable"
                run_row.finished_at = utc_now_iso()
            if msg is not None:
                msg.status = "failed"
                msg.content = "当前未能完成处理，未生成可信回答。"
            err_session.commit()
            _run_after_commit_cleanup(err_session)
        yield sse_encode(
            "error",
            {
                "code": C.ERR_INTERNAL,
                "message": "问答处理失败，未生成可信回答。",
                "recoverable": False,
            },
        )
        yield sse_encode(
            "done",
            {
                "run_id": run_id,
                "message_id": prepared.assistant_message_id,
                "status": "failed",
                "total_latency_ms": 0,
                "total_tokens": 0,
                "tool_call_count": 0,
                "degraded": True,
                "degraded_reason": "llm_unavailable",
                "citation_status": "none",
                "evidence_supported": False,
                "semantic_support": "not_checked",
                "invalid_citations": [],
                "scope": prepared.scope.echo(),
            },
        )
        return
    _services, state, _budget, _run, _assistant = result_box["value"]
    outcome = final_state_outcome(state)
    if is_disconnected is not None:
        try:
            if is_disconnected():
                stop.set()
                return
        except Exception:
            pass
    if outcome["done_status"] == "failed":
        yield sse_encode(
            "error",
            {
                "code": outcome["error_code"] or C.ERR_LLM_UNAVAILABLE,
                "message": outcome["error_message"] or "当前未能完成 AI 回答，未生成可信回答。",
                "recoverable": outcome["error_recoverable"],
            },
        )
    with session_factory() as out_session:
        for c in _message_citations(
            out_session, user_id=user_id, message_id=prepared.assistant_message_id
        ):
            yield sse_encode("citation", _summary(out_session, user_id=user_id, c=c).model_dump())
        if outcome["answer"]:
            # Safe-buffer decision: the answer has already passed whole-answer
            # citation validation/persistence. Deltas are finalized chunks, not
            # raw token stream and never provisional/unverified citation text.
            answer = outcome["answer"]
            for offset in range(0, len(answer), 24):
                yield sse_encode("answer_delta", {"delta": answer[offset : offset + 24]})
        done = _run_out(out_session, out_session.get(AgentRun, run_id))
        yield sse_encode(
            "done",
            {
                "run_id": run_id,
                "message_id": prepared.assistant_message_id,
                "status": outcome["done_status"],
                "total_latency_ms": done.total_latency_ms or 0,
                "total_tokens": done.total_tokens,
                "tool_call_count": done.tool_call_count,
                "degraded": outcome["done_status"] != "succeeded",
                "degraded_reason": outcome["degraded_reason"],
                "citation_status": outcome["citation_status"],
                "evidence_supported": outcome["evidence_supported"],
                "semantic_support": "not_checked",
                "invalid_citations": outcome["invalid_citations"],
                "scope": prepared.scope.echo(),
            },
        )


def paid_client_if_authorized_else_none() -> Any | None:
    """Return None unless the explicit paid gate AND a real key are present.

    This gate has not been enabled during validation in this round. The
    persistent SQLite batch budget covers restarts and processes; an optional
    XUEMAI_PAID_BUDGET_DB lets operators isolate a batch.
    """
    import os
    from pathlib import Path

    from app.core.budget_store import SqliteBatchBudget
    from app.core.config import settings
    from app.llm.deepseek_client import DeepSeekClient

    if os.environ.get("XUEMAI_ALLOW_PAID_VERIFICATION") != "1" or not settings.has_deepseek_key:
        return None
    try:
        max_calls = int(os.environ.get("XUEMAI_MAX_PAID_CALLS", "20"))
    except ValueError:
        return None
    if not 1 <= max_calls <= 20:
        # Fail closed on an invalid ceiling; never silently raise authorization.
        return None
    state_file = Path(
        os.environ.get(
            "XUEMAI_PAID_BUDGET_DB",
            str(settings.LOG_DIR.parent / "data" / ".stage07-leader-round2-paid-budget.sqlite3"),
        )
    )
    batch = SqliteBatchBudget(
        batch_id=os.environ.get("XUEMAI_PAID_BATCH_ID", "stage-07-leader-round2"),
        max_calls=max_calls,
        state_file=state_file,
    )
    # No TaskBudget here: the Agent reserves its own TaskBudget once and passes
    # a forwarding view to this client, while this persistent batch reserves
    # globally before every actual HTTP request (failures are included).
    return DeepSeekClient(budget=None, batch_budget=batch)


def local_standin_client_if_authorized_else_none() -> Any | None:
    """Engineering-only loopback client for the controlled HTTP model stand-in.

    This is deliberately *not* a paid-mode authorization. It cannot be used
    together with the paid/formal flags and only accepts a plain-HTTP loopback
    model base URL. The separate SQLite batch budget has its own state file and
    is consumed before every HTTP attempt like the real client.
    """
    import os
    from pathlib import Path
    from urllib.parse import urlsplit

    from app.core.budget_store import SqliteBatchBudget
    from app.core.config import settings
    from app.llm.deepseek_client import DeepSeekClient

    if os.environ.get("XUEMAI_ALLOW_LOCAL_STANDIN") != "1":
        return None
    if (
        os.environ.get("XUEMAI_ALLOW_PAID_VERIFICATION") == "1"
        or os.environ.get("XUEMAI_ALLOW_FORMAL_EXPERIMENT") == "1"
    ):
        return None
    if not settings.has_deepseek_key:
        return None
    parsed = urlsplit(settings.DEEPSEEK_BASE_URL)
    if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "::1", "localhost"}:
        return None
    try:
        max_calls = int(os.environ.get("XUEMAI_LOCAL_STANDIN_MAX_CALLS", "40"))
    except ValueError:
        return None
    if not 1 <= max_calls <= 200:
        return None
    state_file = Path(
        os.environ.get(
            "XUEMAI_LOCAL_STANDIN_BUDGET_DB",
            str(settings.LOG_DIR.parent / "data" / "stage08-local-standin-budget.sqlite3"),
        )
    )
    batch = SqliteBatchBudget(
        batch_id=os.environ.get("XUEMAI_LOCAL_STANDIN_BATCH_ID", "stage08-local-standin"),
        max_calls=max_calls,
        state_file=state_file,
    )
    return DeepSeekClient(budget=None, batch_budget=batch)


__all__ = [
    "PreparedRun",
    "citation_detail",
    "create_session",
    "delete_session",
    "get_agent_run",
    "get_citation_detail",
    "get_session_detail",
    "list_document_citations",
    "list_messages",
    "list_sessions",
    "local_standin_client_if_authorized_else_none",
    "message_out",
    "prepare_run",
    "run_chat",
    "run_stream",
    "sse_encode",
    "update_session",
]
