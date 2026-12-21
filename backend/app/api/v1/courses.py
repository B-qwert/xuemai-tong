"""课程管理路由。

严格对齐 `docs/contracts/openapi.yaml` 的 `/api/v1/courses*`：
- `GET    /courses`        列表（分页 + semester_id + keyword）
- `POST   /courses`        创建（201）
- `GET    /courses/{id}`   详情
- `PATCH  /courses/{id}`   部分更新（不含 semester_id）
- `DELETE /courses/{id}`   删除（204；有未删除文档时 409）
"""

from __future__ import annotations

from typing import Annotated

from app.api.deps import CurrentUserDep, DbSession, Pagination
from app.schemas.course import CourseCreate, CourseOut, CoursePage, CourseUpdate
from app.services import course_service
from fastapi import APIRouter, Query, Response, status

router = APIRouter(prefix="/courses", tags=["courses"])


@router.get(
    "",
    response_model=CoursePage,
    summary="课程列表",
    description="按 sort_order、name 升序分页返回当前用户的课程。",
)
def list_courses(
    db: DbSession,
    user: CurrentUserDep,
    pagination: Pagination,
    semester_id: Annotated[str | None, Query(description="按学期过滤")] = None,
    keyword: Annotated[str | None, Query(description="按课程名/教师模糊搜索")] = None,
) -> CoursePage:
    """课程分页列表。"""
    page = course_service.list_courses(
        db,
        user_id=user.id,
        page=pagination.page,
        page_size=pagination.page_size,
        semester_id=semester_id,
        keyword=keyword,
    )
    return CoursePage.model_validate(page.model_dump())


@router.post(
    "",
    response_model=CourseOut,
    status_code=status.HTTP_201_CREATED,
    summary="创建课程",
    responses={
        400: {"description": "参数校验失败"},
        404: {"description": "学期不存在"},
        409: {"description": "该学期下课程名重复"},
    },
)
def create_course(db: DbSession, user: CurrentUserDep, payload: CourseCreate) -> CourseOut:
    """创建课程。"""
    return course_service.create_course(db, user_id=user.id, payload=payload)


@router.get(
    "/{course_id}",
    response_model=CourseOut,
    summary="课程详情",
    responses={404: {"description": "课程不存在"}},
)
def get_course(db: DbSession, user: CurrentUserDep, course_id: str) -> CourseOut:
    """课程详情。"""
    return course_service.get_course(db, user_id=user.id, course_id=course_id)


@router.patch(
    "/{course_id}",
    response_model=CourseOut,
    summary="更新课程（部分字段）",
    description="不支持跨学期移动：请求体不含 semester_id。",
    responses={
        400: {"description": "参数校验失败"},
        404: {"description": "课程不存在"},
        409: {"description": "该学期下课程名重复"},
    },
)
def update_course(
    db: DbSession,
    user: CurrentUserDep,
    course_id: str,
    payload: CourseUpdate,
) -> CourseOut:
    """部分更新课程。"""
    return course_service.update_course(db, user_id=user.id, course_id=course_id, payload=payload)


@router.delete(
    "/{course_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="删除课程",
    description="若课程下存在未删除文档，返回 409 且不删除任何数据。",
    responses={
        404: {"description": "课程不存在"},
        409: {"description": "课程下仍有文档"},
    },
)
def delete_course(db: DbSession, user: CurrentUserDep, course_id: str) -> Response:
    """删除课程。"""
    course_service.delete_course(db, user_id=user.id, course_id=course_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


__all__ = ["router"]
