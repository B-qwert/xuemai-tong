"""Read-only runtime chunk export for the member-B evaluation mapping.

This is an adapter contract, not an evaluation runner and not an HTTP API. It
returns only the caller-owned, non-deleted, current READY versions' real
parent/child rows. It performs no embedding/LLM work and writes no data.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import constants as C
from app.models import Chunk, Course, Document, DocumentVersion, Semester
from app.utils.time import utc_now_iso

CONTRACT_NAME = "stage07-runtime-chunk-map-v2"


def build_runtime_chunk_map(
    session: Session,
    *,
    user_id: str,
    document_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Export full-id, ready-only chunk mappings for evaluation replay.

    Args:
        session: Read-only SQLAlchemy session; the function never commits.
        user_id: Server-bound owner. Records of other users are never returned.
        document_ids: Optional strict document-ID filter. ``None`` means all
            owned current READY documents; an empty list returns no records.

    Returns:
        ``{"contract": CONTRACT_NAME, "exported_at", "user_id", "chunks", ...}``
        rows. IDs are full backend UUIDs/strings; no fuzzy matching or truncation
        is used. ``file_id`` is the DocumentVersion UUID because this backend
        stores each file version as that record (no separate file table).
    """
    if document_ids is not None and not document_ids:
        rows: list[Any] = []
    else:
        query = (
            select(Chunk, DocumentVersion, Document, Course, Semester)
            .join(DocumentVersion, DocumentVersion.id == Chunk.version_id)
            .join(
                Document,
                (Document.id == DocumentVersion.document_id)
                & (Document.user_id == DocumentVersion.user_id),
            )
            .join(Course, Course.id == Document.course_id)
            .join(Semester, Semester.id == Course.semester_id)
            .where(
                Chunk.user_id == user_id,
                DocumentVersion.user_id == user_id,
                Document.user_id == user_id,
                Course.user_id == user_id,
                Semester.user_id == user_id,
                Document.deleted_at.is_(None),
                DocumentVersion.status == C.DocumentStatus.READY.value,
                Document.current_version_id == DocumentVersion.id,
            )
            .order_by(
                Semester.academic_year.asc(),
                Semester.term_no.asc(),
                Course.sort_order.asc(),
                Course.name.asc(),
                Document.id.asc(),
                Chunk.chunk_index.asc(),
            )
        )
        if document_ids is not None:
            query = query.where(Document.id.in_(document_ids))
        rows = list(session.execute(query).all())

    chunks = []
    document_ids_exported: set[str] = set()
    version_ids_exported: set[str] = set()
    for chunk, version, document, course, semester in rows:
        document_ids_exported.add(document.id)
        version_ids_exported.add(version.id)
        chunks.append(
            {
                "logical_doc_id": document.id,
                "doc_id": document.id,
                "document_id": document.id,
                "file_id": version.id,
                "file_sha256": version.sha256,
                "sha256": version.sha256,
                "version_id": version.id,
                "version_no": version.version_no,
                "version_status": version.status,
                "is_ready": version.status == C.DocumentStatus.READY.value,
                "is_current": document.current_version_id == version.id,
                "user_id": user_id,
                "semester_id": semester.id,
                "semester_name": semester.name,
                "academic_year": semester.academic_year,
                "term_no": semester.term_no,
                "course_id": course.id,
                "course_name": course.name,
                "document_title": document.title,
                "doc_type": document.doc_type,
                "file_name": version.file_name,
                "file_ext": version.file_ext,
                "file_size": version.file_size,
                "chunk_id": chunk.id,
                "parent_chunk_id": chunk.parent_id,
                "parent_id": chunk.parent_id,
                "chunk_type": chunk.chunk_type,
                "chunk_index": chunk.chunk_index,
                "page_start": chunk.page_start,
                "page_end": chunk.page_end,
                "section_path": chunk.section_path,
                "para_start": chunk.para_start,
                "para_end": chunk.para_end,
                "char_offset_start": chunk.char_offset_start,
                "char_offset_end": chunk.char_offset_end,
                "char_count": chunk.char_count,
                "content_hash": chunk.content_hash,
                "content": chunk.content,
            }
        )
    return {
        "contract": CONTRACT_NAME,
        "exported_at": utc_now_iso(),
        "user_id": user_id,
        "scope": {
            "user_scoped": True,
            "only_current_ready": True,
            "document_ids": list(document_ids) if document_ids is not None else None,
        },
        "stats": {
            "documents": len(document_ids_exported),
            "versions": len(version_ids_exported),
            "chunks": len(chunks),
            "parents": sum(1 for item in chunks if item["chunk_type"] == "parent"),
            "children": sum(1 for item in chunks if item["chunk_type"] == "child"),
        },
        "chunks": chunks,
    }


__all__ = ["CONTRACT_NAME", "build_runtime_chunk_map"]
