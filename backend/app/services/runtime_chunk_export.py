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
CONTRACT_NAME_V3 = "stage07-runtime-chunk-map-v3"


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


def build_runtime_chunk_map_v3(
    session: Session,
    *,
    user_id: str,
    inventory_documents: list[dict[str, Any]],
    version_files: dict[str, str],
    dataset_version: str,
    git_sha: str,
    index_build_id: str,
) -> dict[str, Any]:
    """Export the real-runtime v3 mapping consumed by member-B evaluation.

    ``version_files`` is the explicit, server-produced binding from a runtime
    ``DocumentVersion.id`` to the inventory's logical ``file_id``. No filename
    guessing or fuzzy matching is performed here. The binding is validated
    against exact filename and file SHA256 before any record is emitted.
    Both current and explicitly bound historical READY versions may be exported
    (the latter only for an explicitly requested history experiment).
    """
    for name, value in (
        ("dataset_version", dataset_version),
        ("git_sha", git_sha),
        ("index_build_id", index_build_id),
    ):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"v3 runtime map requires non-empty {name}")
    if not version_files:
        raise ValueError("v3 runtime map requires explicit version_id→file_id bindings")
    inventory_by_file = {str(doc["file_id"]): doc for doc in inventory_documents}
    seen_pairs: set[tuple[str, str]] = set()
    documents: list[dict[str, Any]] = []
    # Preserve inventory order for deterministic output.
    for file_id, inventory_doc in inventory_by_file.items():
        version_ids = [
            version_id
            for version_id, bound_file_id in version_files.items()
            if bound_file_id == file_id
        ]
        for version_id in version_ids:
            if (file_id, version_id) in seen_pairs:
                raise ValueError(
                    f"duplicate file_id/version_id in v3 export: {file_id!r}::{version_id!r}"
                )
            row = session.execute(
                select(DocumentVersion, Document, Course, Semester)
                .join(Document, Document.id == DocumentVersion.document_id)
                .join(Course, Course.id == Document.course_id)
                .join(Semester, Semester.id == Course.semester_id)
                .where(
                    DocumentVersion.id == version_id,
                    DocumentVersion.user_id == user_id,
                    DocumentVersion.document_id == Document.id,
                    Document.user_id == user_id,
                    Course.user_id == user_id,
                    Semester.user_id == user_id,
                    Document.deleted_at.is_(None),
                    DocumentVersion.status == C.DocumentStatus.READY.value,
                )
            ).first()
            if row is None:
                raise ValueError(
                    f"runtime version {version_id!r} is not an owned non-deleted READY version"
                )
            version, document, course, semester = row
            if version.sha256 != inventory_doc.get("file_sha256"):
                raise ValueError(
                    f"runtime file_sha256 mismatch for {file_id!r}: {version.sha256!r}"
                )
            if "file_name" in inventory_doc and version.file_name != inventory_doc["file_name"]:
                raise ValueError(
                    f"runtime file_name mismatch for {file_id!r}: {version.file_name!r}"
                )
            chunks = list(
                session.scalars(
                    select(Chunk)
                    .where(Chunk.version_id == version.id, Chunk.user_id == user_id)
                    .order_by(Chunk.chunk_index.asc())
                ).all()
            )
            if not chunks:
                raise ValueError(f"runtime version {version_id!r} has no chunks")
            chunk_records = []
            for chunk in chunks:
                chunk_records.append(
                    {
                        "chunk_id": chunk.id,
                        "version_id": version.id,
                        "chunk_type": chunk.chunk_type,
                        "chunk_index": chunk.chunk_index,
                        "parent_chunk_id": chunk.parent_id,
                        "content": chunk.content,
                        "content_hash": chunk.content_hash,
                        "section": chunk.section_path,
                        "section_path": chunk.section_path,
                        "page_start": chunk.page_start,
                        "page_end": chunk.page_end,
                        "para_start": chunk.para_start,
                        "para_end": chunk.para_end,
                        "char_offset_start": chunk.char_offset_start,
                        "char_offset_end": chunk.char_offset_end,
                        "char_count": chunk.char_count,
                    }
                )
            documents.append(
                {
                    "file_id": file_id,
                    "logical_doc_id": inventory_doc["logical_doc_id"],
                    "file_sha256": version.sha256,
                    "version_id": version.id,
                    "version_no": version.version_no,
                    "version_status": version.status,
                    "is_current": document.current_version_id == version.id,
                    "user_id": user_id,
                    "semester_id": semester.id,
                    "semester_name": semester.name,
                    "academic_year": semester.academic_year,
                    "term_no": semester.term_no,
                    "course_id": course.id,
                    "course_name": course.name,
                    "document_id": document.id,
                    "document_title": document.title,
                    "doc_type": document.doc_type,
                    "file_name": version.file_name,
                    "file_ext": version.file_ext,
                    "file_size": version.file_size,
                    "chunks": chunk_records,
                }
            )
            seen_pairs.add((file_id, version_id))
    missing_bound = set(inventory_by_file) - {file_id for file_id, _version in seen_pairs}
    unknown_bound = set(version_files.values()) - set(inventory_by_file)
    if missing_bound or unknown_bound:
        raise ValueError(
            f"v3 mapping bindings mismatch: missing={sorted(missing_bound)}, unknown={sorted(unknown_bound)}"
        )
    return {
        "schema_version": CONTRACT_NAME_V3,
        "provenance": "real_runtime",
        "exported_at": utc_now_iso(),
        "git_sha": git_sha,
        "index_build_id": index_build_id,
        "dataset_version": dataset_version,
        "user_id": user_id,
        "documents": documents,
        "stats": {
            "documents": len(documents),
            "chunks": sum(len(doc["chunks"]) for doc in documents),
            "parents": sum(
                1 for doc in documents for chunk in doc["chunks"] if chunk["chunk_type"] == "parent"
            ),
            "children": sum(
                1 for doc in documents for chunk in doc["chunks"] if chunk["chunk_type"] == "child"
            ),
        },
    }


__all__ = [
    "CONTRACT_NAME",
    "CONTRACT_NAME_V3",
    "build_runtime_chunk_map",
    "build_runtime_chunk_map_v3",
]
