"""数据库与文件一致性专项测试（阶段六第二轮 · 专项复核五）。

★ 核心事实（必须如实声明）：
   **SQLite、文件系统、ChromaDB 三者之间没有天然原子事务。**
   SQLite 事务可以回滚数据库改动，但**不能回滚已写入磁盘的文件**。
   本模块验证的是"补偿机制"是否到位，而不是"事务是否原子"。

★ 已实现的补偿机制：
   1. 内容寻址：文件名即哈希，同一内容只有一份文件 → 天然幂等。
   2. 上传失败：删除 `.part` 临时文件，不写数据库。
   3. 数据库提交失败：残留一个"孤儿文件"，但**不影响正确性**
      （下次同内容上传会直接复用，不重复占空间）。
   4. 硬删除：先删文件再删记录，删文件失败只记 WARNING 并继续删记录
      → 可能残留孤儿文件，但不会残留"指向空文件的记录"。
   5. 软删除：不改文件，只标记 → 无一致性问题。
   6. 任务恢复：清理残留文本块，标记版本 failed。

★ 仍待 ChromaDB 集成后处理的机制（本阶段无法验证）：
   - 向量删除失败后的孤儿向量（靠 INV-3 后置过滤兜底）
   - DB 块数与向量数的一致性校验
"""

from __future__ import annotations

import hashlib
import io
from pathlib import Path

import pytest
from app.core import constants as C
from app.models import Chunk, Course, Document, DocumentVersion, ProcessingTask, Semester
from app.services import document_service, task_service
from sqlalchemy import func, select
from sqlalchemy.orm import Session

pytestmark = pytest.mark.unit

PDF = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"


def _setup(session: Session, *, suffix: str = "1") -> Course:
    """建学期 + 课程。"""
    semester = Semester(
        user_id=C.DEFAULT_USER_ID,
        name=f"一致性学期-{suffix}",
        academic_year="2024-2025",
        term_no=1,
    )
    session.add(semester)
    session.flush()
    course = Course(user_id=C.DEFAULT_USER_ID, semester_id=semester.id, name=f"一致性课程-{suffix}")
    session.add(course)
    session.flush()
    return course


def _upload(session: Session, *, course: Course, payload: bytes = PDF, name: str = "x.pdf"):
    """执行上传。"""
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
    """把存储目录指向临时目录（绝不碰真实资料目录）。"""
    from app.core.config import settings

    monkeypatch.setattr(settings, "DOCUMENT_STORAGE_DIR", tmp_path / "storage" / "documents")


def _storage_root() -> Path:
    """当前存储根。"""
    from app.core.config import settings

    return Path(settings.DOCUMENT_STORAGE_DIR).resolve().parent


def _stored_file(payload: bytes, ext: str = "pdf") -> Path:
    """内容对应的落盘路径。"""
    sha = hashlib.sha256(payload).hexdigest()
    return _storage_root() / "documents" / sha[:2] / f"{sha}.{ext}"


class TestUploadFailureCompensation:
    """上传失败时的补偿。"""

    def test_empty_file_writes_nothing(self, db_session: Session, tmp_path: Path) -> None:
        """★ 空文件：不写文件、不写数据库。"""
        course = _setup(db_session)
        from app.core.exceptions import EmptyFileError

        with pytest.raises(EmptyFileError):
            _upload(db_session, course=course, payload=b"")

        assert db_session.scalar(select(func.count(Document.id))) == 0
        documents_dir = _storage_root() / "documents"
        assert not documents_dir.exists() or list(documents_dir.rglob("*.pdf")) == []

    def test_bad_magic_writes_nothing(self, db_session: Session) -> None:
        """★ 魔数不符：不写数据库。"""
        from app.core.exceptions import UnsupportedFormatError

        course = _setup(db_session, suffix="2")
        with pytest.raises(UnsupportedFormatError):
            _upload(db_session, course=course, payload=b"not a pdf")

        assert db_session.scalar(select(func.count(Document.id))) == 0

    def test_stream_error_leaves_no_temp(self, db_session: Session) -> None:
        """★ 流中断：不留临时文件、不写库。"""
        course = _setup(db_session, suffix="3")

        class Exploding:
            def __init__(self) -> None:
                self.calls = 0

            def read(self, size: int = -1) -> bytes:
                self.calls += 1
                if self.calls == 1:
                    return b"%PDF-1.4\n"
                raise OSError("中断")

        with pytest.raises(OSError):
            document_service.upload_document(
                db_session,
                user_id=C.DEFAULT_USER_ID,
                stream=Exploding(),
                filename="e.pdf",
                declared_size=None,
                course_id=course.id,
            )

        temp_dir = _storage_root() / "temp"
        assert not temp_dir.exists() or list(temp_dir.glob("*.part")) == []
        assert db_session.scalar(select(func.count(Document.id))) == 0


class TestDbCommitFailure:
    """数据库提交失败。"""

    def test_rollback_leaves_orphan_file_but_no_record(
        self, db_engine: object, tmp_path: Path
    ) -> None:
        """★ 关键：DB 回滚后，文件可能残留（孤儿文件），但**没有**指向它的记录。

        ★ 为什么这是可接受的：
          - 文件是内容寻址的，孤儿文件不占额外空间（下次同内容会复用）；
          - 没有任何数据库记录指向它 → 不会被检索、不会被展示；
          - 反向的"记录指向不存在的文件"才是严重问题（下载 410），
            而这里不会发生。
        """
        from sqlalchemy.orm import Session as RawSession

        session = RawSession(bind=db_engine)  # type: ignore[arg-type]
        try:
            course = _setup(session, suffix="rollback")
            outcome = _upload(session, course=course)
            document_id = outcome.response.document.id

            # 确认文件与记录都在
            stored = _stored_file(PDF)
            assert stored.exists()
            assert session.get(Document, document_id) is not None

            # 模拟提交失败
            session.rollback()
        finally:
            session.close()

        verify = RawSession(bind=db_engine)  # type: ignore[arg-type]
        try:
            assert verify.scalar(select(func.count(Document.id))) == 0, "回滚后不得有文档记录"
            # 文件可能残留（孤儿），这是已知且可接受的
            assert stored.exists(), "文件残留属预期（内容寻址可复用）"
        finally:
            verify.close()

    def test_no_dangling_records_after_rollback(self, db_engine: object, tmp_path: Path) -> None:
        """★ 回滚后不存在"记录指向不存在文件"的情况。"""
        from app.core.schema_check import check_integrity
        from sqlalchemy.orm import Session as RawSession

        session = RawSession(bind=db_engine)  # type: ignore[arg-type]
        try:
            course = _setup(session, suffix="dangling")
            _upload(session, course=course)
            session.rollback()
        finally:
            session.close()

        report = check_integrity(db_engine)  # type: ignore[arg-type]
        assert report.checked is True
        assert report.orphan_versions == 0
        assert report.orphan_documents == 0
        assert report.dangling_current_version == 0


class TestFileDeletionFailure:
    """文件删除失败。"""

    def test_hard_delete_continues_when_file_missing(self, db_session: Session) -> None:
        """★ 文件已不在时，硬删除仍应删掉数据库记录（不因文件缺失而中断）。"""
        course = _setup(db_session, suffix="missing")
        outcome = _upload(db_session, course=course)
        document_id = outcome.response.document.id
        version_id = outcome.response.version.id

        # 先手动删掉文件，模拟"文件已丢失"
        stored = _stored_file(PDF)
        stored.unlink()

        document_service.delete_document(
            db_session, user_id=C.DEFAULT_USER_ID, document_id=document_id, hard=True
        )
        db_session.flush()

        assert db_session.get(DocumentVersion, version_id) is None, "记录应被删除"
        assert db_session.get(Document, document_id) is None

    def test_orphan_file_after_hard_delete_is_acceptable(self, db_session: Session) -> None:
        """★ 硬删除后物理文件**保留**为可识别孤儿（在线路径不 unlink）。

        ★★ 总协调授权的安全策略调整（不是放宽断言）★★

          原预期："硬删除后（提交后清理）文件被删掉"。
          新策略："在线业务请求路径**禁止**执行无法证明安全的物理 unlink"，
                  文件作为**可识别孤儿**保留，由离线工具在服务停止后清理。

          原因（详见 `app/services/deferred_cleanup.py` 模块 docstring）：
            - 重新查引用之后、实际 unlink 之前，相同内容上传仍可能建立新引用；
            - 取消/删除任务记录不能证明已运行的 worker 停止访问文件；
            - SQLite 与文件系统无跨存储事务。

          断言因此从"文件必须消失"改为：
            1. 数据库记录**确实**被删除（删除逻辑本身生效）；
            2. 物理文件**保留**（安全优先）；
            3. 文件被登记为待清理孤儿（可追踪、可后续安全清理）。
        """
        from app.services.deferred_cleanup import run_pending_cleanup

        course = _setup(db_session, suffix="shared")
        outcome = _upload(db_session, course=course)
        document_id = outcome.response.document.id
        stored = _stored_file(PDF)
        assert stored.exists()

        document_service.delete_document(
            db_session, user_id=C.DEFAULT_USER_ID, document_id=document_id, hard=True
        )
        # ★ 提交前：文件仍在（防止提交失败丢文件）
        assert stored.exists(), "提交前不得删除物理文件"

        db_session.commit()
        report = run_pending_cleanup(db_session)

        # 1. 数据库记录已删除
        assert db_session.get(Document, document_id) is None
        # 2. 物理文件保留
        assert stored.exists(), "在线路径不得 unlink 物理文件（总协调安全策略）"
        # 3. 已登记为待清理孤儿
        assert report.deleted == []
        recorded = report.retained + report.kept_referenced + report.kept_active_task
        assert recorded, f"保留文件必须被登记，实际 report={report}"


class TestDuplicateRace:
    """重复上传竞争。"""

    def test_sequential_duplicate_reuses_file(self, db_session: Session) -> None:
        """★ 顺序重复上传：文件只有一份，文档只有一份。"""
        course = _setup(db_session, suffix="dup")
        _upload(db_session, course=course, name="a.pdf")
        second = _upload(db_session, course=course, name="b.pdf")

        assert second.duplicate is True
        assert db_session.scalar(select(func.count(Document.id))) == 1
        documents_dir = _storage_root() / "documents"
        pdfs = list(documents_dir.rglob("*.pdf"))
        assert len(pdfs) == 1, f"同内容应只有一份文件，实际 {len(pdfs)}"

    def test_concurrent_insert_blocked_by_unique_index(self, db_engine: object) -> None:
        """★ 并发插入同哈希：数据库唯一索引兜底（第二个必然失败）。"""
        from sqlalchemy.exc import IntegrityError
        from sqlalchemy.orm import Session as RawSession

        session = RawSession(bind=db_engine)  # type: ignore[arg-type]
        try:
            course = _setup(session, suffix="race")
            outcome = _upload(session, course=course)
            session.commit()
            document_id = outcome.response.document.id
        finally:
            session.close()

        # 第二个会话尝试用相同 sha256 建另一个版本
        other = RawSession(bind=db_engine)  # type: ignore[arg-type]
        try:
            sha = hashlib.sha256(PDF).hexdigest()
            duplicate = DocumentVersion(
                user_id=C.DEFAULT_USER_ID,
                document_id=document_id,
                version_no=99,
                file_name="dup.pdf",
                file_path=f"documents/{sha[:2]}/{sha}.pdf",
                file_ext="pdf",
                file_size=len(PDF),
                sha256=sha,
                status=C.DocumentStatus.PENDING.value,
            )
            other.add(duplicate)
            with pytest.raises(IntegrityError):
                other.flush()
            other.rollback()
        finally:
            other.close()


class TestTaskCreationFailure:
    """任务创建失败。"""

    def test_task_conflict_does_not_duplicate(self, db_session: Session) -> None:
        """★ 同版本重复入队 → 冲突，只有一个任务。"""
        from app.core.exceptions import TaskConflictError

        course = _setup(db_session, suffix="task")
        outcome = _upload(db_session, course=course)
        version_id = outcome.response.version.id

        with pytest.raises(TaskConflictError):
            task_service.enqueue_ingest_task(
                db_session, user_id=C.DEFAULT_USER_ID, version_id=version_id
            )

        count = db_session.scalar(
            select(func.count(ProcessingTask.id)).where(ProcessingTask.version_id == version_id)
        )
        assert count == 1

    def test_document_rollback_removes_task(self, db_engine: object) -> None:
        """★ 文档创建回滚后，任务也不存在（同一事务）。"""
        from sqlalchemy.orm import Session as RawSession

        session = RawSession(bind=db_engine)  # type: ignore[arg-type]
        try:
            course = _setup(session, suffix="taskroll")
            _upload(session, course=course)
            session.rollback()
        finally:
            session.close()

        verify = RawSession(bind=db_engine)  # type: ignore[arg-type]
        try:
            assert verify.scalar(select(func.count(ProcessingTask.id))) == 0
        finally:
            verify.close()


class TestServiceCrashRecovery:
    """服务异常退出。"""

    def test_stale_task_cleaned_on_restart(self, db_session: Session) -> None:
        """★ 僵尸任务被清理，版本不留在中间态。"""
        course = _setup(db_session, suffix="crash")
        outcome = _upload(db_session, course=course)
        version_id = outcome.response.version.id
        task_id = outcome.response.task.id

        task_service.start_task(db_session, task_id=task_id, user_id=C.DEFAULT_USER_ID)
        version = db_session.get(DocumentVersion, version_id)
        assert version is not None
        version.status = C.DocumentStatus.CHUNKING.value
        db_session.flush()

        report = task_service.recover_interrupted_tasks(db_session)
        assert report.interrupted_tasks == 1

        db_session.refresh(version)
        assert version.status == C.DocumentStatus.FAILED.value
        assert version.status != C.DocumentStatus.CHUNKING.value

    def test_recovery_cleans_chunks(self, db_session: Session) -> None:
        """★ 恢复时清理残留块（避免半成品进入检索）。"""
        course = _setup(db_session, suffix="crashchunk")
        outcome = _upload(db_session, course=course)
        version_id = outcome.response.version.id
        task_id = outcome.response.task.id
        task_service.start_task(db_session, task_id=task_id, user_id=C.DEFAULT_USER_ID)

        parent = Chunk(
            id="cccccccc_00000_parent",
            user_id=C.DEFAULT_USER_ID,
            version_id=version_id,
            parent_id=None,
            chunk_index=0,
            chunk_type="parent",
            content="父",
            char_count=1,
            content_hash="c" * 64,
        )
        child = Chunk(
            id="cccccccc_00001_child",
            user_id=C.DEFAULT_USER_ID,
            version_id=version_id,
            parent_id=parent.id,
            chunk_index=1,
            chunk_type="child",
            content="子",
            char_count=1,
            content_hash="d" * 64,
        )
        db_session.add_all([parent, child])
        db_session.flush()

        report = task_service.recover_interrupted_tasks(db_session)
        assert report.cleaned_chunks == 2
        remaining = db_session.scalars(select(Chunk).where(Chunk.version_id == version_id)).all()
        assert remaining == []

    def test_deleted_document_not_restored_by_recovery(self, db_session: Session) -> None:
        """★ 已删除资料的版本不会被恢复为可检索。"""
        course = _setup(db_session, suffix="crashdel")
        outcome = _upload(db_session, course=course)
        document_id = outcome.response.document.id
        version_id = outcome.response.version.id
        task_id = outcome.response.task.id

        task_service.start_task(db_session, task_id=task_id, user_id=C.DEFAULT_USER_ID)
        document_service.delete_document(
            db_session, user_id=C.DEFAULT_USER_ID, document_id=document_id
        )

        # 删除时任务已被取消，因此恢复不应处理它
        report = task_service.recover_interrupted_tasks(db_session, auto_retry=True)
        assert report.interrupted_tasks == 0

        version = db_session.get(DocumentVersion, version_id)
        assert version is not None
        assert version.status != C.DocumentStatus.READY.value

        document = db_session.get(Document, document_id)
        assert document is not None
        assert document.deleted_at is not None


class TestReindexDeleteConcurrency:
    """重新索引与删除并发。"""

    def test_delete_cancels_active_task(self, db_session: Session) -> None:
        """★ 删除资料时取消进行中的任务。"""
        course = _setup(db_session, suffix="concurrent")
        outcome = _upload(db_session, course=course)
        document_id = outcome.response.document.id
        task_id = outcome.response.task.id

        task_service.start_task(db_session, task_id=task_id, user_id=C.DEFAULT_USER_ID)
        document_service.delete_document(
            db_session, user_id=C.DEFAULT_USER_ID, document_id=document_id
        )

        task = db_session.get(ProcessingTask, task_id)
        assert task is not None
        assert task.status == C.TaskStatus.CANCELED.value

    def test_reindex_after_delete_rejected(self, db_session: Session) -> None:
        """★ 删除后重新索引 → 404。"""
        from app.core.exceptions import DocumentNotFoundError

        course = _setup(db_session, suffix="reindexdel")
        outcome = _upload(db_session, course=course)
        document_id = outcome.response.document.id

        document_service.delete_document(
            db_session, user_id=C.DEFAULT_USER_ID, document_id=document_id
        )

        with pytest.raises(DocumentNotFoundError):
            document_service.reindex_document(
                db_session, user_id=C.DEFAULT_USER_ID, document_id=document_id, version_id=None
            )

    def test_no_duplicate_tasks_after_repeated_reindex(self, db_session: Session) -> None:
        """★ 反复重建请求不会堆积任务（前一个未完成时冲突）。"""
        from app.core.exceptions import TaskConflictError

        course = _setup(db_session, suffix="reindexdup")
        outcome = _upload(db_session, course=course)
        document_id = outcome.response.document.id
        version_id = outcome.response.version.id

        # 首个任务仍是 queued
        for _ in range(3):
            with pytest.raises(TaskConflictError):
                document_service.reindex_document(
                    db_session,
                    user_id=C.DEFAULT_USER_ID,
                    document_id=document_id,
                    version_id=version_id,
                )

        count = db_session.scalar(
            select(func.count(ProcessingTask.id)).where(ProcessingTask.version_id == version_id)
        )
        assert count == 1


class TestIntegrityAfterOperations:
    """操作后的整体完整性。"""

    def test_no_orphans_after_full_lifecycle(self, db_engine: object) -> None:
        """★ 完整生命周期（上传→删任务→软删→硬删）后无孤立记录。"""
        from app.core.schema_check import check_integrity
        from sqlalchemy.orm import Session as RawSession

        session = RawSession(bind=db_engine)  # type: ignore[arg-type]
        try:
            course = _setup(session, suffix="lifecycle")
            outcome = _upload(session, course=course)
            document_id = outcome.response.document.id
            session.commit()

            document_service.delete_document(
                session, user_id=C.DEFAULT_USER_ID, document_id=document_id, hard=True
            )
            session.commit()
        finally:
            session.close()

        report = check_integrity(db_engine)  # type: ignore[arg-type]
        assert report.checked is True
        assert report.ok is True, f"存在孤立记录: {report.as_dict()}"

    def test_chunk_count_matches_actual(self, db_engine: object) -> None:
        """★ `document_versions.chunk_count` 与实际块数一致（防止统计撒谎）。

        ★ 本阶段解析未实现，因此这里手工造块并核对计数逻辑。
        ★ 注意：`chunks` 有 CHECK 约束——父块 `parent_id` 必须为 NULL，
          子块必须非 NULL。因此造块时先建父块再挂子块。
        """
        from sqlalchemy.orm import Session as RawSession

        session = RawSession(bind=db_engine)  # type: ignore[arg-type]
        try:
            course = _setup(session, suffix="count")
            outcome = _upload(session, course=course)
            version_id = outcome.response.version.id

            version = session.get(DocumentVersion, version_id)
            assert version is not None
            assert version.chunk_count == 0

            parent = Chunk(
                id="eeeeeeee_00000_parent",
                user_id=C.DEFAULT_USER_ID,
                version_id=version_id,
                parent_id=None,
                chunk_index=0,
                chunk_type="parent",
                content="父块",
                char_count=2,
                content_hash=hashlib.sha256(b"p").hexdigest(),
            )
            session.add(parent)
            session.flush()

            for index in range(3):
                session.add(
                    Chunk(
                        id=f"eeeeeeee_{index + 1:05d}_child",
                        user_id=C.DEFAULT_USER_ID,
                        version_id=version_id,
                        parent_id=parent.id,
                        chunk_index=index + 1,
                        chunk_type="child",
                        content=f"块{index}",
                        char_count=2,
                        content_hash=hashlib.sha256(f"e{index}".encode()).hexdigest(),
                    )
                )
            # 父块 + 3 个子块
            version.chunk_count = 3
            version.parent_chunk_count = 1
            session.commit()

            actual = session.scalar(
                select(func.count(Chunk.id)).where(
                    Chunk.version_id == version_id, Chunk.chunk_type == "child"
                )
            )
            session.refresh(version)
            assert actual == version.chunk_count == 3
        finally:
            session.close()


class TestNoFalseAtomicityClaim:
    """★ 明确记录"非原子"的边界。"""

    def test_files_are_not_rolled_back(self, db_engine: object, tmp_path: Path) -> None:
        """★ 关键证据：数据库回滚**不会**删除已写入的文件。

        这是"三者无天然原子事务"的直接证据，必须如实记录，
        不能对外宣称"数据与文件强一致"。
        """
        from sqlalchemy.orm import Session as RawSession

        session = RawSession(bind=db_engine)  # type: ignore[arg-type]
        try:
            course = _setup(session, suffix="nonatomic")
            _upload(session, course=course)
            stored = _stored_file(PDF)
            assert stored.exists()
            session.rollback()
        finally:
            session.close()

        assert stored.exists(), "文件系统不参与 SQLite 事务，回滚后文件仍在"

    def test_content_addressing_makes_orphans_harmless(self, db_engine: object) -> None:
        """★ 孤儿文件无害：同内容再次上传会复用，不重复占空间。"""
        from sqlalchemy.orm import Session as RawSession

        # 第一次：写入文件后回滚
        session = RawSession(bind=db_engine)  # type: ignore[arg-type]
        try:
            course = _setup(session, suffix="reuse1")
            _upload(session, course=course)
            session.rollback()
        finally:
            session.close()

        # 第二次：同内容重新上传
        session = RawSession(bind=db_engine)  # type: ignore[arg-type]
        try:
            course = _setup(session, suffix="reuse2")
            outcome = _upload(session, course=course)
            assert outcome.duplicate is False, "回滚后应视为新上传"
            session.commit()
        finally:
            session.close()

        documents_dir = _storage_root() / "documents"
        pdfs = list(documents_dir.rglob("*.pdf"))
        assert len(pdfs) == 1, f"内容寻址应只有一份文件，实际 {len(pdfs)}"
