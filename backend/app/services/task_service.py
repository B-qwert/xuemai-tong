"""处理任务业务服务：状态机、重试、并发去重、重启恢复。

设计依据：
- `docs/architecture/03-database-design.md` §3.15 / §9.3 / §9.6（重启恢复）
- `docs/architecture/07-api-contract.md` §3.5（状态机与 stage）

★ 状态机（07 §3.5.1）：
   `queued → running → succeeded | failed | canceled`
   - 终态（`succeeded`/`failed`/`canceled`）**不可再转换**；
     重试是**新建**任务（`attempt` 递增），不是复用旧任务。
   - 非法转换抛 `TaskConflictError`（409），并在消息中给出当前状态。

★ 并发去重：
   同一 `version_id` 同一时刻只允许一个非终态任务。
   - service 层先查（给出友好错误）
   - 数据库部分唯一索引 `ux_tasks_active_version` 兜底（防并发竞态）

★ 重启恢复（§9.6）：
   单进程部署下，启动时不可能存在活跃 worker，因此把所有 `queued`/`running`
   任务视为中断：
   1. 清理该版本残留 chunks（SQLite 侧）
   2. 任务 → `failed`，`error_code=interrupted_by_restart`
   3. 版本 → `failed`，`error_message=interrupted_by_restart`
   4. 可选自动重试（默认关闭，见 `AUTO_RETRY_ON_STARTUP`）
   Chroma 侧清理由向量索引层负责（本阶段未实现向量流水线）。

★ 幂等：
   `enqueue_ingest_task` 若发现同版本已有非终态任务，直接抛冲突而不是新建，
   因此重复调用不会产生重复任务。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import constants as C
from app.core.exceptions import (
    TaskConflictError,
    TaskNotFoundError,
    ValidationFailedError,
)
from app.core.logging import get_logger
from app.models import Document, DocumentVersion, ProcessingTask
from app.schemas.common import Page
from app.schemas.document import TaskBrief
from app.schemas.task import TaskOut
from app.utils.ids import make_prefixed_id
from app.utils.time import utc_now_iso

logger = get_logger(__name__)

#: 重启中断的固定错误码（写入 `processing_tasks.error_code`）
ERROR_INTERRUPTED = "interrupted_by_restart"
#: 重启中断的固定错误描述（写入版本 `error_message`，**脱敏**）
MESSAGE_INTERRUPTED = "任务因服务重启被中断，请重试"


@dataclass(frozen=True)
class RecoveryReport:
    """重启恢复的结果统计。

    Attributes:
        interrupted_tasks: 被标记为 failed 的任务数。
        affected_versions: 受影响的版本数。
        cleaned_chunks: 清理的文本块数。
        retried_tasks: 自动重试的任务数（默认 0）。
    """

    interrupted_tasks: int = 0
    affected_versions: int = 0
    cleaned_chunks: int = 0
    retried_tasks: int = 0


def _get_task(session: Session, task_id: str, user_id: str) -> ProcessingTask:
    """按 ID + 用户取任务；不存在或不属于该用户 → 404。"""
    task = session.scalar(
        select(ProcessingTask).where(
            ProcessingTask.id == task_id, ProcessingTask.user_id == user_id
        )
    )
    if task is None:
        raise TaskNotFoundError(details={"task_id": task_id})
    return task


def find_active_task(session: Session, version_id: str) -> ProcessingTask | None:
    """查找某版本当前的非终态任务（`queued` / `running`）。"""
    return session.scalar(
        select(ProcessingTask).where(
            ProcessingTask.version_id == version_id,
            ProcessingTask.status.in_(("queued", "running")),
        )
    )


def enqueue_ingest_task(
    session: Session,
    *,
    user_id: str,
    version_id: str,
    task_type: C.TaskType = C.TaskType.INGEST,
) -> ProcessingTask:
    """创建一个排队中的入库/重建任务（幂等：同版本已有非终态任务则冲突）。

    Args:
        session: 数据库会话。
        user_id: 当前用户 ID。
        version_id: 目标版本 ID。
        task_type: 任务类型。

    Returns:
        新建的任务。

    Raises:
        TaskConflictError: 该版本已有进行中的任务（409）。
    """
    active = session.scalar(
        select(ProcessingTask).where(
            ProcessingTask.version_id == version_id,
            ProcessingTask.status.in_(("queued", "running")),
        )
    )
    if active is not None:
        raise TaskConflictError(
            "该版本已有进行中的处理任务，请等待其完成",
            details={"task_id": active.id, "version_id": version_id, "status": active.status},
        )

    attempt = 1
    last_attempt = session.scalar(
        select(func.max(ProcessingTask.attempt)).where(ProcessingTask.version_id == version_id)
    )
    if last_attempt is not None:
        attempt = int(last_attempt) + 1

    task = ProcessingTask(
        id=make_prefixed_id("task"),
        user_id=user_id,
        version_id=version_id,
        task_type=task_type.value,
        status=C.TaskStatus.QUEUED.value,
        progress=0,
        attempt=attempt,
        created_at=utc_now_iso(),
    )
    session.add(task)
    try:
        session.flush()
    except IntegrityError as exc:
        # ★ 数据库部分唯一索引兜底：并发创建时只有一方成功
        session.rollback()
        raise TaskConflictError(
            "该版本已有进行中的处理任务（并发冲突）",
            details={"version_id": version_id},
        ) from exc

    logger.info("任务已入队 id=%s version=%s type=%s", task.id, version_id, task_type.value)
    return task


def to_brief(task: ProcessingTask) -> TaskBrief:
    """把任务转为契约 `TaskBrief`。"""
    return TaskBrief(
        id=task.id,
        status=task.status,
        stage=task.stage,
        progress=task.progress,
    )


def to_out(task: ProcessingTask, *, document_id: str | None = None) -> TaskOut:
    """把任务转为契约 `Task`。"""
    meta: dict[str, Any] | None = None
    if task.meta_json:
        try:
            parsed = json.loads(task.meta_json)
            if isinstance(parsed, dict):
                meta = parsed
        except json.JSONDecodeError:
            logger.warning("任务 meta_json 无法解析 id=%s", task.id)

    return TaskOut(
        id=task.id,
        version_id=task.version_id,
        document_id=document_id,
        task_type=task.task_type,  # type: ignore[arg-type]
        status=task.status,  # type: ignore[arg-type]
        stage=task.stage,  # type: ignore[arg-type]
        progress=task.progress,
        attempt=task.attempt,
        error_code=task.error_code,
        error_message=task.error_message,
        meta=meta,
        created_at=task.created_at,
        started_at=task.started_at,
        finished_at=task.finished_at,
    )


def get_task(session: Session, *, user_id: str, task_id: str) -> TaskOut:
    """查询任务详情。

    Raises:
        TaskNotFoundError: 不存在或不属于当前用户。
    """
    task = _get_task(session, task_id, user_id)
    document_id = session.scalar(
        select(DocumentVersion.document_id).where(DocumentVersion.id == task.version_id)
    )
    return to_out(task, document_id=document_id)


def list_document_tasks(
    session: Session,
    *,
    user_id: str,
    document_id: str,
    page: int,
    page_size: int,
) -> Page[TaskOut]:
    """文档的处理任务列表（按 created_at 倒序）。

    Raises:
        DocumentNotFoundError: 文档不存在或不属于当前用户。
    """
    from app.core.exceptions import DocumentNotFoundError

    document = session.scalar(
        select(Document).where(Document.id == document_id, Document.user_id == user_id)
    )
    if document is None:
        raise DocumentNotFoundError(details={"document_id": document_id})

    version_ids = list(
        session.scalars(
            select(DocumentVersion.id).where(DocumentVersion.document_id == document.id)
        ).all()
    )
    if not version_ids:
        return Page.build([], total=0, page=page, page_size=page_size)

    filters = [
        ProcessingTask.version_id.in_(version_ids),
        ProcessingTask.user_id == user_id,
    ]
    total = session.scalar(select(func.count(ProcessingTask.id)).where(*filters)) or 0
    rows = session.scalars(
        select(ProcessingTask)
        .where(*filters)
        .order_by(ProcessingTask.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    return Page.build(
        [to_out(row, document_id=document.id) for row in rows],
        total=int(total),
        page=page,
        page_size=page_size,
    )


# ---------------------------------------------------------------------------
# 状态机
# ---------------------------------------------------------------------------


def _assert_transition(task: ProcessingTask, target: C.TaskStatus) -> None:
    """校验任务状态转换是否合法。

    Raises:
        TaskConflictError: 非法转换。
    """
    current = C.TaskStatus(task.status)
    allowed = C.TASK_STATUS_TRANSITIONS.get(current, frozenset())
    if target not in allowed:
        raise TaskConflictError(
            f"任务状态不允许从 {current.value} 转换为 {target.value}",
            details={
                "task_id": task.id,
                "from": current.value,
                "to": target.value,
                "allowed": sorted(item.value for item in allowed),
            },
        )


def start_task(
    session: Session,
    *,
    task_id: str,
    user_id: str,
    stage: C.TaskStage = C.TaskStage.PARSE,
) -> ProcessingTask:
    """把任务从 queued 推进到 running，并记录开始时间。

    Raises:
        TaskNotFoundError: 任务不存在或不属于当前用户。
        TaskConflictError: 状态不允许转换。
    """
    task = _get_task(session, task_id, user_id)
    _assert_transition(task, C.TaskStatus.RUNNING)
    task.status = C.TaskStatus.RUNNING.value
    task.stage = stage.value
    task.started_at = utc_now_iso()
    task.progress = max(task.progress, 1)
    session.flush()
    logger.info("任务开始 id=%s stage=%s", task.id, stage.value)
    return task


def update_progress(
    session: Session,
    *,
    task_id: str,
    user_id: str,
    stage: C.TaskStage | None = None,
    progress: int | None = None,
    meta: dict[str, Any] | None = None,
) -> ProcessingTask:
    """更新任务阶段与进度（仅 running 状态可更新）。

    Raises:
        TaskNotFoundError: 任务不存在或不属于当前用户。
        ValidationFailedError: 进度越界。
        TaskConflictError: 任务不在 running 状态。
    """
    task = _get_task(session, task_id, user_id)
    if task.status != C.TaskStatus.RUNNING.value:
        raise TaskConflictError(
            "只有 running 状态的任务可以更新进度",
            details={"task_id": task.id, "status": task.status},
        )
    if progress is not None:
        if progress < 0 or progress > 100:
            raise ValidationFailedError(
                "进度必须在 0~100 之间",
                details={"field": "progress", "received": progress},
            )
        task.progress = progress
    if stage is not None:
        task.stage = stage.value
    if meta is not None:
        task.meta_json = json.dumps(meta, ensure_ascii=False, sort_keys=True)
    session.flush()
    return task


def succeed_task(
    session: Session,
    *,
    task_id: str,
    user_id: str,
    meta: dict[str, Any] | None = None,
) -> ProcessingTask:
    """把任务标记为 succeeded（进度 100，记录结束时间）。

    Raises:
        TaskNotFoundError / TaskConflictError。
    """
    task = _get_task(session, task_id, user_id)
    _assert_transition(task, C.TaskStatus.SUCCEEDED)
    now = utc_now_iso()
    task.status = C.TaskStatus.SUCCEEDED.value
    task.stage = C.TaskStage.PERSIST.value
    task.progress = 100
    task.finished_at = now
    task.error_code = None
    task.error_message = None
    if meta is not None:
        task.meta_json = json.dumps(meta, ensure_ascii=False, sort_keys=True)
    session.flush()
    logger.info("任务成功 id=%s", task.id)
    return task


def fail_task(
    session: Session,
    *,
    task_id: str,
    user_id: str,
    error_code: str,
    error_message: str,
    meta: dict[str, Any] | None = None,
) -> ProcessingTask:
    """把任务标记为 failed（记录脱敏错误信息）。

    ★ `error_message` 必须已脱敏：**不得**包含文件系统路径或密钥。

    Raises:
        TaskNotFoundError / TaskConflictError。
    """
    task = _get_task(session, task_id, user_id)
    _assert_transition(task, C.TaskStatus.FAILED)
    task.status = C.TaskStatus.FAILED.value
    task.finished_at = utc_now_iso()
    task.error_code = error_code[:100]
    task.error_message = error_message[:500]
    if meta is not None:
        task.meta_json = json.dumps(meta, ensure_ascii=False, sort_keys=True)
    session.flush()
    logger.warning("任务失败 id=%s code=%s", task.id, error_code)
    return task


def cancel_task(
    session: Session, *, task_id: str, user_id: str, reason: str | None = None
) -> ProcessingTask:
    """取消任务（仅非终态可取消）。

    Raises:
        TaskNotFoundError / TaskConflictError。
    """
    task = _get_task(session, task_id, user_id)
    _assert_transition(task, C.TaskStatus.CANCELED)
    task.status = C.TaskStatus.CANCELED.value
    task.finished_at = utc_now_iso()
    if reason:
        task.error_message = reason[:500]
    session.flush()
    logger.info("任务已取消 id=%s", task.id)
    return task


def cancel_active_tasks(
    session: Session,
    *,
    user_id: str,
    version_ids: list[str],
    reason: str,
) -> int:
    """取消若干版本下所有非终态任务（文档删除时调用）。

    Args:
        session: 数据库会话。
        user_id: 当前用户 ID。
        version_ids: 版本 ID 列表。
        reason: 取消原因（写入 `error_message`，需脱敏）。

    Returns:
        取消的任务数。
    """
    if not version_ids:
        return 0
    tasks = session.scalars(
        select(ProcessingTask).where(
            ProcessingTask.version_id.in_(version_ids),
            ProcessingTask.user_id == user_id,
            ProcessingTask.status.in_(("queued", "running")),
        )
    ).all()
    now = utc_now_iso()
    for task in tasks:
        task.status = C.TaskStatus.CANCELED.value
        task.finished_at = now
        task.error_message = reason[:500]
    session.flush()
    if tasks:
        logger.info("已取消 %d 个进行中的任务（原因=%s）", len(tasks), reason)
    return len(tasks)


def retry_task(session: Session, *, task_id: str, user_id: str) -> ProcessingTask:
    """重试失败任务：**新建**任务而不是复用旧任务。

    ★ 为什么新建：终态任务的状态不可回退（保持审计完整性），
      `attempt` 递增体现"这是第几次尝试"。

    Args:
        session: 数据库会话。
        task_id: 原任务 ID。
        user_id: 当前用户 ID。

    Returns:
        新建的任务。

    Raises:
        TaskNotFoundError: 任务不存在或不属于当前用户。
        TaskConflictError: 原任务不是 failed，或该版本已有进行中的任务。
    """
    original = _get_task(session, task_id, user_id)
    if original.status != C.TaskStatus.FAILED.value:
        raise TaskConflictError(
            "只有 failed 状态的任务可以重试",
            details={"task_id": original.id, "status": original.status},
        )

    task = enqueue_ingest_task(
        session,
        user_id=user_id,
        version_id=original.version_id,
        task_type=C.TaskType(original.task_type),
    )
    logger.info("任务已重试 original=%s new=%s", original.id, task.id)
    return task


# ---------------------------------------------------------------------------
# 重启恢复
# ---------------------------------------------------------------------------


def recover_interrupted_tasks(session: Session, *, auto_retry: bool = False) -> RecoveryReport:
    """启动自检：把上次异常退出遗留的非终态任务标记为 failed 并清理残留。

    ★ 单进程部署假设：启动时不可能有活跃 worker，因此所有 `queued`/`running`
      任务都视为中断。若未来改为多进程，必须引入 worker 心跳表。

    Args:
        session: 数据库会话。
        auto_retry: 是否自动重试（默认 False，避免启动即打满 GPU/API）。

    Returns:
        RecoveryReport。
    """
    from app.models import Chunk

    stale = session.scalars(
        select(ProcessingTask).where(ProcessingTask.status.in_(("queued", "running")))
    ).all()
    if not stale:
        return RecoveryReport()

    now = utc_now_iso()
    affected_versions: set[str] = set()
    cleaned_chunks = 0

    for task in stale:
        # 1. 清理该版本残留的文本块（向量由索引层清理，本阶段无向量流水线）
        #    ★ 先计数再删除：`rowcount` 不含 `parent_id` 外键级联删除的子块，
        #      直接用它会让统计偏低。
        version_chunk_count = int(
            session.scalar(select(func.count(Chunk.id)).where(Chunk.version_id == task.version_id))
            or 0
        )
        session.execute(Chunk.__table__.delete().where(Chunk.version_id == task.version_id))
        cleaned_chunks += version_chunk_count

        # 2. 任务 → failed
        task.status = C.TaskStatus.FAILED.value
        task.error_code = ERROR_INTERRUPTED
        task.error_message = MESSAGE_INTERRUPTED
        task.finished_at = now

        # 3. 版本 → failed（避免中间态被误判为可检索）
        version = session.scalar(
            select(DocumentVersion).where(DocumentVersion.id == task.version_id)
        )
        if version is not None and version.status in {
            item.value for item in C.IN_FLIGHT_VERSION_STATUSES
        }:
            version.status = C.DocumentStatus.FAILED.value
            version.error_message = MESSAGE_INTERRUPTED
            version.chunk_count = 0
            version.parent_chunk_count = 0
            affected_versions.add(version.id)

    session.flush()
    logger.warning(
        "启动自检：标记 %d 个中断任务为 failed，影响 %d 个版本，清理 %d 个文本块",
        len(stale),
        len(affected_versions),
        cleaned_chunks,
    )

    retried = 0
    if auto_retry:
        for version_id in sorted(affected_versions):
            version = session.scalar(
                select(DocumentVersion).where(DocumentVersion.id == version_id)
            )
            if version is None:
                continue

            # ★ 重试次数上限（防任务风暴）：
            #   若该版本已尝试过 MAX_AUTO_RETRY_ATTEMPTS 次，不再自动重试。
            #   否则"启动 → 新建 → 再中断 → 再新建"会无限增长。
            attempts_so_far = int(
                session.scalar(
                    select(func.max(ProcessingTask.attempt)).where(
                        ProcessingTask.version_id == version.id
                    )
                )
                or 0
            )
            if attempts_so_far >= C.MAX_AUTO_RETRY_ATTEMPTS:
                logger.warning(
                    "启动自检：版本 %s 已尝试 %d 次（上限 %d），不再自动重试",
                    version.id,
                    attempts_so_far,
                    C.MAX_AUTO_RETRY_ATTEMPTS,
                )
                continue

            version.status = C.DocumentStatus.PENDING.value
            try:
                enqueue_ingest_task(
                    session,
                    user_id=_owner_of(session, version.id),
                    version_id=version.id,
                    task_type=C.TaskType.REINDEX,
                )
                retried += 1
            except TaskConflictError:
                continue

    return RecoveryReport(
        interrupted_tasks=len(stale),
        affected_versions=len(affected_versions),
        cleaned_chunks=cleaned_chunks,
        retried_tasks=retried,
    )


def _owner_of(session: Session, version_id: str) -> str:
    """通过版本 → 文档找到归属用户（供自动重试使用）。"""
    owner = session.scalar(
        select(Document.user_id)
        .join(DocumentVersion, DocumentVersion.document_id == Document.id)
        .where(DocumentVersion.id == version_id)
    )
    if owner is None:
        msg = f"无法确定版本 {version_id} 的归属用户"
        raise TaskNotFoundError(msg)
    return str(owner)


def count_interrupted_tasks(session: Session) -> int:
    """统计遗留的非终态任务数（健康检查用）。"""
    return int(
        session.scalar(
            select(func.count(ProcessingTask.id)).where(
                ProcessingTask.status.in_(("queued", "running"))
            )
        )
        or 0
    )


__all__ = [
    "ERROR_INTERRUPTED",
    "MESSAGE_INTERRUPTED",
    "RecoveryReport",
    "cancel_active_tasks",
    "cancel_task",
    "count_interrupted_tasks",
    "enqueue_ingest_task",
    "fail_task",
    "get_task",
    "list_document_tasks",
    "recover_interrupted_tasks",
    "retry_task",
    "start_task",
    "succeed_task",
    "to_brief",
    "to_out",
    "update_progress",
]
