"""学期业务服务。

设计依据：
- `docs/architecture/07-api-contract.md` §3.2
- `docs/architecture/03-database-design.md` §3.1、§16.6.1（U-01）

★ 用户隔离（U-01）：**每个查询**都带 `Semester.user_id == user_id`。
   详情/更新/删除用 `WHERE id = ? AND user_id = ?`，
   不匹配一律 `SemesterNotFoundError`（404，不返回 403）。

★ 删除策略（03 §3.1 与 07 §3.2.5）：
   学期下仍有课程 → `409 SEMESTER_HAS_COURSES`（`details.course_count`）。
   **禁止**级联删除课程：会连带删除用户的资料与引用。
   数据库层 `ON DELETE RESTRICT` 作为第二道防线。

★ 计数口径：
   - `course_count`：该学期下课程数。
   - `document_count`：该学期下**未删除**文档数（经课程关联）。
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import (
    SemesterHasCoursesError,
    SemesterNameExistsError,
    SemesterNotFoundError,
)
from app.core.logging import get_logger
from app.models import Course, Document, Semester
from app.schemas.common import Page
from app.schemas.semester import SemesterCreate, SemesterOut, SemesterUpdate
from app.utils.time import utc_now_iso

logger = get_logger(__name__)


def _to_out(
    semester: Semester,
    *,
    course_count: int = 0,
    document_count: int = 0,
) -> SemesterOut:
    """把 ORM 学期转换为响应模型。"""
    return SemesterOut(
        id=semester.id,
        name=semester.name,
        academic_year=semester.academic_year,
        term_no=semester.term_no,
        start_date=semester.start_date,
        end_date=semester.end_date,
        note=semester.note,
        course_count=course_count,
        document_count=document_count,
        created_at=semester.created_at,
        updated_at=semester.updated_at,
    )


def _get_owned(session: Session, semester_id: str, user_id: str) -> Semester:
    """按 ID + 用户取学期；不存在或不属于该用户 → 404。

    ★ 两种失败情形返回**同一个** 404，避免通过状态码差异探测资源存在性。
    """
    semester = session.scalar(
        select(Semester).where(Semester.id == semester_id, Semester.user_id == user_id)
    )
    if semester is None:
        raise SemesterNotFoundError(details={"semester_id": semester_id})
    return semester


def _counts_for(session: Session, semester_ids: list[str]) -> dict[str, tuple[int, int]]:
    """批量查询若干学期的 (course_count, document_count)。"""
    if not semester_ids:
        return {}
    course_rows = session.execute(
        select(Course.semester_id, func.count(Course.id))
        .where(Course.semester_id.in_(semester_ids))
        .group_by(Course.semester_id)
    ).all()
    doc_rows = session.execute(
        select(Course.semester_id, func.count(Document.id))
        .join(Document, Document.course_id == Course.id)
        .where(Course.semester_id.in_(semester_ids), Document.deleted_at.is_(None))
        .group_by(Course.semester_id)
    ).all()

    result: dict[str, tuple[int, int]] = dict.fromkeys(semester_ids, (0, 0))
    for semester_id, count in course_rows:
        current = result.get(semester_id, (0, 0))
        result[semester_id] = (int(count), current[1])
    for semester_id, count in doc_rows:
        current = result.get(semester_id, (0, 0))
        result[semester_id] = (current[0], int(count))
    return result


def list_semesters(
    session: Session,
    *,
    user_id: str,
    page: int,
    page_size: int,
    keyword: str | None = None,
) -> Page[SemesterOut]:
    """学期分页列表（按 `start_date` 倒序，其次 `term_no` 倒序）。

    Args:
        session: 数据库会话。
        user_id: 当前用户 ID（**必填**，来自服务端）。
        page: 页码（1 起）。
        page_size: 每页条数。
        keyword: 按名称模糊搜索。

    Returns:
        学期分页响应。
    """
    filters = [Semester.user_id == user_id]
    if keyword:
        needle = f"%{keyword.strip()}%"
        if needle != "%%":
            filters.append(Semester.name.like(needle, escape="\\"))

    total = session.scalar(select(func.count(Semester.id)).where(*filters)) or 0

    # ★ SQLite 的 NULL 在 ORDER BY DESC 中排在最后；start_date 为 NULL 的学期
    #   会落到末尾，符合"未填日期的学期靠后"的直觉。
    rows = session.scalars(
        select(Semester)
        .where(*filters)
        .order_by(Semester.start_date.desc(), Semester.term_no.desc(), Semester.name.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    counts = _counts_for(session, [row.id for row in rows])
    items = [
        _to_out(
            row,
            course_count=counts.get(row.id, (0, 0))[0],
            document_count=counts.get(row.id, (0, 0))[1],
        )
        for row in rows
    ]
    return Page.build(items, total=int(total), page=page, page_size=page_size)


def get_semester(session: Session, *, user_id: str, semester_id: str) -> SemesterOut:
    """学期详情。

    Args:
        session: 数据库会话。
        user_id: 当前用户 ID。
        semester_id: 学期 ID。

    Returns:
        学期响应对象。

    Raises:
        SemesterNotFoundError: 不存在或不属于当前用户。
    """
    semester = _get_owned(session, semester_id, user_id)
    counts = _counts_for(session, [semester.id])
    course_count, document_count = counts.get(semester.id, (0, 0))
    return _to_out(semester, course_count=course_count, document_count=document_count)


def create_semester(
    session: Session,
    *,
    user_id: str,
    payload: SemesterCreate,
) -> SemesterOut:
    """创建学期。

    Args:
        session: 数据库会话。
        user_id: 当前用户 ID。
        payload: 创建请求体。

    Returns:
        创建后的学期。

    Raises:
        SemesterNameExistsError: 同一用户下名称重复（409）。
    """
    duplicated = session.scalar(
        select(func.count(Semester.id)).where(
            Semester.user_id == user_id, Semester.name == payload.name
        )
    )
    if duplicated:
        raise SemesterNameExistsError(details={"name": payload.name})

    semester = Semester(
        user_id=user_id,
        name=payload.name,
        academic_year=payload.academic_year,
        term_no=payload.term_no,
        start_date=payload.start_date.isoformat() if payload.start_date else None,
        end_date=payload.end_date.isoformat() if payload.end_date else None,
        note=payload.note,
        created_at=utc_now_iso(),
        updated_at=utc_now_iso(),
    )
    session.add(semester)
    session.flush()
    logger.info("学期已创建 id=%s", semester.id)
    return _to_out(semester)


def update_semester(
    session: Session,
    *,
    user_id: str,
    semester_id: str,
    payload: SemesterUpdate,
) -> SemesterOut:
    """部分更新学期（PATCH 语义）。

    ★ 只更新请求体中**显式出现**的字段（`model_fields_set`）。
      未传的字段保持不变；显式传 `null` 表示清空。

    Args:
        session: 数据库会话。
        user_id: 当前用户 ID。
        semester_id: 学期 ID。
        payload: 更新请求体。

    Returns:
        更新后的学期。

    Raises:
        SemesterNotFoundError: 不存在或不属于当前用户。
        SemesterNameExistsError: 改名后与已有学期重复。
        ValidationFailedError: 合并后的日期区间非法。
    """
    from app.core.exceptions import ValidationFailedError

    semester = _get_owned(session, semester_id, user_id)
    provided = payload.model_fields_set

    if "name" in provided and payload.name is not None and payload.name != semester.name:
        duplicated = session.scalar(
            select(func.count(Semester.id)).where(
                Semester.user_id == user_id,
                Semester.name == payload.name,
                Semester.id != semester.id,
            )
        )
        if duplicated:
            raise SemesterNameExistsError(details={"name": payload.name})
        semester.name = payload.name

    if "start_date" in provided:
        semester.start_date = payload.start_date.isoformat() if payload.start_date else None
    if "end_date" in provided:
        semester.end_date = payload.end_date.isoformat() if payload.end_date else None
    if "note" in provided:
        semester.note = payload.note

    if semester.start_date and semester.end_date and semester.end_date < semester.start_date:
        raise ValidationFailedError(
            "end_date 必须晚于或等于 start_date",
            details={"field": "end_date", "reason": "end_date 必须晚于或等于 start_date"},
        )

    semester.updated_at = utc_now_iso()
    session.flush()
    counts = _counts_for(session, [semester.id])
    course_count, document_count = counts.get(semester.id, (0, 0))
    return _to_out(semester, course_count=course_count, document_count=document_count)


def delete_semester(session: Session, *, user_id: str, semester_id: str) -> None:
    """删除学期（有课程时拒绝）。

    Args:
        session: 数据库会话。
        user_id: 当前用户 ID。
        semester_id: 学期 ID。

    Raises:
        SemesterNotFoundError: 不存在或不属于当前用户。
        SemesterHasCoursesError: 学期下仍有课程（409，含 course_count）。
    """
    semester = _get_owned(session, semester_id, user_id)
    course_count = (
        session.scalar(select(func.count(Course.id)).where(Course.semester_id == semester.id)) or 0
    )
    if course_count:
        raise SemesterHasCoursesError(details={"course_count": int(course_count)})

    session.delete(semester)
    session.flush()
    logger.info("学期已删除 id=%s", semester_id)


def semester_exists(session: Session, *, user_id: str, semester_id: str) -> bool:
    """判断学期是否存在且属于该用户（供课程服务复用）。"""
    return (
        session.scalar(
            select(func.count(Semester.id)).where(
                Semester.id == semester_id, Semester.user_id == user_id
            )
        )
        or 0
    ) > 0
