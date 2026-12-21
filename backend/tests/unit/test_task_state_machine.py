"""处理任务状态机测试。

覆盖（任务要求第 13 项与第 15 项）：
- 合法状态转换：queued → running → succeeded / failed / canceled
- 非法转换被拒绝（终态不可回退）
- 记录开始/结束时间
- 错误信息脱敏保存
- 有限重试（新建任务、attempt 递增）
- 防止重复任务（同版本并发去重）
- 失败后恢复
- 服务异常退出后的状态恢复（重启自检）
- 幂等性
- 资料删除后不会被错误恢复为可检索
"""

from __future__ import annotations

import pytest
from app.core import constants as C
from app.core.exceptions import TaskConflictError, TaskNotFoundError, ValidationFailedError
from app.models import Document, DocumentVersion, ProcessingTask
from app.services import task_service
from sqlalchemy import select
from sqlalchemy.orm import Session

pytestmark = pytest.mark.unit


def _make_version(
    session: Session,
    *,
    user_id: str = C.DEFAULT_USER_ID,
    status: str = C.DocumentStatus.PENDING.value,
    suffix: str = "1",
) -> DocumentVersion:
    """构造一个可挂任务的版本（含学期/课程/文档）。"""
    from app.models import Course, Semester

    semester = Semester(
        user_id=user_id,
        name=f"任务测试学期-{suffix}",
        academic_year="2024-2025",
        term_no=1,
    )
    session.add(semester)
    session.flush()
    course = Course(user_id=user_id, semester_id=semester.id, name=f"课程-{suffix}")
    session.add(course)
    session.flush()
    document = Document(user_id=user_id, course_id=course.id, title=f"文档-{suffix}")
    session.add(document)
    session.flush()
    version = DocumentVersion(
        user_id=user_id,
        document_id=document.id,
        version_no=1,
        file_name="x.pdf",
        file_path="documents/aa/x.pdf",
        file_ext="pdf",
        file_size=100,
        sha256=(suffix * 64)[:64],
        status=status,
    )
    session.add(version)
    session.flush()
    document.current_version_id = version.id
    session.flush()
    return version


class TestEnqueue:
    """任务入队与去重。"""

    def test_enqueue_creates_queued_task(self, db_session: Session) -> None:
        """新建任务为 `queued`，`attempt=1`，`progress=0`。"""
        version = _make_version(db_session)
        task = task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        assert task.status == C.TaskStatus.QUEUED.value
        assert task.attempt == 1
        assert task.progress == 0
        assert task.started_at is None
        assert task.finished_at is None
        assert task.id.startswith("task_")

    def test_duplicate_active_task_rejected(self, db_session: Session) -> None:
        """★ 同一版本已有非终态任务 → 拒绝（防重复处理）。"""
        version = _make_version(db_session)
        task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        with pytest.raises(TaskConflictError):
            task_service.enqueue_ingest_task(
                db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
            )

    def test_new_task_allowed_after_terminal(self, db_session: Session) -> None:
        """★ 前一个任务进入终态后，允许再入队（attempt 递增）。"""
        version = _make_version(db_session)
        first = task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        task_service.start_task(db_session, task_id=first.id, user_id=C.DEFAULT_USER_ID)
        task_service.fail_task(
            db_session,
            task_id=first.id,
            user_id=C.DEFAULT_USER_ID,
            error_code="PARSE_NO_TEXT_LAYER",
            error_message="无文本层",
        )
        second = task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        assert second.id != first.id
        assert second.attempt == 2


class TestTransitions:
    """状态转换合法性。"""

    def test_happy_path_queued_to_succeeded(self, db_session: Session) -> None:
        """★ queued → running → succeeded，且时间戳齐全。"""
        version = _make_version(db_session)
        task = task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )

        started = task_service.start_task(db_session, task_id=task.id, user_id=C.DEFAULT_USER_ID)
        assert started.status == C.TaskStatus.RUNNING.value
        assert started.started_at is not None
        assert started.stage == C.TaskStage.PARSE.value

        done = task_service.succeed_task(
            db_session, task_id=task.id, user_id=C.DEFAULT_USER_ID, meta={"chunk_count": 12}
        )
        assert done.status == C.TaskStatus.SUCCEEDED.value
        assert done.progress == 100
        assert done.stage == C.TaskStage.PERSIST.value
        assert done.finished_at is not None

    def test_fail_records_error_and_time(self, db_session: Session) -> None:
        """★ 失败记录错误码与结束时间。"""
        version = _make_version(db_session)
        task = task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        task_service.start_task(db_session, task_id=task.id, user_id=C.DEFAULT_USER_ID)
        failed = task_service.fail_task(
            db_session,
            task_id=task.id,
            user_id=C.DEFAULT_USER_ID,
            error_code="PARSE_ENCRYPTED",
            error_message="该 PDF 已加密",
        )
        assert failed.status == C.TaskStatus.FAILED.value
        assert failed.error_code == "PARSE_ENCRYPTED"
        assert failed.error_message == "该 PDF 已加密"
        assert failed.finished_at is not None

    def test_cancel_from_queued(self, db_session: Session) -> None:
        """queued → canceled 合法。"""
        version = _make_version(db_session)
        task = task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        canceled = task_service.cancel_task(
            db_session, task_id=task.id, user_id=C.DEFAULT_USER_ID, reason="user_canceled"
        )
        assert canceled.status == C.TaskStatus.CANCELED.value

    def test_terminal_cannot_restart(self, db_session: Session) -> None:
        """★ 终态不可回退（审计完整性）。"""
        version = _make_version(db_session)
        task = task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        task_service.start_task(db_session, task_id=task.id, user_id=C.DEFAULT_USER_ID)
        task_service.succeed_task(db_session, task_id=task.id, user_id=C.DEFAULT_USER_ID)

        with pytest.raises(TaskConflictError, match="不允许"):
            task_service.start_task(db_session, task_id=task.id, user_id=C.DEFAULT_USER_ID)

    def test_cannot_skip_to_succeeded_from_queued(self, db_session: Session) -> None:
        """★ queued 不能直接 succeeded（必须经过 running）。"""
        version = _make_version(db_session)
        task = task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        with pytest.raises(TaskConflictError):
            task_service.succeed_task(db_session, task_id=task.id, user_id=C.DEFAULT_USER_ID)

    def test_progress_requires_running(self, db_session: Session) -> None:
        """只有 running 可更新进度。"""
        version = _make_version(db_session)
        task = task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        with pytest.raises(TaskConflictError):
            task_service.update_progress(
                db_session, task_id=task.id, user_id=C.DEFAULT_USER_ID, progress=50
            )

    def test_progress_bounds(self, db_session: Session) -> None:
        """进度必须在 0~100。"""
        version = _make_version(db_session)
        task = task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        task_service.start_task(db_session, task_id=task.id, user_id=C.DEFAULT_USER_ID)
        with pytest.raises(ValidationFailedError):
            task_service.update_progress(
                db_session, task_id=task.id, user_id=C.DEFAULT_USER_ID, progress=101
            )

    def test_progress_and_stage_update(self, db_session: Session) -> None:
        """阶段与进度可推进。"""
        version = _make_version(db_session)
        task = task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        task_service.start_task(db_session, task_id=task.id, user_id=C.DEFAULT_USER_ID)
        updated = task_service.update_progress(
            db_session,
            task_id=task.id,
            user_id=C.DEFAULT_USER_ID,
            stage=C.TaskStage.EMBED,
            progress=65,
            meta={"chunk_count": 342},
        )
        assert updated.stage == C.TaskStage.EMBED.value
        assert updated.progress == 65
        assert "342" in (updated.meta_json or "")

    def test_missing_task_raises_not_found(self, db_session: Session) -> None:
        """任务不存在 → `TaskNotFoundError`（404）。"""
        with pytest.raises(TaskNotFoundError):
            task_service.start_task(db_session, task_id="task_not_exist", user_id=C.DEFAULT_USER_ID)


class TestRetry:
    """有限重试。"""

    def test_retry_creates_new_task(self, db_session: Session) -> None:
        """★ 重试**新建**任务（不复用），attempt 递增。"""
        version = _make_version(db_session)
        task = task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        task_service.start_task(db_session, task_id=task.id, user_id=C.DEFAULT_USER_ID)
        task_service.fail_task(
            db_session,
            task_id=task.id,
            user_id=C.DEFAULT_USER_ID,
            error_code="EMBEDDING_MODEL_UNAVAILABLE",
            error_message="模型未就绪",
        )

        retried = task_service.retry_task(db_session, task_id=task.id, user_id=C.DEFAULT_USER_ID)
        assert retried.id != task.id
        assert retried.status == C.TaskStatus.QUEUED.value
        assert retried.attempt == 2

    def test_cannot_retry_succeeded_task(self, db_session: Session) -> None:
        """★ 只有 failed 可重试。"""
        version = _make_version(db_session)
        task = task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        task_service.start_task(db_session, task_id=task.id, user_id=C.DEFAULT_USER_ID)
        task_service.succeed_task(db_session, task_id=task.id, user_id=C.DEFAULT_USER_ID)
        with pytest.raises(TaskConflictError, match="只有 failed"):
            task_service.retry_task(db_session, task_id=task.id, user_id=C.DEFAULT_USER_ID)

    def test_cannot_retry_queued_task(self, db_session: Session) -> None:
        """未失败的任务不能重试（否则会产生重复任务）。"""
        version = _make_version(db_session)
        task = task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        with pytest.raises(TaskConflictError):
            task_service.retry_task(db_session, task_id=task.id, user_id=C.DEFAULT_USER_ID)


class TestCancelActive:
    """批量取消（文档删除时）。"""

    def test_cancel_active_tasks_by_version(self, db_session: Session) -> None:
        """★ 取消指定版本下所有非终态任务。"""
        version = _make_version(db_session)
        task = task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        count = task_service.cancel_active_tasks(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            version_ids=[version.id],
            reason="document_deleted",
        )
        assert count == 1
        db_session.refresh(task)
        assert task.status == C.TaskStatus.CANCELED.value
        assert task.error_message == "document_deleted"

    def test_cancel_does_not_touch_terminal_tasks(self, db_session: Session) -> None:
        """已成功的任务不被取消。"""
        version = _make_version(db_session)
        task = task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        task_service.start_task(db_session, task_id=task.id, user_id=C.DEFAULT_USER_ID)
        task_service.succeed_task(db_session, task_id=task.id, user_id=C.DEFAULT_USER_ID)

        count = task_service.cancel_active_tasks(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            version_ids=[version.id],
            reason="document_deleted",
        )
        assert count == 0
        db_session.refresh(task)
        assert task.status == C.TaskStatus.SUCCEEDED.value

    def test_cancel_empty_list_is_noop(self, db_session: Session) -> None:
        """空版本列表 → 0，不报错。"""
        assert (
            task_service.cancel_active_tasks(
                db_session, user_id=C.DEFAULT_USER_ID, version_ids=[], reason="x"
            )
            == 0
        )


class TestRestartRecovery:
    """重启自检（03 §9.6）。"""

    def test_recovery_marks_stale_tasks_failed(self, db_session: Session) -> None:
        """★ 僵尸任务被标记为 failed，版本也被标记 failed。"""
        version = _make_version(db_session, status=C.DocumentStatus.EMBEDDING.value)
        task = task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        task_service.start_task(db_session, task_id=task.id, user_id=C.DEFAULT_USER_ID)

        report = task_service.recover_interrupted_tasks(db_session)
        assert report.interrupted_tasks == 1
        assert report.affected_versions == 1

        db_session.refresh(task)
        assert task.status == C.TaskStatus.FAILED.value
        assert task.error_code == task_service.ERROR_INTERRUPTED

        db_session.refresh(version)
        assert version.status == C.DocumentStatus.FAILED.value
        assert version.error_message == task_service.MESSAGE_INTERRUPTED

    def test_recovery_cleans_residual_chunks(self, db_session: Session) -> None:
        """★ 清理该版本的残留文本块（保证失败无残留）。"""
        from app.models import Chunk

        version = _make_version(db_session, status=C.DocumentStatus.CHUNKING.value)
        task = task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        task_service.start_task(db_session, task_id=task.id, user_id=C.DEFAULT_USER_ID)

        parent = Chunk(
            id="aaaaaaaa_00000_parent",
            user_id=C.DEFAULT_USER_ID,
            version_id=version.id,
            parent_id=None,
            chunk_index=0,
            chunk_type="parent",
            content="父块内容",
            char_count=5,
            content_hash="f" * 64,
        )
        child = Chunk(
            id="aaaaaaaa_00001_child",
            user_id=C.DEFAULT_USER_ID,
            version_id=version.id,
            parent_id=parent.id,
            chunk_index=1,
            chunk_type="child",
            content="子块内容",
            char_count=5,
            content_hash="g" * 64,
        )
        db_session.add_all([parent, child])
        db_session.flush()

        report = task_service.recover_interrupted_tasks(db_session)
        assert report.cleaned_chunks == 2
        remaining = db_session.scalars(select(Chunk).where(Chunk.version_id == version.id)).all()
        assert remaining == []

    def test_recovery_idempotent(self, db_session: Session) -> None:
        """★ 重复执行恢复不报错（第二次无可恢复项）。"""
        version = _make_version(db_session, status=C.DocumentStatus.PARSING.value)
        task = task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        task_service.start_task(db_session, task_id=task.id, user_id=C.DEFAULT_USER_ID)

        first = task_service.recover_interrupted_tasks(db_session)
        second = task_service.recover_interrupted_tasks(db_session)
        assert first.interrupted_tasks == 1
        assert second.interrupted_tasks == 0

    def test_recovery_does_not_touch_succeeded(self, db_session: Session) -> None:
        """已成功的任务不被恢复逻辑改写。"""
        version = _make_version(db_session, status=C.DocumentStatus.READY.value)
        task = task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        task_service.start_task(db_session, task_id=task.id, user_id=C.DEFAULT_USER_ID)
        task_service.succeed_task(db_session, task_id=task.id, user_id=C.DEFAULT_USER_ID)

        report = task_service.recover_interrupted_tasks(db_session)
        assert report.interrupted_tasks == 0
        db_session.refresh(task)
        assert task.status == C.TaskStatus.SUCCEEDED.value
        db_session.refresh(version)
        assert version.status == C.DocumentStatus.READY.value

    def test_recovery_keeps_canceled_status(self, db_session: Session) -> None:
        """★ 已取消的任务（如文档已删除）不会被恢复为可重试状态。"""
        version = _make_version(db_session, status=C.DocumentStatus.PENDING.value)
        task = task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        task_service.cancel_task(
            db_session, task_id=task.id, user_id=C.DEFAULT_USER_ID, reason="document_deleted"
        )

        report = task_service.recover_interrupted_tasks(db_session)
        assert report.interrupted_tasks == 0
        db_session.refresh(task)
        assert task.status == C.TaskStatus.CANCELED.value

    def test_auto_retry_creates_new_task(self, db_session: Session) -> None:
        """★ `auto_retry=True` 时自动重试（默认关闭）。"""
        version = _make_version(db_session, status=C.DocumentStatus.PARSING.value)
        task = task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        task_service.start_task(db_session, task_id=task.id, user_id=C.DEFAULT_USER_ID)

        report = task_service.recover_interrupted_tasks(db_session, auto_retry=True)
        assert report.retried_tasks == 1

        active = db_session.scalars(
            select(ProcessingTask).where(
                ProcessingTask.version_id == version.id,
                ProcessingTask.status == C.TaskStatus.QUEUED.value,
            )
        ).all()
        assert len(active) == 1

    def test_count_interrupted(self, db_session: Session) -> None:
        """统计遗留任务数（健康检查用）。"""
        version = _make_version(db_session)
        task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        assert task_service.count_interrupted_tasks(db_session) == 1


class TestTaskIsolation:
    """任务归属隔离。"""

    def test_task_not_visible_to_other_user(self, db_session: Session, second_user: object) -> None:
        """★ 跨用户查询任务 → 404。"""
        version = _make_version(db_session)
        task = task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        other_id = second_user.id
        with pytest.raises(TaskNotFoundError):
            task_service.get_task(db_session, user_id=other_id, task_id=task.id)
