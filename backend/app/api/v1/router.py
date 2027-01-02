"""API v1 路由汇总（阶段七统一集成后的实际注册清单）。

已注册的组：
- `health` / `system`：健康、统计、只读设置；
- `semesters` / `courses`：学期、课程 CRUD；
- `documents` / `tasks`：资料、版本、分块、重建、任务；
- `search`：真实 Vector/BM25/Hybrid 检索；
- `chat` / `sessions` / `citation_router` / `graph`：问答与 SSE、会话/消息、
  引用详情与按资料引用、图谱/概念/时间线/关系；`/agent/runs/{run_id}` 也在
  `sessions.py` 注册。

OpenAPI 仍有但本 router **未注册**的路径：`/auth/*`（本地默认单用户）与
`/documents/{id}/diff`（版本差异比较）。不得伪造这些响应。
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
    study_sites,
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
api_router.include_router(study_sites.router)

__all__ = ["api_router"]
