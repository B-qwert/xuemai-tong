"""启动自动重试行为测试（阶段六第二轮 · 决策三）。

验证：
- `AUTO_RETRY_ON_STARTUP` 默认值为 **false**
- 默认配置下启动恢复**只**标记失败，不新建任务
- 显式开启时自动重试，但受次数上限约束（防任务风暴）
- 解析器不可用时不产生无限重试
- `STARTUP_RECOVERY_ENABLED=false` 时完全跳过
- 启动自检的整体行为（含临时文件清理）
"""

from __future__ import annotations

from pathlib import Path

import pytest
from app.core import constants as C
from app.core.startup import run_startup_checks
from app.models import DocumentVersion, ProcessingTask
from app.services import task_service
from sqlalchemy import func, select
from sqlalchemy.orm import Session

pytestmark = pytest.mark.unit


def _make_version(
    session: Session,
    *,
    status: str = C.DocumentStatus.PARSING.value,
    suffix: str = "1",
) -> DocumentVersion:
    """构造版本（含学期/课程/文档）。"""
    from app.models import Course, Document, Semester

    semester = Semester(
        user_id=C.DEFAULT_USER_ID,
        name=f"重试学期-{suffix}",
        academic_year="2024-2025",
        term_no=1,
    )
    session.add(semester)
    session.flush()
    course = Course(user_id=C.DEFAULT_USER_ID, semester_id=semester.id, name=f"重试课程-{suffix}")
    session.add(course)
    session.flush()
    document = Document(user_id=C.DEFAULT_USER_ID, course_id=course.id, title=f"重试文档-{suffix}")
    session.add(document)
    session.flush()
    version = DocumentVersion(
        user_id=C.DEFAULT_USER_ID,
        document_id=document.id,
        version_no=1,
        file_name="x.pdf",
        file_path="documents/aa/x.pdf",
        file_ext="pdf",
        file_size=100,
        sha256=(suffix.zfill(2) * 32)[:64],
        status=status,
    )
    session.add(version)
    session.flush()
    document.current_version_id = version.id
    session.flush()
    return version


def _start_task(session: Session, version: DocumentVersion) -> ProcessingTask:
    """入队并启动一个任务（模拟"正在处理时进程被杀"）。"""
    task = task_service.enqueue_ingest_task(
        session, user_id=C.DEFAULT_USER_ID, version_id=version.id
    )
    task_service.start_task(session, task_id=task.id, user_id=C.DEFAULT_USER_ID)
    return task


def _task_count(session: Session, version_id: str) -> int:
    """该版本的任务总数。"""
    return int(
        session.scalar(
            select(func.count(ProcessingTask.id)).where(ProcessingTask.version_id == version_id)
        )
        or 0
    )


class TestDefaultConfig:
    """默认配置。"""

    def test_auto_retry_default_false(self) -> None:
        """★ `AUTO_RETRY_ON_STARTUP` 默认必须为 False。"""
        from app.core.config import Settings

        assert Settings.model_fields["AUTO_RETRY_ON_STARTUP"].default is False

    def test_startup_recovery_default_true(self) -> None:
        """`STARTUP_RECOVERY_ENABLED` 默认 True（只做清理，不重试）。"""
        from app.core.config import Settings

        assert Settings.model_fields["STARTUP_RECOVERY_ENABLED"].default is True

    def test_max_auto_retry_attempts_defined(self) -> None:
        """重试上限已定义且为正整数。"""
        assert isinstance(C.MAX_AUTO_RETRY_ATTEMPTS, int)
        assert C.MAX_AUTO_RETRY_ATTEMPTS >= 1

    def test_recover_signature_default_false(self) -> None:
        """`recover_interrupted_tasks` 的 `auto_retry` 默认 False。"""
        import inspect

        signature = inspect.signature(task_service.recover_interrupted_tasks)
        assert signature.parameters["auto_retry"].default is False


class TestNoRetryByDefault:
    """默认不重试。"""

    def test_marks_failed_without_new_task(self, db_session: Session) -> None:
        """★ 默认恢复：任务标 failed，**不**新建任务。"""
        version = _make_version(db_session)
        task = _start_task(db_session, version)
        assert _task_count(db_session, version.id) == 1

        report = task_service.recover_interrupted_tasks(db_session)

        assert report.interrupted_tasks == 1
        assert report.retried_tasks == 0
        assert _task_count(db_session, version.id) == 1, "默认配置下不得新建任务"

        db_session.refresh(task)
        assert task.status == C.TaskStatus.FAILED.value

    def test_version_marked_failed(self, db_session: Session) -> None:
        """版本被标记 failed（不留在中间态）。"""
        version = _make_version(db_session)
        _start_task(db_session, version)
        task_service.recover_interrupted_tasks(db_session)
        db_session.refresh(version)
        assert version.status == C.DocumentStatus.FAILED.value

    def test_repeated_recovery_does_not_accumulate(self, db_session: Session) -> None:
        """★ 反复恢复不累积任务（默认配置）。"""
        version = _make_version(db_session)
        _start_task(db_session, version)

        for _ in range(5):
            task_service.recover_interrupted_tasks(db_session)

        assert _task_count(db_session, version.id) == 1


class TestExplicitRetry:
    """显式开启重试。"""

    def test_retry_creates_one_task(self, db_session: Session) -> None:
        """开启后新建 1 个任务。"""
        version = _make_version(db_session)
        _start_task(db_session, version)

        report = task_service.recover_interrupted_tasks(db_session, auto_retry=True)

        assert report.retried_tasks == 1
        assert _task_count(db_session, version.id) == 2

    def test_retry_respects_attempt_limit(self, db_session: Session) -> None:
        """★ 关键：达到上限后不再自动重试（防任务风暴）。

        模拟真实的重启序列：每次恢复新建的任务又被下一次重启判定为中断，
        直到 `attempt` 达到上限后，恢复**不再**新建任务。
        """
        version = _make_version(db_session)
        _start_task(db_session, version)

        # 反复"重启"：每次只让恢复逻辑自己推进，不手动造任务
        for _ in range(C.MAX_AUTO_RETRY_ATTEMPTS + 5):
            report = task_service.recover_interrupted_tasks(db_session, auto_retry=True)
            if report.retried_tasks == 0:
                # 已到上限：再跑几次也必须保持 0
                for _ in range(3):
                    again = task_service.recover_interrupted_tasks(db_session, auto_retry=True)
                    assert again.retried_tasks == 0
                break
            # 把恢复新建的任务启动起来，模拟"又被中断"
            pending = db_session.scalars(
                select(ProcessingTask).where(
                    ProcessingTask.version_id == version.id,
                    ProcessingTask.status == C.TaskStatus.QUEUED.value,
                )
            ).all()
            for task in pending:
                task_service.start_task(db_session, task_id=task.id, user_id=C.DEFAULT_USER_ID)

        total = _task_count(db_session, version.id)
        # 首次 1 个 + 自动重试最多 (上限 - 1) 次
        assert total <= C.MAX_AUTO_RETRY_ATTEMPTS, (
            f"任务数 {total} 超过上限 {C.MAX_AUTO_RETRY_ATTEMPTS}"
        )

    def test_no_storm_with_unavailable_parser(self, db_session: Session) -> None:
        """★ 解析器不可用时，反复重启不会产生任务风暴。

        解析器不可用 → 任务失败 → 版本 failed → 下次恢复时没有中间态任务，
        因此不会新建。这里直接验证"失败态不会被反复重试"。
        """
        version = _make_version(db_session)
        task = _start_task(db_session, version)

        # 模拟解析器不可用导致任务失败
        task_service.fail_task(
            db_session,
            task_id=task.id,
            user_id=C.DEFAULT_USER_ID,
            error_code="PARSER_UNAVAILABLE",
            error_message="解析器不可用",
        )
        version.status = C.DocumentStatus.FAILED.value
        db_session.flush()
        before = _task_count(db_session, version.id)

        # 多次重启恢复
        for _ in range(10):
            report = task_service.recover_interrupted_tasks(db_session, auto_retry=True)
            assert report.interrupted_tasks == 0

        assert _task_count(db_session, version.id) == before, "失败态不得被反复重试"

    def test_limit_logged_not_silent(
        self, db_session: Session, caplog: pytest.LogCaptureFixture
    ) -> None:
        """达到上限时有 WARNING 日志（不静默放弃）。"""
        import logging

        version = _make_version(db_session)
        # 直接把 attempt 推到上限
        task = task_service.enqueue_ingest_task(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=version.id
        )
        task.attempt = C.MAX_AUTO_RETRY_ATTEMPTS
        task_service.start_task(db_session, task_id=task.id, user_id=C.DEFAULT_USER_ID)
        db_session.flush()

        with caplog.at_level(logging.WARNING, logger="app.services.task_service"):
            report = task_service.recover_interrupted_tasks(db_session, auto_retry=True)

        assert report.retried_tasks == 0
        assert any("不再自动重试" in record.message for record in caplog.records)


class TestRecoveryDisabled:
    """`STARTUP_RECOVERY_ENABLED=false`。"""

    def test_skips_recovery(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        """★ 关闭时完全跳过恢复，任务状态不变。"""
        from app.core.config import settings

        monkeypatch.setattr(settings, "STARTUP_RECOVERY_ENABLED", False)
        monkeypatch.setattr(settings, "DOCUMENT_STORAGE_DIR", tmp_path / "storage" / "documents")

        report = run_startup_checks()
        assert report.recovery_enabled is False
        assert report.interrupted_tasks == 0

    def test_reports_flag(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        """开启时 `recovery_enabled=True`。"""
        from app.core.config import settings

        monkeypatch.setattr(settings, "STARTUP_RECOVERY_ENABLED", True)
        monkeypatch.setattr(settings, "AUTO_RETRY_ON_STARTUP", False)
        monkeypatch.setattr(settings, "DOCUMENT_STORAGE_DIR", tmp_path / "storage" / "documents")

        report = run_startup_checks()
        assert report.recovery_enabled is True


class TestStartupChecks:
    """启动自检整体行为。"""

    def test_schema_report_present(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        """启动自检返回结构报告。"""
        from app.core.config import settings

        monkeypatch.setattr(settings, "DOCUMENT_STORAGE_DIR", tmp_path / "storage" / "documents")
        monkeypatch.setattr(settings, "STARTUP_RECOVERY_ENABLED", True)

        report = run_startup_checks()
        assert report.schema.ok is True
        from app.models import EXPECTED_TABLES

        assert len(report.schema.existing_tables) == len(EXPECTED_TABLES)

    def test_cleans_temp_files(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        """★ 启动时清理残留上传临时文件。"""
        from app.core.config import settings

        storage_root = tmp_path / "storage"
        temp_dir = storage_root / "temp"
        temp_dir.mkdir(parents=True)
        (temp_dir / "leftover1.part").write_bytes(b"x")
        (temp_dir / "leftover2.part").write_bytes(b"y")

        monkeypatch.setattr(settings, "DOCUMENT_STORAGE_DIR", storage_root / "documents")
        monkeypatch.setattr(settings, "STARTUP_RECOVERY_ENABLED", True)

        report = run_startup_checks()
        assert report.cleaned_temp_files == 2
        assert list(temp_dir.glob("*.part")) == []

    def test_temp_cleanup_failure_does_not_block(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """临时文件清理失败不阻止启动。"""
        from app.core import startup
        from app.core.config import settings

        monkeypatch.setattr(settings, "DOCUMENT_STORAGE_DIR", tmp_path / "storage" / "documents")
        monkeypatch.setattr(settings, "STARTUP_RECOVERY_ENABLED", True)

        def _boom(root: Path) -> int:
            raise OSError("模拟清理失败")

        monkeypatch.setattr(startup, "cleanup_temp_dir", _boom)
        report = run_startup_checks()
        assert report.cleaned_temp_files == 0
        assert report.schema.ok is True
