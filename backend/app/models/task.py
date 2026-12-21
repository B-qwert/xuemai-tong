"""`processing_tasks` 表 —— 文档处理任务。

对应 `docs/architecture/03-database-design.md` §3.15，以及：
- §9.3 入库事务边界
- §9.6 系统重启后的未完成任务恢复（★ 硬约束）
- 07 §3.5.1 状态机：`queued → running → succeeded | failed | canceled`

★ 与版本状态的关系：
   `processing_tasks.status` 是**任务**视角，`document_versions.status` 是**数据**视角。
   两者必须一起推进，但**不共享枚举**：任务的 `running` 对应版本的
   `parsing`/`chunking`/`embedding`，由 `stage` 字段区分具体阶段。

★ 幂等与并发（本阶段实现数据库侧约束）：
   - 同一 `version_id` 同一时刻只允许一个非终态任务（由 service 层检查 +
     部分唯一索引 `ux_tasks_active_version` 兜底）。
   - 任务终态不可再转换（重试**新建**任务，`attempt` 递增）。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import (
    LEN_ID,
    LEN_NOTE,
    LEN_ULID_ID,
    Base,
    enum_check,
    iso_now_column,
    iso_nullable_column,
)

if TYPE_CHECKING:
    from app.models.document import DocumentVersion

#: 任务类型枚举（与 openapi `TaskType` 一致）
TASK_TYPES: tuple[str, ...] = ("ingest", "reindex", "concept_extract", "graph_build")
#: 任务状态枚举（与 openapi `TaskStatus` 一致）
TASK_STATUSES: tuple[str, ...] = ("queued", "running", "succeeded", "failed", "canceled")
#: 任务阶段枚举（与 openapi `TaskStage` 一致）
TASK_STAGES: tuple[str, ...] = ("parse", "clean", "chunk", "embed", "persist")

#: 非终态状态（用于启动自检与并发去重）
ACTIVE_TASK_STATUSES: tuple[str, ...] = ("queued", "running")


class ProcessingTask(Base):
    """文档处理任务。

    Attributes:
        id: 主键，格式 `task_<ulid>`。
        user_id: 归属用户（冗余列）。
        version_id: 目标版本（`ON DELETE CASCADE`）。
        task_type: 任务类型。
        status: 任务状态。
        stage: 当前阶段（`parse`/`clean`/`chunk`/`embed`/`persist`）。
        progress: 进度百分比 0~100。
        attempt: 尝试次数（从 1 起）。
        error_code: 错误码，如 `PARSE_ENCRYPTED`。
        error_message: 错误描述（**脱敏**）。
        meta_json: 附加信息 JSON（chunk 数、耗时等）。
        created_at: 创建时间。
        started_at: 开始时间。
        finished_at: 结束时间。
    """

    __tablename__ = "processing_tasks"

    id: Mapped[str] = mapped_column(String(LEN_ULID_ID), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(LEN_ID), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    version_id: Mapped[str] = mapped_column(
        String(LEN_ID), ForeignKey("document_versions.id", ondelete="CASCADE"), nullable=False
    )
    task_type: Mapped[str] = mapped_column(
        String(20), nullable=False, default="ingest", server_default="ingest"
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="queued", server_default="queued"
    )
    stage: Mapped[str | None] = mapped_column(String(20), nullable=True)
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    error_code: Mapped[str | None] = mapped_column(String(LEN_NOTE), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(LEN_NOTE), nullable=True)
    meta_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = iso_now_column()
    started_at: Mapped[str | None] = iso_nullable_column()
    finished_at: Mapped[str | None] = iso_nullable_column()

    version: Mapped[DocumentVersion] = relationship(back_populates="tasks", lazy="raise")

    __table_args__ = (
        enum_check("ck_tasks_task_type", "task_type", TASK_TYPES),
        enum_check("ck_tasks_status", "status", TASK_STATUSES),
        CheckConstraint(
            "stage IS NULL OR stage IN ('parse', 'clean', 'chunk', 'embed', 'persist')",
            name="ck_tasks_stage",
        ),
        CheckConstraint("progress BETWEEN 0 AND 100", name="ck_tasks_progress"),
        CheckConstraint("attempt >= 1", name="ck_tasks_attempt"),
        Index("ix_tasks_version", "version_id", "created_at"),
        Index("ix_tasks_status", "status"),
        Index("ix_tasks_user", "user_id"),
        # ★ 并发兜底：同一版本同一时刻最多一个非终态任务。
        #   部分唯一索引在 SQLite 中受支持（WHERE 子句索引）。
        Index(
            "ux_tasks_active_version",
            "version_id",
            unique=True,
            sqlite_where=text("status IN ('queued', 'running')"),
        ),
    )

    @property
    def is_terminal(self) -> bool:
        """是否处于终态。"""
        return self.status in {"succeeded", "failed", "canceled"}


__all__ = [
    "ACTIVE_TASK_STATUSES",
    "TASK_STAGES",
    "TASK_STATUSES",
    "TASK_TYPES",
    "ProcessingTask",
]
