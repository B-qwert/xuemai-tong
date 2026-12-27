"""Authoritative, per-request explicit history scope for every retrieval path.

The request layer only supplies the intent and candidate ids. This module
normalizes the pair, verifies every version against current server-side rows
and checks the published vector index before a run can bind the scope.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.core import constants as C
from app.models import Course, Document, DocumentVersion, Semester


class HistoryScopeError(RuntimeError):
    """A safe scope failure mapped to an existing API error code by callers."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        http_status: int = 400,
        reason: str = "invalid_history_scope",
    ) -> None:
        self.code = code
        self.message = message
        self.http_status = http_status
        self.reason = reason
        super().__init__(message)


@dataclass(frozen=True)
class HistoryScope:
    """Trusted version policy bound to one run; never a process-wide switch."""

    include_history: bool = False
    version_ids: tuple[str, ...] = ()

    @property
    def mode(self) -> str:
        return "explicit_history" if self.include_history else "current_only"

    def echo(self) -> dict[str, Any]:
        return {
            "include_history": self.include_history,
            "version_ids": list(self.version_ids) if self.include_history else [],
        }


def normalize_history_scope(
    include_history: bool,
    version_ids: Sequence[str] | None,
) -> HistoryScope:
    """Normalize duplicate ids and reject contradictory/empty requests."""
    if not isinstance(include_history, bool):
        raise HistoryScopeError(
            C.ERR_VALIDATION,
            "include_history 必须为布尔值",
            reason="include_history_invalid",
        )
    if version_ids is None:
        raw_ids: list[Any] = []
    elif isinstance(version_ids, (list, tuple)):
        raw_ids = list(version_ids)
    else:
        raise HistoryScopeError(
            C.ERR_VALIDATION,
            "version_ids 必须为字符串列表",
            reason="version_ids_invalid",
        )
    if any(
        not isinstance(item, str) or not item.strip() or item != item.strip() or len(item) > 200
        for item in raw_ids
    ):
        raise HistoryScopeError(
            C.ERR_VALIDATION,
            "历史版本 ID 无效",
            reason="version_ids_invalid",
        )
    ids = tuple(dict.fromkeys(raw_ids))
    if include_history:
        if not ids:
            raise HistoryScopeError(
                C.ERR_VALIDATION,
                "include_history=true 时必须提供非空 version_ids",
                reason="history_version_ids_required",
            )
        return HistoryScope(True, ids)
    if ids:
        raise HistoryScopeError(
            C.ERR_VALIDATION,
            "include_history=false 时不得提供非空 version_ids",
            reason="version_ids_without_history",
        )
    return HistoryScope(False, ())


def _iter_normalized_doc_types(doc_types: Sequence[str] | None) -> Iterator[str]:
    if not doc_types:
        return
    for item in doc_types:
        yield str(item)


def ensure_owned_scope_ids(
    session: Session,
    *,
    user_id: str,
    ids: Sequence[str] | None,
    model: type[Semester] | type[Course],
) -> None:
    """Reject a request naming a foreign/missing semester or course."""
    if not ids:
        return
    normalized = list(dict.fromkeys(ids))
    owned = set(
        session.scalars(select(model.id).where(model.user_id == user_id, model.id.in_(normalized)))
    )
    if owned != set(normalized):
        raise HistoryScopeError(
            C.ERR_VALIDATION,
            "检索范围含无效标识",
            reason="scope_id_not_found",
        )


def resolve_history_scope(
    session: Session,
    *,
    user_id: str,
    include_history: bool,
    version_ids: Sequence[str] | None,
    semester_ids: Sequence[str] | None = None,
    course_ids: Sequence[str] | None = None,
    doc_types: Sequence[str] | None = None,
    verify_index: bool = True,
    store: Any | None = None,
) -> HistoryScope:
    """Validate and return the trusted scope for a user's explicit history request.

    Unknown/cross-user/deleted versions share ``VERSION_NOT_FOUND`` so their
    existence is not disclosed. Owned but unavailable or out-of-scope versions
    are rejected with ``VALIDATION_ERROR``; no path falls back to current data.
    """
    scope = normalize_history_scope(include_history, version_ids)
    if not scope.include_history:
        return scope

    ids = list(scope.version_ids)
    rows = session.execute(
        select(
            DocumentVersion.id,
            DocumentVersion.status,
            DocumentVersion.chunk_count,
            DocumentVersion.parent_chunk_count,
            Document.id,
            Document.course_id,
            Course.semester_id,
            Document.doc_type,
        )
        .select_from(DocumentVersion)
        .join(
            Document,
            and_(
                Document.id == DocumentVersion.document_id,
                Document.user_id == DocumentVersion.user_id,
            ),
        )
        .join(Course, Course.id == Document.course_id)
        .join(Semester, Semester.id == Course.semester_id)
        .where(
            DocumentVersion.id.in_(ids),
            DocumentVersion.user_id == user_id,
            Document.user_id == user_id,
            Document.deleted_at.is_(None),
            Course.user_id == user_id,
            Semester.user_id == user_id,
        )
    ).all()
    by_id = {row[0]: row for row in rows}
    if any(version_id not in by_id for version_id in ids):
        raise HistoryScopeError(
            C.ERR_VERSION_NOT_FOUND,
            "历史版本不存在或不可访问",
            http_status=404,
            reason="version_not_found",
        )

    allowed_semesters = set(semester_ids or [])
    allowed_courses = set(course_ids or [])
    allowed_doc_types = set(_iter_normalized_doc_types(doc_types))
    for version_id in ids:
        row = by_id[version_id]
        status, chunk_count = row[1], int(row[2] or 0)
        if status != C.DocumentStatus.READY.value or chunk_count <= 0:
            raise HistoryScopeError(
                C.ERR_VALIDATION,
                "历史版本尚未就绪或不可检索",
                reason="version_not_ready",
            )
        if (
            (allowed_semesters and row[6] not in allowed_semesters)
            or (allowed_courses and row[5] not in allowed_courses)
            or (allowed_doc_types and row[7] not in allowed_doc_types)
        ):
            raise HistoryScopeError(
                C.ERR_VALIDATION,
                "历史版本不在本次请求的学期、课程或资料类型范围内",
                reason="version_out_of_scope",
            )

    if verify_index:
        from app.rag.indexing.service import VectorIndexError, verify_version

        for version_id in ids:
            try:
                verify_version(
                    session,
                    user_id=user_id,
                    version_id=version_id,
                    store=store,
                )
            except VectorIndexError as exc:
                if exc.code == "DOCUMENT_DELETED":
                    raise HistoryScopeError(
                        C.ERR_VERSION_NOT_FOUND,
                        "历史版本不存在或不可访问",
                        http_status=404,
                        reason="version_not_found",
                    ) from exc
                raise HistoryScopeError(
                    C.ERR_VALIDATION,
                    "历史版本索引状态无效，无法按显式历史范围检索",
                    reason="version_index_invalid",
                ) from exc
    return scope


__all__ = [
    "HistoryScope",
    "HistoryScopeError",
    "ensure_owned_scope_ids",
    "normalize_history_scope",
    "resolve_history_scope",
]
