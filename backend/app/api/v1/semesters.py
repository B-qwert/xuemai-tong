"""学期管理路由。

严格对齐 `docs/contracts/openapi.yaml` 的 `/api/v1/semesters*`：
- `GET    /semesters`        列表（分页 + keyword）
- `POST   /semesters`        创建（201）
- `GET    /semesters/{id}`   详情
- `PATCH  /semesters/{id}`   部分更新
- `DELETE /semesters/{id}`   删除（204；有课程时 409）

★ 路由层只做参数校验与响应组装，业务规则在 `services/semester_service.py`。
"""

from __future__ import annotations

from typing import Annotated

from app.api.deps import CurrentUserDep, DbSession, Pagination
from app.schemas.semester import SemesterCreate, SemesterOut, SemesterPage, SemesterUpdate
from app.services import semester_service
from fastapi import APIRouter, Query, Response, status

router = APIRouter(prefix="/semesters", tags=["semesters"])


@router.get(
    "",
    response_model=SemesterPage,
    summary="学期列表",
    description="按 start_date 倒序、term_no 倒序分页返回当前用户的学期。",
)
def list_semesters(
    db: DbSession,
    user: CurrentUserDep,
    pagination: Pagination,
    keyword: Annotated[str | None, Query(description="按名称模糊搜索")] = None,
) -> SemesterPage:
    """学期分页列表。"""
    page = semester_service.list_semesters(
        db,
        user_id=user.id,
        page=pagination.page,
        page_size=pagination.page_size,
        keyword=keyword,
    )
    return SemesterPage.model_validate(page.model_dump())


@router.post(
    "",
    response_model=SemesterOut,
    status_code=status.HTTP_201_CREATED,
    summary="创建学期",
    responses={
        400: {"description": "参数校验失败"},
        409: {"description": "学期名称已存在"},
    },
)
def create_semester(
    db: DbSession,
    user: CurrentUserDep,
    payload: SemesterCreate,
) -> SemesterOut:
    """创建学期。"""
    return semester_service.create_semester(db, user_id=user.id, payload=payload)


@router.get(
    "/{semester_id}",
    response_model=SemesterOut,
    summary="学期详情",
    responses={404: {"description": "学期不存在"}},
)
def get_semester(db: DbSession, user: CurrentUserDep, semester_id: str) -> SemesterOut:
    """学期详情（含课程数与未删除文档数）。"""
    return semester_service.get_semester(db, user_id=user.id, semester_id=semester_id)


@router.patch(
    "/{semester_id}",
    response_model=SemesterOut,
    summary="更新学期（部分字段）",
    responses={
        400: {"description": "参数校验失败"},
        404: {"description": "学期不存在"},
        409: {"description": "学期名称已存在"},
    },
)
def update_semester(
    db: DbSession,
    user: CurrentUserDep,
    semester_id: str,
    payload: SemesterUpdate,
) -> SemesterOut:
    """部分更新学期。"""
    return semester_service.update_semester(
        db, user_id=user.id, semester_id=semester_id, payload=payload
    )


@router.delete(
    "/{semester_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="删除学期",
    description="若学期下存在课程，返回 409 且不删除任何数据。",
    responses={
        404: {"description": "学期不存在"},
        409: {"description": "学期下仍有课程"},
    },
)
def delete_semester(db: DbSession, user: CurrentUserDep, semester_id: str) -> Response:
    """删除学期。"""
    semester_service.delete_semester(db, user_id=user.id, semester_id=semester_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


__all__ = ["router"]
