"""任务相关 Pydantic 模型。

严格对齐 `docs/contracts/openapi.yaml` 的 `Task` / `TaskBrief` / `TaskPage`。
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from app.schemas.common import ApiModel, Page


class TaskOut(ApiModel):
    """任务详情（契约 `Task` = `TaskBrief` + 扩展字段）。"""

    id: str
    status: Literal["queued", "running", "succeeded", "failed", "canceled"]
    stage: Literal["parse", "clean", "chunk", "embed", "persist"] | None = None
    progress: int = Field(ge=0, le=100)
    version_id: str
    document_id: str | None = None
    task_type: Literal["ingest", "reindex", "concept_extract", "graph_build"]
    attempt: int = Field(ge=1)
    error_code: str | None = None
    error_message: str | None = None
    meta: dict[str, Any] | None = None
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None


class TaskPage(Page[TaskOut]):
    """任务分页响应（契约 `TaskPage`）。"""


__all__ = ["TaskOut", "TaskPage"]
