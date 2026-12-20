"""任务状态机与并发专项测试（阶段六第二轮 · 专项复核六）。

覆盖：
- 所有合法状态转换（穷举 `TASK_STATUS_TRANSITIONS`）
- 非法转换拒绝（穷举终态与跳级）
- 重复任务防护（并发领取）
- 重试次数限制
- 重启恢复
- 失败状态保留
- 资料删除后任务处理
- 幂等性
- 父子文本块级联删除计数
- ★ 重点：先 COUNT 再 DELETE 的修复是否在合理事务边界内
"""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from app.core import constants as C
from app.core.exceptions import TaskConflictError, TaskNotFoundError
from app.models import (
    Chunk,
    Course,
    ProcessingTask,
    Semester,
)
from app.services import document_service, task_service
from sqlalchemy import func, select
from sqlalchemy.orm import Session

pytestmark = pytest.mark.unit

PDF = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"


def _setup(session: Session, *, suffix: str = "1") -> Course:
    """建学期 + 课程。"""
    semester = Semester(
        user_id=C.DEFAULT_USER_ID,
        name=f"任务学期-{suffix}",
        academic_year="2024-2025",
        term_no=1,
    )
    session.add(semester)
    session.flush()
    course = Course(user_id=C.DEFAULT_USER_ID, semester_id=semester.id, name=f"任务课程-{suffix}")
    session.add(course)
    session.flush()
    return course


def _upload(session: Session, *, course: Course, payload: bytes = PDF, name: str = "x.pdf"):
    """上传并返回结果。"""
    return document_service.upload_document(
        session,
        user_id=C.DEFAULT_USER_ID,
        stream=io.BytesIO(payload),
        filename=name,
        declared_size=None,
        course_id=course.id,
    )


@pytest.fixture(autouse=True)
def _isolated_storage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """隔离存储目录。"""
    from app.core.config import settings

    monkeypatch.setattr(settings, "DOCUMENT_STORAGE_DIR", tmp_path / "storage" / "documents")


class TestLegalTransitions:
    """所有合法转换。"""

    def test_transition_table_matches_design(self) -> None:
        """★ 状态转换表与设计一致。

        ★ `queued → failed` 是**允许**的：入队后才发现解析器不可用、
          文件在磁盘上已丢失等情况，任务会直接失败而不必先进入 running。
          这与契约的状态机描述一致（"任意阶段可 → failed"）。
        """
        expected = {
            C.TaskStatus.QUEUED: frozenset(
                {C.TaskStatus.RUNNING, C.TaskStatus.FAILED, C.TaskStatus.CANCELED}
            ),
            C.TaskStatus.RUNNING: frozenset(
                {C.TaskStatus.SUCCEEDED, C.TaskStatus.FAILED, C.TaskStatus.CANCELED}
            ),
            C.TaskStatus.SUCCEEDED: frozenset(),
            C.TaskStatus.FAILED: frozenset(),
            C.TaskStatus.CANCELED: frozenset(),
        }
        assert expected == C.TASK_STATUS_TRANSITIONS

    def test_terminal_states_have_no_outgoing(self) -> None:
        """★ 终态无出边。"""
        for terminal in C.TERMINAL_TASK_STATUSES:
            assert C.TASK_STATUS_TRANSITIONS[terminal] == frozenset()

    def test_queued_to_running(self, db_session: Session) -> None:
        """queued → running。"""
        course = _setup(db_session, suffix="t1")
        outcome = _upload(db_session, course=course)
        task = task_service.start_task(
            db_session, task_id=outcome.response.task.id, user_id=C.DEFAULT_USER_ID
        )
        assert task.status == C.TaskStatus.RUNNING.value
        assert task.started_at is not None

    def test_queued_to_canceled(self, db_session: Session) -> None:
        """queued → canceled。"""
        course = _setup(db_session, suffix="t2")
        outcome = _upload(db_session, course=course)
        task = task_service.cancel_task(
            db_session,
            task_id=outcome.response.task.id,
            user_id=C.DEFAULT_USER_ID,
            reason="user",
        )
        assert task.status == C.TaskStatus.CANCELED.value

    def test_running_to_succeeded(self, db_session: Session) -> None:
        """running → succeeded。"""
        course = _setup(db_session, suffix="t3")
        outcome = _upload(db_session, course=course)
        task_service.start_task(
            db_session, task_id=outcome.response.task.id, user_id=C.DEFAULT_USER_ID
        )
        task = task_service.succeed_task(
            db_session, task_id=outcome.response.task.id, user_id=C.DEFAULT_USER_ID
        )
        assert task.status == C.TaskStatus.SUCCEEDED.value
        assert task.progress == 100

    def test_running_to_failed(self, db_session: Session) -> None:
        """running → failed。"""
        course = _setup(db_session, suffix="t4")
        outcome = _upload(db_session, course=course)
        task_service.start_task(
            db_session, task_id=outcome.response.task.id, user_id=C.DEFAULT_USER_ID
        )
        task = task_service.fail_task(
            db_session,
            task_id=outcome.response.task.id,
            user_id=C.DEFAULT_USER_ID,
            error_code="PARSE_FAILED",
            error_message="解析失败",
        )
        assert task.status == C.TaskStatus.FAILED.value

    def test_running_to_canceled(self, db_session: Session) -> None:
        """running → canceled。"""
        course = _setup(db_session, suffix="t5")
        outcome = _upload(db_session, course=course)
        task_service.start_task(
            db_session, task_id=outcome.response.task.id, user_id=C.DEFAULT_USER_ID
        )
        task = task_service.cancel_task(
            db_session,
            task_id=outcome.response.task.id,
            user_id=C.DEFAULT_USER_ID,
            reason="user",
        )
        assert task.status == C.TaskStatus.CANCELED.value


class TestIllegalTransitions:
    """非法转换拒绝。"""

    @pytest.mark.parametrize("terminal", ["succeeded", "failed", "canceled"])
    def test_terminal_cannot_restart(self, db_session: Session, terminal: str) -> None:
        """★ 终态不可再启动。"""
        course = _setup(db_session, suffix=f"i-{terminal}")
        outcome = _upload(db_session, course=course)
        task_id = outcome.response.task.id

        if terminal == "canceled":
            task_service.cancel_task(
                db_session, task_id=task_id, user_id=C.DEFAULT_USER_ID, reason="x"
            )
        else:
            task_service.start_task(db_session, task_id=task_id, user_id=C.DEFAULT_USER_ID)
            if terminal == "succeeded":
                task_service.succeed_task(db_session, task_id=task_id, user_id=C.DEFAULT_USER_ID)
            else:
                task_service.fail_task(
                    db_session,
                    task_id=task_id,
                    user_id=C.DEFAULT_USER_ID,
                    error_code="X",
                    error_message="x",
                )

        with pytest.raises(TaskConflictError):
            task_service.start_task(db_session, task_id=task_id, user_id=C.DEFAULT_USER_ID)

    def test_queued_cannot_skip_to_succeeded(self, db_session: Session) -> None:
        """★ 不能跳过 running。"""
        course = _setup(db_session, suffix="skip1")
        outcome = _upload(db_session, course=course)
        with pytest.raises(TaskConflictError):
            task_service.succeed_task(
                db_session, task_id=outcome.response.task.id, user_id=C.DEFAULT_USER_ID
            )

    def test_queued_can_fail_directly(self, db_session: Session) -> None:
        """★ queued → failed 允许（入队后才发现不可处理的情况）。"""
        course = _setup(db_session, suffix="skip2")
        outcome = _upload(db_session, course=course)
        task = task_service.fail_task(
            db_session,
            task_id=outcome.response.task.id,
            user_id=C.DEFAULT_USER_ID,
            error_code="PARSER_UNAVAILABLE",
            error_message="解析器不可用",
        )
        assert task.status == C.TaskStatus.FAILED.value
        assert task.started_at is None, "未进入 running 时不应有开始时间"

    def test_progress_only_while_running(self, db_session: Session) -> None:
        """只有 running 可更新进度。"""
        course = _setup(db_session, suffix="prog")
        outcome = _upload(db_session, course=course)
        with pytest.raises(TaskConflictError):
            task_service.update_progress(
                db_session,
                task_id=outcome.response.task.id,
                user_id=C.DEFAULT_USER_ID,
                progress=50,
            )

    def test_cancel_succeeded_rejected(self, db_session: Session) -> None:
        """★ 已成功的任务不能被取消（审计完整性）。"""
        course = _setup(db_session, suffix="cancelok")
        outcome = _upload(db_session, course=course)
        task_service.start_task(
            db_session, task_id=outcome.response.task.id, user_id=C.DEFAULT_USER_ID
        )
        task_service.succeed_task(
            db_session, task_id=outcome.response.task.id, user_id=C.DEFAULT_USER_ID
        )
        with pytest.raises(TaskConflictError):
            task_service.cancel_task(
                db_session,
                task_id=outcome.response.task.id,
                user_id=C.DEFAULT_USER_ID,
                reason="late",
            )


class TestDuplicateTaskProtection:
    """重复任务防护与并发领取。"""

    def test_same_version_second_enqueue_conflicts(self, db_session: Session) -> None:
        """★ 同版本第二次入队 → 冲突。"""
        course = _setup(db_session, suffix="dup1")
        outcome = _upload(db_session, course=course)
        version_id = outcome.response.version.id
        with pytest.raises(TaskConflictError):
            task_service.enqueue_ingest_task(
                db_session, user_id=C.DEFAULT_USER_ID, version_id=version_id
            )

    def test_concurrent_start_only_one_succeeds(self, db_engine: object) -> None:
        """★ 两个会话同时启动同一任务 → 只有一个成功。

        ★ 说明：这是"应用层状态检查"的并发验证。
          真正的数据库级兜底由 `ux_tasks_active_version` 部分唯一索引承担
          （见 `test_partial_unique_index_blocks_second_active`）。
        """
        from sqlalchemy.orm import Session as RawSession

        setup_session = RawSession(bind=db_engine)  # type: ignore[arg-type]
        try:
            course = _setup(setup_session, suffix="concurrent")
            outcome = _upload(setup_session, course=course)
            task_id = outcome.response.task.id
            setup_session.commit()
        finally:
            setup_session.close()

        first = RawSession(bind=db_engine)  # type: ignore[arg-type]
        second = RawSession(bind=db_engine)  # type: ignore[arg-type]
        try:
            task_service.start_task(first, task_id=task_id, user_id=C.DEFAULT_USER_ID)
            first.commit()

            with pytest.raises(TaskConflictError):
                task_service.start_task(second, task_id=task_id, user_id=C.DEFAULT_USER_ID)
        finally:
            second.close()
            first.close()

    def test_partial_unique_index_blocks_second_active(self, db_engine: object) -> None:
        """★ 数据库级兜底：部分唯一索引阻止同版本两个活跃任务。"""
        from sqlalchemy.exc import IntegrityError
        from sqlalchemy.orm import Session as RawSession

        session = RawSession(bind=db_engine)  # type: ignore[arg-type]
        try:
            course = _setup(session, suffix="idx")
            outcome = _upload(session, course=course)
            version_id = outcome.response.version.id
            session.commit()
        finally:
            session.close()

        other = RawSession(bind=db_engine)  # type: ignore[arg-type]
        try:
            # 绕过 service 直接插入第二个 queued 任务
            other.add(
                ProcessingTask(
                    id="task_direct_dup",
                    user_id=C.DEFAULT_USER_ID,
                    version_id=version_id,
                    task_type=C.TaskType.INGEST.value,
                    status=C.TaskStatus.QUEUED.value,
                    progress=0,
                    attempt=2,
                    created_at="2026-12-20T00:00:00Z",
                )
            )
            with pytest.raises(IntegrityError):
                other.flush()
            other.rollback()
        finally:
            other.close()

    def test_index_allows_new_task_after_terminal(self, db_engine: object) -> None:
        """★ 部分唯一索引只约束活跃任务，终态后可再入队。"""
        from sqlalchemy.orm import Session as RawSession

        session = RawSession(bind=db_engine)  # type: ignore[arg-type]
        try:
            course = _setup(session, suffix="idx2")
            outcome = _upload(session, course=course)
            task_id = outcome.response.task.id
            version_id = outcome.response.version.id
            task_service.start_task(session, task_id=task_id, user_id=C.DEFAULT_USER_ID)
            task_service.succeed_task(session, task_id=task_id, user_id=C.DEFAULT_USER_ID)
            session.commit()

            new_task = task_service.enqueue_ingest_task(
                session, user_id=C.DEFAULT_USER_ID, version_id=version_id
            )
            session.commit()
            assert new_task.status == C.TaskStatus.QUEUED.value
        finally:
            session.close()


class TestRetryLimit:
    """重试次数限制。"""

    def test_attempt_increments(self, db_session: Session) -> None:
        """★ 每次重试 attempt 递增。"""
        course = _setup(db_session, suffix="retry1")
        outcome = _upload(db_session, course=course)
        task_id = outcome.response.task.id
        version_id = outcome.response.version.id
        del version_id

        # ★ `TaskBrief` 不含 attempt；用 TaskOut 或直接查库
        first = task_service.get_task(db_session, user_id=C.DEFAULT_USER_ID, task_id=task_id)
        assert first.attempt == 1

        task_service.start_task(db_session, task_id=task_id, user_id=C.DEFAULT_USER_ID)
        task_service.fail_task(
            db_session,
            task_id=task_id,
            user_id=C.DEFAULT_USER_ID,
            error_code="X",
            error_message="x",
        )
        retried = task_service.retry_task(db_session, task_id=task_id, user_id=C.DEFAULT_USER_ID)
        retried_out = task_service.get_task(
            db_session, user_id=C.DEFAULT_USER_ID, task_id=retried.id
        )
        assert retried_out.attempt == 2
        assert retried.id != task_id

    def test_auto_retry_bounded(self, db_session: Session) -> None:
        """★ 启动自动重试受上限约束。"""
        course = _setup(db_session, suffix="retrylimit")
        outcome = _upload(db_session, course=course)
        task_id = outcome.response.task.id

        task_service.start_task(db_session, task_id=task_id, user_id=C.DEFAULT_USER_ID)
        # 把 attempt 推到上限
        task = db_session.get(ProcessingTask, task_id)
        assert task is not None
        task.attempt = C.MAX_AUTO_RETRY_ATTEMPTS
        db_session.flush()

        report = task_service.recover_interrupted_tasks(db_session, auto_retry=True)
        assert report.retried_tasks == 0, "达到上限后不得自动重试"

    def test_manual_retry_still_allowed_at_limit(self, db_session: Session) -> None:
        """★ 达到自动重试上限后，用户仍可手动重试（不被永久锁死）。"""
        course = _setup(db_session, suffix="manual")
        outcome = _upload(db_session, course=course)
        task_id = outcome.response.task.id
        task = db_session.get(ProcessingTask, task_id)
        assert task is not None
        task.attempt = C.MAX_AUTO_RETRY_ATTEMPTS
        task_service.start_task(db_session, task_id=task_id, user_id=C.DEFAULT_USER_ID)
        task_service.fail_task(
            db_session,
            task_id=task_id,
            user_id=C.DEFAULT_USER_ID,
            error_code="X",
            error_message="x",
        )
        retried = task_service.retry_task(db_session, task_id=task_id, user_id=C.DEFAULT_USER_ID)
        assert retried.attempt == C.MAX_AUTO_RETRY_ATTEMPTS + 1


class TestFailurePreserved:
    """失败状态保留。"""

    def test_error_info_preserved(self, db_session: Session) -> None:
        """★ 失败任务的错误码与消息被保留。"""
        course = _setup(db_session, suffix="fail1")
        outcome = _upload(db_session, course=course)
        task_service.start_task(
            db_session, task_id=outcome.response.task.id, user_id=C.DEFAULT_USER_ID
        )
        task = task_service.fail_task(
            db_session,
            task_id=outcome.response.task.id,
            user_id=C.DEFAULT_USER_ID,
            error_code="PARSE_ENCRYPTED",
            error_message="该 PDF 已加密",
        )
        db_session.flush()
        db_session.refresh(task)
        assert task.error_code == "PARSE_ENCRYPTED"
        assert task.error_message == "该 PDF 已加密"
        assert task.finished_at is not None

    def test_failed_task_not_overwritten_by_recovery(self, db_session: Session) -> None:
        """★ 已失败的任务不会被恢复逻辑改写。"""
        course = _setup(db_session, suffix="fail2")
        outcome = _upload(db_session, course=course)
        task_id = outcome.response.task.id
        task_service.start_task(db_session, task_id=task_id, user_id=C.DEFAULT_USER_ID)
        task_service.fail_task(
            db_session,
            task_id=task_id,
            user_id=C.DEFAULT_USER_ID,
            error_code="ORIGINAL",
            error_message="原始错误",
        )

        task_service.recover_interrupted_tasks(db_session)
        task = db_session.get(ProcessingTask, task_id)
        assert task is not None
        assert task.error_code == "ORIGINAL"


class TestDeletedDocumentTasks:
    """资料删除后的任务处理。"""

    def test_delete_cancels_queued(self, db_session: Session) -> None:
        """★ 删除资料 → queued 任务被取消。"""
        course = _setup(db_session, suffix="del1")
        outcome = _upload(db_session, course=course)
        document_service.delete_document(
            db_session, user_id=C.DEFAULT_USER_ID, document_id=outcome.response.document.id
        )
        task = db_session.get(ProcessingTask, outcome.response.task.id)
        assert task is not None
        assert task.status == C.TaskStatus.CANCELED.value

    def test_delete_cancels_running(self, db_session: Session) -> None:
        """★ 删除资料 → running 任务被取消。"""
        course = _setup(db_session, suffix="del2")
        outcome = _upload(db_session, course=course)
        task_service.start_task(
            db_session, task_id=outcome.response.task.id, user_id=C.DEFAULT_USER_ID
        )
        document_service.delete_document(
            db_session, user_id=C.DEFAULT_USER_ID, document_id=outcome.response.document.id
        )
        task = db_session.get(ProcessingTask, outcome.response.task.id)
        assert task is not None
        assert task.status == C.TaskStatus.CANCELED.value

    def test_canceled_task_not_recovered(self, db_session: Session) -> None:
        """★ 取消的任务不被恢复逻辑处理。"""
        course = _setup(db_session, suffix="del3")
        outcome = _upload(db_session, course=course)
        document_service.delete_document(
            db_session, user_id=C.DEFAULT_USER_ID, document_id=outcome.response.document.id
        )
        report = task_service.recover_interrupted_tasks(db_session, auto_retry=True)
        assert report.interrupted_tasks == 0
        assert report.retried_tasks == 0


class TestIdempotency:
    """幂等性。"""

    def test_recovery_idempotent(self, db_session: Session) -> None:
        """★ 重复恢复不报错。"""
        course = _setup(db_session, suffix="idem1")
        outcome = _upload(db_session, course=course)
        task_service.start_task(
            db_session, task_id=outcome.response.task.id, user_id=C.DEFAULT_USER_ID
        )

        first = task_service.recover_interrupted_tasks(db_session)
        second = task_service.recover_interrupted_tasks(db_session)
        assert first.interrupted_tasks == 1
        assert second.interrupted_tasks == 0

    def test_cancel_active_idempotent(self, db_session: Session) -> None:
        """重复取消同一版本 → 第二次为 0。"""
        course = _setup(db_session, suffix="idem2")
        outcome = _upload(db_session, course=course)
        version_id = outcome.response.version.id

        first = task_service.cancel_active_tasks(
            db_session, user_id=C.DEFAULT_USER_ID, version_ids=[version_id], reason="x"
        )
        second = task_service.cancel_active_tasks(
            db_session, user_id=C.DEFAULT_USER_ID, version_ids=[version_id], reason="x"
        )
        assert first == 1
        assert second == 0

    def test_succeed_twice_rejected(self, db_session: Session) -> None:
        """★ 重复标记成功被拒绝（不产生重复审计记录）。"""
        course = _setup(db_session, suffix="idem3")
        outcome = _upload(db_session, course=course)
        task_service.start_task(
            db_session, task_id=outcome.response.task.id, user_id=C.DEFAULT_USER_ID
        )
        task_service.succeed_task(
            db_session, task_id=outcome.response.task.id, user_id=C.DEFAULT_USER_ID
        )
        with pytest.raises(TaskConflictError):
            task_service.succeed_task(
                db_session, task_id=outcome.response.task.id, user_id=C.DEFAULT_USER_ID
            )


class TestCascadeChunkCount:
    """父子文本块级联删除计数（上一轮修复的重点复核）。"""

    def _add_chunks(self, session: Session, version_id: str) -> tuple[str, str]:
        """加一对父/子块。"""
        parent = Chunk(
            id=f"{version_id[:8]}_00000_parent",
            user_id=C.DEFAULT_USER_ID,
            version_id=version_id,
            parent_id=None,
            chunk_index=0,
            chunk_type="parent",
            content="父块",
            char_count=2,
            content_hash="a" * 64,
        )
        session.add(parent)
        session.flush()
        child = Chunk(
            id=f"{version_id[:8]}_00001_child",
            user_id=C.DEFAULT_USER_ID,
            version_id=version_id,
            parent_id=parent.id,
            chunk_index=1,
            chunk_type="child",
            content="子块",
            char_count=2,
            content_hash="b" * 64,
        )
        session.add(child)
        session.flush()
        return parent.id, child.id

    def test_count_includes_cascaded_children(self, db_session: Session) -> None:
        """★ 关键：清理计数必须包含被外键级联删除的子块。

        `DELETE ... WHERE version_id = ?` 的 `rowcount` 只统计直接命中的行，
        父块被删时子块由 `ON DELETE CASCADE` 删除，**不计入 rowcount**。
        上一轮的修复是"先 COUNT 再 DELETE"，本测试守护该修复。
        """
        course = _setup(db_session, suffix="cascade")
        outcome = _upload(db_session, course=course)
        version_id = outcome.response.version.id
        task_service.start_task(
            db_session, task_id=outcome.response.task.id, user_id=C.DEFAULT_USER_ID
        )

        self._add_chunks(db_session, version_id)
        total_before = db_session.scalar(
            select(func.count(Chunk.id)).where(Chunk.version_id == version_id)
        )
        assert total_before == 2

        report = task_service.recover_interrupted_tasks(db_session)
        assert report.cleaned_chunks == 2, (
            f"清理计数应为 2（父+子），实际 {report.cleaned_chunks}——说明用了 rowcount 而非先 COUNT"
        )

    def test_children_actually_deleted(self, db_session: Session) -> None:
        """★ 子块确实被删除（不只是计数正确）。"""
        course = _setup(db_session, suffix="cascade2")
        outcome = _upload(db_session, course=course)
        version_id = outcome.response.version.id
        task_service.start_task(
            db_session, task_id=outcome.response.task.id, user_id=C.DEFAULT_USER_ID
        )
        self._add_chunks(db_session, version_id)

        task_service.recover_interrupted_tasks(db_session)
        remaining = db_session.scalars(select(Chunk).where(Chunk.version_id == version_id)).all()
        assert remaining == []

    def test_count_and_delete_in_same_transaction(self, db_engine: object) -> None:
        """★ 计数与删除在同一事务内，回滚后块仍在（不出现"数了没删"）。"""
        from sqlalchemy.orm import Session as RawSession

        session = RawSession(bind=db_engine)  # type: ignore[arg-type]
        try:
            course = _setup(session, suffix="tx")
            outcome = _upload(session, course=course)
            version_id = outcome.response.version.id
            task_id = outcome.response.task.id
            task_service.start_task(session, task_id=task_id, user_id=C.DEFAULT_USER_ID)
            self._add_chunks(session, version_id)
            session.commit()
        finally:
            session.close()

        # 在未提交的事务里跑恢复，然后回滚
        session = RawSession(bind=db_engine)  # type: ignore[arg-type]
        try:
            report = task_service.recover_interrupted_tasks(session)
            assert report.cleaned_chunks == 2
            session.rollback()
        finally:
            session.close()

        verify = RawSession(bind=db_engine)  # type: ignore[arg-type]
        try:
            remaining = verify.scalar(
                select(func.count(Chunk.id)).where(Chunk.version_id == version_id)
            )
            assert remaining == 2, "回滚后块应仍在（计数与删除同事务）"

            task = verify.get(ProcessingTask, task_id)
            assert task is not None
            assert task.status == C.TaskStatus.RUNNING.value, "回滚后任务状态应未变"
        finally:
            verify.close()

    def test_multiple_versions_counted_separately(self, db_session: Session) -> None:
        """★ 多版本各自计数，不串号。"""
        course1 = _setup(db_session, suffix="multi1")
        course2 = _setup(db_session, suffix="multi2")
        outcome1 = _upload(db_session, course=course1, payload=PDF, name="1.pdf")
        outcome2 = _upload(db_session, course=course2, payload=PDF + b"%2\n", name="2.pdf")

        for outcome in (outcome1, outcome2):
            task_service.start_task(
                db_session, task_id=outcome.response.task.id, user_id=C.DEFAULT_USER_ID
            )
            self._add_chunks(db_session, outcome.response.version.id)

        report = task_service.recover_interrupted_tasks(db_session)
        assert report.interrupted_tasks == 2
        assert report.cleaned_chunks == 4, "两个版本各 2 块，共 4 块"
        assert report.affected_versions == 2


class TestTaskQueryErrors:
    """任务查询错误。"""

    def test_missing_task_404(self, db_session: Session) -> None:
        """不存在的任务 → 404。"""
        with pytest.raises(TaskNotFoundError):
            task_service.get_task(db_session, user_id=C.DEFAULT_USER_ID, task_id="task_nope")

    def test_missing_task_on_start_404(self, db_session: Session) -> None:
        """启动不存在的任务 → 404。"""
        with pytest.raises(TaskNotFoundError):
            task_service.start_task(db_session, task_id="task_nope", user_id=C.DEFAULT_USER_ID)

    def test_missing_task_on_cancel_404(self, db_session: Session) -> None:
        """取消不存在的任务 → 404。"""
        with pytest.raises(TaskNotFoundError):
            task_service.cancel_task(
                db_session, task_id="task_nope", user_id=C.DEFAULT_USER_ID, reason="x"
            )


class TestDocumentDeletedGuard:
    """★ 本轮修复：已删除资料不得重新索引。"""

    def test_reindex_deleted_document_rejected(self, db_session: Session) -> None:
        """已软删除的资料 → 重新索引 404（不得让已删内容重回流水线）。"""
        from app.core.exceptions import DocumentNotFoundError

        course = _setup(db_session, suffix="guard")
        outcome = _upload(db_session, course=course)
        document_id = outcome.response.document.id
        version_id = outcome.response.version.id

        document_service.delete_document(
            db_session, user_id=C.DEFAULT_USER_ID, document_id=document_id
        )

        with pytest.raises(DocumentNotFoundError):
            document_service.reindex_document(
                db_session,
                user_id=C.DEFAULT_USER_ID,
                document_id=document_id,
                version_id=version_id,
            )

    def test_no_task_created_for_deleted(self, db_session: Session) -> None:
        """★ 被拒绝的重建不产生任务。"""
        from app.core.exceptions import DocumentNotFoundError

        course = _setup(db_session, suffix="guard2")
        outcome = _upload(db_session, course=course)
        document_id = outcome.response.document.id
        version_id = outcome.response.version.id
        document_service.delete_document(
            db_session, user_id=C.DEFAULT_USER_ID, document_id=document_id
        )
        before = db_session.scalar(
            select(func.count(ProcessingTask.id)).where(ProcessingTask.version_id == version_id)
        )

        with pytest.raises(DocumentNotFoundError):
            document_service.reindex_document(
                db_session,
                user_id=C.DEFAULT_USER_ID,
                document_id=document_id,
                version_id=version_id,
            )

        after = db_session.scalar(
            select(func.count(ProcessingTask.id)).where(ProcessingTask.version_id == version_id)
        )
        assert after == before

    def test_active_document_still_reindexable(self, db_session: Session) -> None:
        """★ 未删除的资料仍可重建（确认修复没误伤）。"""
        course = _setup(db_session, suffix="guard3")
        outcome = _upload(db_session, course=course)
        document_id = outcome.response.document.id
        version_id = outcome.response.version.id

        # 先把首个任务推到终态
        task_service.start_task(
            db_session, task_id=outcome.response.task.id, user_id=C.DEFAULT_USER_ID
        )
        task_service.succeed_task(
            db_session, task_id=outcome.response.task.id, user_id=C.DEFAULT_USER_ID
        )

        brief, target = document_service.reindex_document(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            document_id=document_id,
            version_id=version_id,
        )
        assert brief.status == C.TaskStatus.QUEUED.value
        assert target == version_id
