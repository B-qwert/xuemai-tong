"""处理任务路由。

严格对齐 `docs/contracts/openapi.yaml` 的 `/api/v1/tasks/*` 与
`/api/v1/documents/{document_id}/tasks`。
"""

from __future__ import annotations

from app.api.deps import CurrentUserDep, DbSession, Pagination
from app.schemas.task import TaskOut, TaskPage
from app.services import task_service
from fastapi import APIRouter

router = APIRouter(tags=["tasks"])


@router.get(
    "/tasks/{task_id}",
    response_model=TaskOut,
    summary="查询处理任务状态",
    responses={404: {"description": "任务不存在"}},
)
def get_task(db: DbSession, user: CurrentUserDep, task_id: str) -> TaskOut:
    """任务详情。"""
    return task_service.get_task(db, user_id=user.id, task_id=task_id)


@router.get(
    "/documents/{document_id}/tasks",
    response_model=TaskPage,
    summary="文档的处理任务列表",
    description="按 created_at 倒序分页返回。",
    responses={404: {"description": "文档不存在"}},
)
def list_document_tasks(
    db: DbSession,
    user: CurrentUserDep,
    document_id: str,
    pagination: Pagination,
) -> TaskPage:
    """文档任务列表。"""
    page = task_service.list_document_tasks(
        db,
        user_id=user.id,
        document_id=document_id,
        page=pagination.page,
        page_size=pagination.page_size,
    )
    return TaskPage.model_validate(page.model_dump())


__all__ = ["router"]
