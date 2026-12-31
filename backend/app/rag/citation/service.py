"""Backend-owned citation snapshots and explicit source locating.

Citation indices are assigned by the backend from recalled, authorized child
evidence. The LLM can only name an index from that bounded evidence set. We
retain stage-five citation-status/degradation semantics, and store the
immutable snapshots in SQLite. ``semantic_support`` is always ``not_checked``:
valid source identity is not semantic fact checking.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.minimal_agent import (
    CITATION_STATUS_INVALID,
    CITATION_STATUS_MIXED,
    CITATION_STATUS_NONE,
    CITATION_STATUS_VALID,
    SUPPORT_STATUS_NOT_CHECKED,
    classify_citation_status,
    decide_answer_trust,
)
from app.core import constants as C
from app.models import (
    ChatMessage,
    ChatSession,
    Chunk,
    Citation,
    Course,
    Document,
    DocumentVersion,
    Semester,
)
from app.rag.citation.pdf_location import (
    PDF_LOCATION_NOT_APPLICABLE,
    PdfHighlightSegment,
    locate_pdf_quote,
    resolve_pdf_path,
    select_pdf_quote,
    snapshot_location,
)
from app.services import document_service
from app.utils.ids import make_prefixed_id

MAX_QUOTE_LENGTH = 500
_CITATION_MARK = re.compile(r"\[(\d+)\]")


def _relevance(value: object) -> str | None:
    return value if value in {"high", "medium", "low"} else None


def _select_quote_and_location(
    *,
    content: str,
    file_ext: str,
    source_path: Any | None,
    page_start: int | None,
    page_end: int | None,
    question: str | None,
    answer: str | None,
) -> tuple[str, int, int, int | None]:
    """Return a verbatim quote, child-local offsets, and a truthful PDF page."""
    if file_ext != "pdf":
        quote = content[:MAX_QUOTE_LENGTH]
        return quote, 0, len(quote), None
    quote = select_pdf_quote(
        content,
        query=question,
        answer=answer,
        max_chars=MAX_QUOTE_LENGTH,
    )
    start = content.find(quote) if quote else -1
    if start < 0:
        quote = content[:MAX_QUOTE_LENGTH]
        start = 0
    end = start + len(quote)
    if source_path is not None:
        loc = locate_pdf_quote(
            source_path,
            quote,
            scope_page_start=page_start,
            scope_page_end=page_end,
        )
    else:
        loc = snapshot_location(page_start, reason="source_unavailable_at_capture")
    page_no = loc.page_no if loc.page_no is not None else page_start
    return quote, start, end, page_no


def normalize_citation_markers(
    answer: str, evidence: list[dict[str, Any]]
) -> tuple[str, list[int], list[int]]:
    """Map only real evidence indices, and retain invalid marker diagnostics.

    We normalize arbitrary ``[n]`` to ``[En]`` only when the backend recalls at
    least that many child evidences. Invalid markers are removed from user text
    and reported; all-invalid/mixed/no-citation degradation is decided by the
    existing stage-five trust helper.
    """
    # Labels are backend-owned E-numbers and may have gaps after a source was
    # invalidated between two tools. Never reinterpret E2 as positional item 1.
    allowed: set[int] = set()
    for position, item in enumerate(evidence, start=1):
        label = item.get("evidence_id")
        if isinstance(label, str) and re.fullmatch(r"E\d+", label):
            allowed.add(int(label[1:]))
        else:
            allowed.add(position)
    valid: list[int] = []
    invalid: list[int] = []
    stripped = re.sub(r"\[E(\d+)\]", lambda m: f"[{m.group(1)}]", answer)
    stripped = re.sub(r"\s*\[引用已移除\]", "", stripped)

    def replace(match: re.Match[str]) -> str:
        index = int(match.group(1))
        if index not in allowed:
            if index not in invalid:
                invalid.append(index)
            return ""
        if index not in valid:
            valid.append(index)
        return f"[E{index}]"

    sanitized = _CITATION_MARK.sub(replace, stripped)
    return sanitized, valid, invalid


def live_evidence(
    session: Session, *, user_id: str, evidence: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Return only candidates still eligible for a *current* answer right now.

    This is the between-tools/answer safety boundary: a deleted document, a
    non-READY/retired version, a foreign/missing child or an empty candidate
    cannot be sent into final generation or later persisted as a citation.
    Caller input order and backend labels are preserved (gaps allowed).
    """
    live: list[dict[str, Any]] = []
    for item in evidence:
        chunk_id = item.get("chunk_id")
        document_id = item.get("document_id")
        version_id = item.get("version_id")
        if not all(
            isinstance(value, str) and value for value in (chunk_id, document_id, version_id)
        ):
            continue
        clauses = [
            Chunk.id == chunk_id,
            Chunk.user_id == user_id,
            Chunk.chunk_type == "child",
            Chunk.parent_id.is_not(None),
            DocumentVersion.id == version_id,
            DocumentVersion.user_id == user_id,
            DocumentVersion.status == C.DocumentStatus.READY.value,
            Document.id == document_id,
            Document.user_id == user_id,
            Document.deleted_at.is_(None),
            Course.user_id == user_id,
            Semester.user_id == user_id,
        ]
        if not item.get("allow_historical"):
            # Default search/trace candidates must still be current. A located
            # citation snapshot from history may reference an owned READY old
            # version explicitly; it is not a silent default-version fallback.
            clauses.append(Document.current_version_id == DocumentVersion.id)
        row = session.scalar(
            select(Chunk.id)
            .select_from(Chunk)
            .join(DocumentVersion, DocumentVersion.id == Chunk.version_id)
            .join(Document, Document.id == DocumentVersion.document_id)
            .join(Course, Course.id == Document.course_id)
            .join(Semester, Semester.id == Course.semester_id)
            .where(*clauses)
        )
        if row is not None:
            live.append(item)
    return live


def finalize_answer(answer: str, *, evidence: list[dict[str, Any]]) -> dict[str, Any]:
    """Reuse stage-five citation trust/degradation without synthetic evidence."""
    sanitized, valid_indices, invalid_indices = normalize_citation_markers(answer, evidence)
    valid = [f"E{index}" for index in valid_indices]
    invalid = [f"E{index}" for index in invalid_indices]
    status = classify_citation_status(valid, invalid, len(evidence))
    supported, decision, final, error = decide_answer_trust(
        citation_status=status,
        evidence_count=len(evidence),
        sanitized=sanitized,
        invalid=invalid,
    )
    if not answer.strip():
        supported, decision, final, status = (
            False,
            "fallback_uncited_answer",
            "",
            CITATION_STATUS_NONE,
        )
        error = "模型返回空回答"
    elif decision == "completed":
        final = final.replace("[E", "[")
    elif valid_indices:
        # The safe fallback keeps only backend-authorized markers, in index order.
        final = _CITATION_MARK.sub("", final)
        for index in valid_indices:
            final = final.replace(f"[E{index}]", f"[{index}]")
    if decision == "fallback_mixed_citations":
        # No untrusted marker is displayed even in the warning fallback.
        final = _CITATION_MARK.sub("", final)
        final = re.sub(r"\s*\[引用已移除\]", "", final)
    message_status = "completed" if decision == "completed" else "degraded"
    return {
        "answer": final,
        "valid_indices": valid_indices
        if decision in {"completed", "fallback_mixed_citations"}
        else [],
        "invalid_indices": invalid_indices,
        "citation_status": status,
        "evidence_supported": supported,
        "semantic_support": SUPPORT_STATUS_NOT_CHECKED,
        "degraded_reason": None if decision == "completed" else decision,
        "message_status": message_status,
        "error": error,
    }


def create_citations(
    session: Session,
    *,
    user_id: str,
    message: ChatMessage,
    evidence: list[dict[str, Any]],
    indices: list[int],
) -> list[Citation]:
    """Persist snapshots derived from backend evidence; never trust LLM IDs."""
    existing = {
        c.citation_index: c
        for c in session.scalars(select(Citation).where(Citation.message_id == message.id)).all()
    }
    created: list[Citation] = []
    for position, index in enumerate(indices, start=1):
        if not 1 <= index <= len(evidence):
            continue
        item = evidence[index - 1]
        chunk_id = item.get("chunk_id")
        if not isinstance(chunk_id, str):
            continue
        # Final authority: owned child, ready version, non-deleted parent doc.
        row = session.execute(
            select(
                Chunk.content,
                Chunk.user_id,
                Chunk.chunk_type,
                Chunk.version_id,
                DocumentVersion.status,
                Document.deleted_at,
                Document.user_id,
                DocumentVersion.user_id,
                Chunk.page_end,
                DocumentVersion.file_ext,
                Chunk.page_start,
            )
            .join(DocumentVersion, DocumentVersion.id == Chunk.version_id)
            .join(Document, Document.id == DocumentVersion.document_id)
            .where(Chunk.id == chunk_id)
        ).first()
        if (
            row is None
            or row[1] != user_id
            or row[7] != user_id
            or row[6] != user_id
            or row[2] != "child"
            or row[3] != item.get("version_id")
            or row[4] != C.DocumentStatus.READY.value
            or row[5] is not None
        ):
            continue
        content = str(row[0])
        if item.get("document_id") != session.scalar(
            select(DocumentVersion.document_id).where(DocumentVersion.id == row[3])
        ):
            continue
        # Store a verbatim, target-relevant quote and its real child-local
        # offsets. PDF source availability is resolved independently below.
        source_path = None
        try:
            _version, source_path = document_service.resolve_version_file(
                session,
                user_id=user_id,
                document_id=str(item.get("document_id")),
                version_id=str(row[3]),
            )
        except Exception:
            source_path = None
        quote, quote_start, quote_end, located_page = _select_quote_and_location(
            content=content,
            file_ext=str(row[9]),
            source_path=source_path,
            page_start=int(row[10]) if row[10] is not None else None,
            page_end=int(row[8]) if row[8] is not None else None,
            question=(
                str(item.get("_r2_question")) if item.get("_r2_question") is not None else None
            ),
            answer=(str(item.get("_r2_answer")) if item.get("_r2_answer") is not None else None),
        )
        values = {
            "citation_index": position,
            "user_id": user_id,
            "chunk_id": chunk_id,
            "version_id": row[3],
            "document_id": item.get("document_id"),
            "semester_id": item.get("semester_id"),
            "course_id": item.get("course_id"),
            "document_title": item.get("document_title", ""),
            "semester_name": item.get("semester_name"),
            "course_name": item.get("course_name"),
            "version_no": item.get("version_no"),
            "page_no": located_page if row[9] == "pdf" else None,
            "section_path": item.get("section_path"),
            "quote": quote,
            "char_offset_start": quote_start,
            "char_offset_end": quote_end,
            "relevance": _relevance(item.get("relevance")),
            "is_valid": 1,
            "source_available": 1,
        }
        if position in existing:
            row_obj = existing[position]
            for key, value in values.items():
                setattr(row_obj, key, value)
            created.append(row_obj)
        else:
            row_obj = Citation(id=make_prefixed_id("cit"), message_id=message.id, **values)
            session.add(row_obj)
            created.append(row_obj)
    session.flush()
    return created


def create_citation_at_index(
    session: Session,
    *,
    user_id: str,
    message: ChatMessage,
    evidence: dict[str, Any],
    index: int,
) -> Citation | None:
    """Persist exactly one valid citation at the original answer marker index.

    Keeps numbering stable across a gap: if the answer cited only [2], the
    stored snapshot has ``citation_index == 2`` and no fabricated [1].
    """
    if index < 1 or message.session_id is None:
        return None
    existing = session.scalar(
        select(Citation).where(Citation.message_id == message.id, Citation.citation_index == index)
    )
    if existing is not None:
        return existing
    row = session.execute(
        select(
            Chunk.content,
            Chunk.user_id,
            Chunk.chunk_type,
            Chunk.version_id,
            DocumentVersion.status,
            Document.deleted_at,
            Document.user_id,
            DocumentVersion.user_id,
            Document.id,
            Document.title,
            Document.doc_type,
            DocumentVersion.version_no,
            DocumentVersion.file_ext,
            Chunk.page_start,
            Chunk.section_path,
            Document.course_id,
            Course.name,
            Course.semester_id,
            Semester.name,
            Chunk.page_end,
        )
        .select_from(Chunk)
        .join(DocumentVersion, DocumentVersion.id == Chunk.version_id)
        .join(Document, Document.id == DocumentVersion.document_id)
        .join(Course, Course.id == Document.course_id)
        .join(Semester, Semester.id == Course.semester_id)
        .where(Chunk.id == evidence.get("chunk_id"))
    ).first()
    if (
        row is None
        or row[1] != user_id
        or row[2] != "child"
        or row[6] != user_id
        or row[7] != user_id
        or row[8] != evidence.get("document_id")
        or row[3] != evidence.get("version_id")
        or row[4] != C.DocumentStatus.READY.value
        or row[5] is not None
        or not str(row[0]).strip()
    ):
        return None
    content = str(row[0])
    # File type/page and document metadata come from current owned SQLite rows,
    # never from an LLM-suggested field. Offset is child-local [0, len(quote)).
    from app.utils.ids import make_prefixed_id

    source_path = None
    try:
        _source_version, source_path = document_service.resolve_version_file(
            session, user_id=user_id, document_id=row[8], version_id=row[3]
        )
        source_available = 1
    except Exception:
        source_available = 0
    quote, quote_start, quote_end, located_page = _select_quote_and_location(
        content=content,
        file_ext=str(row[12]),
        source_path=source_path,
        page_start=int(row[13]) if row[13] is not None else None,
        page_end=int(row[19]) if row[19] is not None else None,
        question=(
            str(evidence.get("_r2_question")) if evidence.get("_r2_question") is not None else None
        ),
        answer=(
            str(evidence.get("_r2_answer")) if evidence.get("_r2_answer") is not None else None
        ),
    )
    citation = Citation(
        id=make_prefixed_id("cit"),
        user_id=user_id,
        message_id=message.id,
        citation_index=index,
        chunk_id=evidence["chunk_id"],
        version_id=row[3],
        document_id=row[8],
        semester_id=row[17],
        course_id=row[15],
        document_title=row[9],
        semester_name=row[18],
        course_name=row[16],
        version_no=int(row[11]),
        page_no=located_page if row[12] == "pdf" else None,
        section_path=row[14],
        quote=quote,
        char_offset_start=quote_start,
        char_offset_end=quote_end,
        relevance=_relevance(evidence.get("relevance")),
        is_valid=1,
        source_available=source_available,
    )
    session.add(citation)
    session.flush()
    return citation


@dataclass(frozen=True)
class SourceLocation:
    chunk_id: str
    document_id: str
    version_id: str
    version_no: int
    document_title: str
    semester_id: str
    semester_name: str
    course_id: str
    course_name: str
    page_no: int | None
    section_path: str | None
    quote: str
    char_offset_start: int | None
    char_offset_end: int | None
    is_valid: bool
    file_available: bool
    semantic_support: str = SUPPORT_STATUS_NOT_CHECKED
    page_end: int | None = None
    location_precision: str = "unavailable"
    location_reason: str | None = None
    highlight_segments: tuple[PdfHighlightSegment, ...] = ()
    highlight_complete: bool = False


def locate_source(
    session: Session,
    *,
    user_id: str,
    citation_id: str | None = None,
    document_id: str | None = None,
    version_id: str | None = None,
    chunk_id: str | None = None,
) -> SourceLocation | None:
    """Real source location if the citation is a past message owned by user.

    History snapshots are readable without requiring the source file. File
    availability is checked separately and never grants download access.
    """
    if citation_id:
        session.expire_all()
        citation = session.scalar(
            select(Citation)
            .join(ChatMessage, ChatMessage.id == Citation.message_id)
            .join(ChatSession, ChatSession.id == ChatMessage.session_id)
            .where(
                Citation.id == citation_id,
                Citation.user_id == user_id,
                ChatSession.user_id == user_id,
            )
        )
        if citation is None:
            return None
        stored_location = locate_source(
            session,
            user_id=user_id,
            document_id=citation.document_id,
            version_id=citation.version_id,
            chunk_id=citation.chunk_id,
        )
        if stored_location is not None and citation.is_valid:
            version = session.get(DocumentVersion, citation.version_id)
            is_pdf = bool(version is not None and version.file_ext == "pdf")
            if is_pdf:
                source_path = resolve_pdf_path(
                    session,
                    user_id=user_id,
                    document_id=citation.document_id or "",
                    version_id=citation.version_id or "",
                )
                if source_path is not None:
                    loc = locate_pdf_quote(
                        source_path,
                        citation.quote,
                        scope_page_start=stored_location.page_no,
                        scope_page_end=(
                            stored_location.page_end
                            if stored_location.page_end is not None
                            else stored_location.page_no
                        ),
                    )
                else:
                    loc = snapshot_location(citation.page_no, reason="source_unavailable")
                page_no = loc.page_no if loc.page_no is not None else citation.page_no
                return SourceLocation(
                    chunk_id=stored_location.chunk_id,
                    document_id=stored_location.document_id,
                    version_id=stored_location.version_id,
                    version_no=stored_location.version_no,
                    document_title=stored_location.document_title,
                    semester_id=stored_location.semester_id,
                    semester_name=stored_location.semester_name,
                    course_id=stored_location.course_id,
                    course_name=stored_location.course_name,
                    page_no=page_no,
                    section_path=citation.section_path,
                    quote=citation.quote,
                    char_offset_start=(
                        citation.char_offset_start
                        if citation.char_offset_start is not None
                        else stored_location.char_offset_start
                    ),
                    char_offset_end=(
                        citation.char_offset_end
                        if citation.char_offset_end is not None
                        else stored_location.char_offset_end
                    ),
                    is_valid=True,
                    file_available=stored_location.file_available,
                    semantic_support=SUPPORT_STATUS_NOT_CHECKED,
                    page_end=loc.page_end,
                    location_precision=loc.precision,
                    location_reason=loc.reason,
                    highlight_segments=loc.segments,
                    highlight_complete=loc.highlight_complete,
                )
            return SourceLocation(
                chunk_id=stored_location.chunk_id,
                document_id=stored_location.document_id,
                version_id=stored_location.version_id,
                version_no=stored_location.version_no,
                document_title=stored_location.document_title,
                semester_id=stored_location.semester_id,
                semester_name=stored_location.semester_name,
                course_id=stored_location.course_id,
                course_name=stored_location.course_name,
                page_no=None,
                section_path=citation.section_path,
                quote=citation.quote,
                char_offset_start=(
                    citation.char_offset_start
                    if citation.char_offset_start is not None
                    else stored_location.char_offset_start
                ),
                char_offset_end=(
                    citation.char_offset_end
                    if citation.char_offset_end is not None
                    else stored_location.char_offset_end
                ),
                is_valid=True,
                file_available=stored_location.file_available,
                semantic_support=SUPPORT_STATUS_NOT_CHECKED,
                page_end=None,
                location_precision=PDF_LOCATION_NOT_APPLICABLE,
                location_reason=None,
                highlight_segments=(),
                highlight_complete=False,
            )
        # Soft-deleted source: preserve the stored snapshot, mark it invalid,
        # and never offer download or pretend current READY eligibility.
        snapshot = snapshot_location(citation.page_no, reason="citation_invalid_source_unavailable")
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
            page_no=snapshot.page_no if snapshot.page_no is not None else citation.page_no,
            section_path=citation.section_path,
            quote=citation.quote,
            char_offset_start=citation.char_offset_start,
            char_offset_end=citation.char_offset_end,
            is_valid=False,
            file_available=False,
            page_end=snapshot.page_end,
            location_precision=snapshot.precision,
            location_reason=snapshot.reason,
        )
    if not chunk_id:
        return None
    query = (
        select(Chunk, DocumentVersion, Document)
        .join(DocumentVersion, DocumentVersion.id == Chunk.version_id)
        .join(
            Document,
            (Document.id == DocumentVersion.document_id)
            & (Document.user_id == DocumentVersion.user_id),
        )
        .where(
            Chunk.id == chunk_id,
            Chunk.user_id == user_id,
            Chunk.chunk_type == "child",
            DocumentVersion.user_id == user_id,
            Document.user_id == user_id,
            DocumentVersion.status == C.DocumentStatus.READY.value,
            Document.deleted_at.is_(None),
        )
    )
    if document_id:
        query = query.where(Document.id == document_id)
    if version_id:
        query = query.where(DocumentVersion.id == version_id)
    row = session.execute(query).first()
    if row is None:
        return None
    chunk, version, document = row
    from app.models import Course, Semester

    course = session.get(Course, document.course_id)
    semester = session.get(Semester, course.semester_id) if course is not None else None
    source_path = None
    try:
        _source_version, source_path = document_service.resolve_version_file(
            session, user_id=user_id, document_id=document.id, version_id=version.id
        )
        file_available = True
    except Exception:
        file_available = False
    quote = chunk.content[:MAX_QUOTE_LENGTH]
    page_end: int | None = None
    location_precision = PDF_LOCATION_NOT_APPLICABLE
    location_reason: str | None = None
    highlight_segments: tuple[PdfHighlightSegment, ...] = ()
    highlight_complete = False
    page_no: int | None = None
    if version.file_ext == "pdf":
        if file_available and source_path is not None:
            loc = locate_pdf_quote(
                source_path,
                quote,
                scope_page_start=chunk.page_start,
                scope_page_end=chunk.page_end,
            )
        else:
            loc = snapshot_location(chunk.page_start, reason="source_unavailable")
        page_no = loc.page_no if loc.page_no is not None else chunk.page_start
        page_end = loc.page_end
        location_precision = loc.precision
        location_reason = loc.reason
        highlight_segments = loc.segments
        highlight_complete = loc.highlight_complete
    return SourceLocation(
        chunk_id=chunk.id,
        document_id=document.id,
        version_id=version.id,
        version_no=version.version_no,
        document_title=document.title,
        semester_id=semester.id if semester is not None else "",
        semester_name=semester.name if semester is not None else "",
        course_id=course.id if course is not None else "",
        course_name=course.name if course is not None else "",
        page_no=page_no,
        section_path=chunk.section_path,
        quote=quote,
        char_offset_start=0,
        char_offset_end=len(quote),
        is_valid=True,
        file_available=file_available,
        semantic_support=SUPPORT_STATUS_NOT_CHECKED,
        page_end=page_end,
        location_precision=location_precision,
        location_reason=location_reason,
        highlight_segments=highlight_segments,
        highlight_complete=highlight_complete,
    )


def citation_status_label(valid: int, invalid: int) -> str:
    if valid and not invalid:
        return CITATION_STATUS_VALID
    if invalid and not valid:
        return CITATION_STATUS_INVALID
    if invalid:
        return CITATION_STATUS_MIXED
    return CITATION_STATUS_NONE


def citation_version_is_current(
    session: Session,
    *,
    user_id: str,
    document_id: str | None,
    version_id: str | None,
) -> bool | None:
    """Read-time relation between a cited version and its document current version.

    True/false only when the owned document row and its current_version_id can be
    read; missing or hard-deleted identity is unknown (None), never inferred from
    version numbers or include_history.
    """
    if not document_id or not version_id:
        return None
    document = session.scalar(
        select(Document).where(Document.id == document_id, Document.user_id == user_id)
    )
    if document is None or not document.current_version_id:
        return None
    return document.current_version_id == version_id


__all__ = [
    "SourceLocation",
    "citation_status_label",
    "citation_version_is_current",
    "create_citation_at_index",
    "create_citations",
    "finalize_answer",
    "live_evidence",
    "locate_source",
    "normalize_citation_markers",
]
