"""API v1 路由汇总。

已实现的模块（阶段六）：
- `health`    : `GET /health`
- `system`    : `GET /system/stats`、`GET /system/settings`
- `semesters` : 学期 CRUD
- `courses`   : 课程 CRUD
- `documents` : 文档列表/上传/详情/更新/删除/版本/下载/块/重建
- `tasks`     : 任务查询与文档任务列表

尚未实现（契约已定义，阶段六不实现，**不得**伪造响应）：
`/search`、`/chat`、`/chat/stream`、`/sessions/*`、`/citations/*`、
`/graph/*`、`/documents/{id}/diff`、`/documents/{id}/citations`、
`/agent/runs/{id}`、`/auth/*`。

★ 契约校验脚本只断言"已实现路径 ⊆ 契约路径"，因此未实现不影响校验通过。
"""

from __future__ import annotations

from app.api.v1 import (
    chat,
    courses,
    documents,
    graph,
    health,
    search,
    semesters,
    sessions,
    system,
    tasks,
)
from fastapi import APIRouter

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(system.router)
api_router.include_router(semesters.router)
api_router.include_router(courses.router)
api_router.include_router(documents.router)
api_router.include_router(tasks.router)
api_router.include_router(search.router)
api_router.include_router(chat.router)
api_router.include_router(sessions.router)
api_router.include_router(sessions.citation_router)
api_router.include_router(graph.router)

__all__ = ["api_router"]
