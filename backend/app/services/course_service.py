"""课程业务服务。

设计依据：
- `docs/architecture/07-api-contract.md` §3.3
- `docs/architecture/03-database-design.md` §3.2、§16.6.1（U-02）

★ 用户隔离（U-02）：每个查询都带 `Course.user_id == user_id`。
   创建课程时还必须校验 `semester_id` **属于当前用户**，
   否则会形成"我的课程挂在别人的学期下"的跨用户错误关联。

★ 删除策略（03 §3.2 / 07 §3.3.5）：
   课程下仍有**未删除**文档 → `409 COURSE_HAS_DOCUMENTS`（`details.document_count`）。
   已软删除的文档**不阻止**删除课程（否则用户永远删不掉课程）。
   **禁止**级联删除文档：会连带丢失引用快照的可追溯性。
"""

from __future__ import annotations

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.exceptions import (
    CourseHasDocumentsError,
    CourseNameExistsError,
    CourseNotFoundError,
    SemesterNotFoundError,
)
from app.core.logging import get_logger
from app.models import ConceptOccurrence, Course, Document, Semester
from app.schemas.common import Page
from app.schemas.course import CourseCreate, CourseOut, CourseUpdate
from app.utils.time import utc_now_iso

logger = get_logger(__name__)


def _get_owned(session: Session, course_id: str, user_id: str) -> Course:
    """按 ID + 用户取课程；不存在或不属于该用户 → 404。"""
    course = session.scalar(select(Course).where(Course.id == course_id, Course.user_id == user_id))
    if course is None:
        raise CourseNotFoundError(details={"course_id": course_id})
    return course


def _document_counts(session: Session, course_ids: list[str]) -> dict[str, int]:
    """批量查询若干课程的未删除文档数。"""
    if not course_ids:
        return {}
    rows = session.execute(
        select(Document.course_id, func.count(Document.id))
        .where(Document.course_id.in_(course_ids), Document.deleted_at.is_(None))
        .group_by(Document.course_id)
    ).all()
    return {course_id: int(count) for course_id, count in rows}


def _concept_counts(session: Session, course_ids: list[str]) -> dict[str, int]:
    """批量查询若干课程的概念数（经 concept_occurrences 去重）。

    ★ 概念表可能为空（阶段六未实现抽取），此时返回 0 而不是报错。
    """
    if not course_ids:
        return {}
    rows = session.execute(
        select(
            ConceptOccurrence.course_id,
            func.count(func.distinct(ConceptOccurrence.concept_id)),
        )
        .where(ConceptOccurrence.course_id.in_(course_ids))
        .group_by(ConceptOccurrence.course_id)
    ).all()
    return {course_id: int(count) for course_id, count in rows}


def _semester_names(session: Session, semester_ids: list[str]) -> dict[str, str]:
    """批量查询学期名（用于 `semester_name` 冗余字段）。"""
    if not semester_ids:
        return {}
    rows = session.execute(
        select(Semester.id, Semester.name).where(Semester.id.in_(semester_ids))
    ).all()
    return dict(rows)


def _to_out(
    course: Course,
    *,
    semester_name: str | None = None,
    document_count: int = 0,
    concept_count: int = 0,
) -> CourseOut:
    """把 ORM 课程转换为响应模型。"""
    return CourseOut(
        id=course.id,
        semester_id=course.semester_id,
        semester_name=semester_name,
        name=course.name,
        code=course.code,
        teacher=course.teacher,
        credit=course.credit,
        sort_order=course.sort_order,
        description=course.description,
        document_count=document_count,
        concept_count=concept_count,
        created_at=course.created_at,
        updated_at=course.updated_at,
    )


def _decorate(session: Session, courses: list[Course]) -> list[CourseOut]:
    """为一组课程批量填充冗余计数与学期名（避免 N+1）。"""
    if not courses:
        return []
    course_ids = [course.id for course in courses]
    semester_ids = list({course.semester_id for course in courses})
    doc_counts = _document_counts(session, course_ids)
    concept_counts = _concept_counts(session, course_ids)
    names = _semester_names(session, semester_ids)
    return [
        _to_out(
            course,
            semester_name=names.get(course.semester_id),
            document_count=doc_counts.get(course.id, 0),
            concept_count=concept_counts.get(course.id, 0),
        )
        for course in courses
    ]


def list_courses(
    session: Session,
    *,
    user_id: str,
    page: int,
    page_size: int,
    semester_id: str | None = None,
    keyword: str | None = None,
) -> Page[CourseOut]:
    """课程分页列表。

    Args:
        session: 数据库会话。
        user_id: 当前用户 ID。
        page: 页码。
        page_size: 每页条数。
        semester_id: 按学期过滤（**必须属于当前用户**，否则返回空列表）。
        keyword: 按课程名或教师模糊搜索。

    Returns:
        课程分页响应。
    """
    filters = [Course.user_id == user_id]
    if semester_id:
        filters.append(Course.semester_id == semester_id)
    if keyword:
        needle = f"%{keyword.strip()}%"
        if needle != "%%":
            filters.append(
                or_(
                    Course.name.like(needle, escape="\\"),
                    Course.teacher.like(needle, escape="\\"),
                )
            )

    total = session.scalar(select(func.count(Course.id)).where(*filters)) or 0
    rows = session.scalars(
        select(Course)
        .where(*filters)
        .order_by(Course.sort_order.asc(), Course.name.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    return Page.build(
        _decorate(session, list(rows)),
        total=int(total),
        page=page,
        page_size=page_size,
    )


def get_course(session: Session, *, user_id: str, course_id: str) -> CourseOut:
    """课程详情。

    Args:
        session: 数据库会话。
        user_id: 当前用户 ID。
        course_id: 课程 ID。

    Returns:
        课程响应对象。

    Raises:
        CourseNotFoundError: 不存在或不属于当前用户。
    """
    course = _get_owned(session, course_id, user_id)
    return _decorate(session, [course])[0]


def create_course(session: Session, *, user_id: str, payload: CourseCreate) -> CourseOut:
    """创建课程。

    ★ 跨用户关联防护：`semester_id` 必须属于当前用户，
      否则返回 404 `SEMESTER_NOT_FOUND`（而不是 403）。

    Args:
        session: 数据库会话。
        user_id: 当前用户 ID。
        payload: 创建请求体。

    Returns:
        创建后的课程。

    Raises:
        SemesterNotFoundError: 学期不存在或不属于当前用户。
        CourseNameExistsError: 同学期内课程名重复（409）。
    """
    semester = session.scalar(
        select(Semester).where(Semester.id == payload.semester_id, Semester.user_id == user_id)
    )
    if semester is None:
        raise SemesterNotFoundError(details={"semester_id": payload.semester_id})

    duplicated = session.scalar(
        select(func.count(Course.id)).where(
            Course.semester_id == semester.id, Course.name == payload.name
        )
    )
    if duplicated:
        raise CourseNameExistsError(details={"name": payload.name, "semester_id": semester.id})

    course = Course(
        user_id=user_id,
        semester_id=semester.id,
        name=payload.name,
        code=payload.code,
        teacher=payload.teacher,
        credit=payload.credit,
        sort_order=payload.sort_order,
        description=payload.description,
        created_at=utc_now_iso(),
        updated_at=utc_now_iso(),
    )
    session.add(course)
    session.flush()
    logger.info("课程已创建 id=%s", course.id)
    return _to_out(course, semester_name=semester.name)


def update_course(
    session: Session,
    *,
    user_id: str,
    course_id: str,
    payload: CourseUpdate,
) -> CourseOut:
    """部分更新课程（PATCH 语义）。

    ★ 不支持跨学期移动（契约 `CourseUpdate` 不含 `semester_id`）。

    Args:
        session: 数据库会话。
        user_id: 当前用户 ID。
        course_id: 课程 ID。
        payload: 更新请求体。

    Returns:
        更新后的课程。

    Raises:
        CourseNotFoundError: 不存在或不属于当前用户。
        CourseNameExistsError: 改名后同学期内重复。
    """
    course = _get_owned(session, course_id, user_id)
    provided = payload.model_fields_set

    if "name" in provided and payload.name is not None and payload.name != course.name:
        duplicated = session.scalar(
            select(func.count(Course.id)).where(
                Course.semester_id == course.semester_id,
                Course.name == payload.name,
                Course.id != course.id,
            )
        )
        if duplicated:
            raise CourseNameExistsError(
                details={"name": payload.name, "semester_id": course.semester_id}
            )
        course.name = payload.name

    if "code" in provided:
        course.code = payload.code
    if "teacher" in provided:
        course.teacher = payload.teacher
    if "credit" in provided:
        course.credit = payload.credit
    if "sort_order" in provided and payload.sort_order is not None:
        course.sort_order = payload.sort_order
    if "description" in provided:
        course.description = payload.description

    course.updated_at = utc_now_iso()
    session.flush()
    return _decorate(session, [course])[0]


def delete_course(session: Session, *, user_id: str, course_id: str) -> None:
    """删除课程（有未删除文档时拒绝）。

    Args:
        session: 数据库会话。
        user_id: 当前用户 ID。
        course_id: 课程 ID。

    Raises:
        CourseNotFoundError: 不存在或不属于当前用户。
        CourseHasDocumentsError: 课程下仍有未删除文档（409，含 document_count）。
    """
    course = _get_owned(session, course_id, user_id)
    document_count = (
        session.scalar(
            select(func.count(Document.id)).where(
                Document.course_id == course.id, Document.deleted_at.is_(None)
            )
        )
        or 0
    )
    if document_count:
        raise CourseHasDocumentsError(details={"document_count": int(document_count)})

    session.delete(course)
    session.flush()
    logger.info("课程已删除 id=%s", course_id)


def course_exists(session: Session, *, user_id: str, course_id: str) -> bool:
    """判断课程是否存在且属于该用户（供资料服务复用）。"""
    return (
        session.scalar(
            select(func.count(Course.id)).where(Course.id == course_id, Course.user_id == user_id)
        )
        or 0
    ) > 0


__all__ = [
    "course_exists",
    "create_course",
    "delete_course",
    "get_course",
    "list_courses",
    "update_course",
]
