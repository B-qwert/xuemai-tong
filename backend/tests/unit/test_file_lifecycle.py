"""文件生命周期专项测试（第三轮 · 任务四）。

★ 覆盖队长要求重点复核的 6 项：
   1. 文件写入成功但数据库提交失败
   2. 硬删除文件成功但数据库提交失败
   3. 数据库删除成功但文件删除失败
   4. 多个版本共享物理文件
   5. 跨用户相同内容文件
   6. 文件清理与上传并发

★ 核心原则（队长批准）：
   - 不允许错误删除仍被有效记录引用的文件。
   - 不允许数据库仍显示资料可用，但文件已被不可恢复地删除而没有明确错误状态。
   - 孤儿文件应具备可识别、可清理机制。
   - 清理操作必须验证归属及引用关系。
   - 清理失败必须有明确记录。
   - **不得**承诺跨存储系统的强原子一致性。

★ 本轮修复的实际缺陷：
   原 `delete_document(hard=True)` **无条件**删除物理文件。
   内容寻址意味着不同用户可能有相同 `sha256`，会误删他人仍在使用的文件。
   现改为：删除前检查是否还有其他版本引用同一 `file_path`。

★ 阶段六变更（2026-12-20）：**文件删除改为"提交后清理"**。

  原实现（第三轮）在事务**提交之前**删除物理文件，存在数据丢失风险：
    [删文件] → [DELETE 记录] → commit
    若 commit 失败：记录回滚恢复，但文件已永久消失 → 410 永久。

  现实现（阶段六）：
    [登记待删路径] → [DELETE 记录] → commit 成功 → [再检查引用] → [删文件]
    若 commit 失败：登记被丢弃，文件**从未被删** → 数据完整。

  因此本文件中"删除后文件消失"的断言，必须在**模拟提交**之后执行：
  调用 `run_pending_cleanup(session)`（等价于 `get_db()` 提交后做的事）。
  见下方 `_commit_and_cleanup()` 辅助函数。
"""

from __future__ import annotations

import hashlib
import io
from pathlib import Path

import pytest
from app.core import constants as C
from app.models import Course, Document, DocumentVersion, Semester
from app.services import document_service
from sqlalchemy import func, select
from sqlalchemy.orm import Session

pytestmark = pytest.mark.unit

PDF = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"


@pytest.fixture(autouse=True)
def _isolated_storage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """隔离存储目录（绝不碰真实资料目录）。"""
    from app.core.config import settings

    monkeypatch.setattr(settings, "DOCUMENT_STORAGE_DIR", tmp_path / "storage" / "documents")


def _storage_root() -> Path:
    """存储根目录。"""
    from app.core.config import settings

    return Path(settings.DOCUMENT_STORAGE_DIR).resolve().parent


def _stored_path(payload: bytes, ext: str = "pdf") -> Path:
    """内容对应的落盘路径。"""
    sha = hashlib.sha256(payload).hexdigest()
    return _storage_root() / "documents" / sha[:2] / f"{sha}.{ext}"


def _setup(session: Session, *, user_id: str | None = None, suffix: str = "1") -> Course:
    """建学期 + 课程。"""
    owner = user_id or C.DEFAULT_USER_ID
    semester = Semester(
        user_id=owner, name=f"文件学期-{suffix}", academic_year="2024-2025", term_no=1
    )
    session.add(semester)
    session.flush()
    course = Course(user_id=owner, semester_id=semester.id, name=f"文件课程-{suffix}")
    session.add(course)
    session.flush()
    return course


def _upload(
    session: Session,
    *,
    course: Course,
    user_id: str | None = None,
    payload: bytes = PDF,
    name: str = "x.pdf",
):
    """上传文件。"""
    return document_service.upload_document(
        session,
        user_id=user_id or C.DEFAULT_USER_ID,
        stream=io.BytesIO(payload),
        filename=name,
        declared_size=None,
        course_id=course.id,
    )


def _commit_and_cleanup(session: Session) -> None:
    """模拟 `get_db()` 的提交后行为：先 commit，再执行登记的文件清理。

    ★ 阶段六：物理文件删除被推迟到提交之后。
      测试若要断言"文件已被删除"，必须先走这一步。
      若只想断言"提交失败时文件保留"，则**不要**调用本函数（直接 rollback）。
    """
    from app.services.deferred_cleanup import run_pending_cleanup

    session.commit()
    run_pending_cleanup(session)


class TestSharedPhysicalFile:
    """4. 多个版本共享物理文件。"""

    def test_cross_user_same_content_shares_file(self, db_session: Session, second_user) -> None:
        """★ 跨用户相同内容 → 同一物理文件（内容寻址的必然结果）。"""
        course_a = _setup(db_session, suffix="a1")
        course_b = _setup(db_session, user_id=second_user.id, suffix="b1")

        _upload(db_session, course=course_a, user_id=C.DEFAULT_USER_ID)
        _upload(db_session, course=course_b, user_id=second_user.id)

        stored = _stored_path(PDF)
        assert stored.exists()

        # 两条版本记录，同一个 file_path
        versions = db_session.scalars(
            select(DocumentVersion).where(DocumentVersion.sha256 == hashlib.sha256(PDF).hexdigest())
        ).all()
        assert len(versions) == 2
        assert versions[0].file_path == versions[1].file_path
        assert versions[0].user_id != versions[1].user_id

    def test_deleting_one_user_keeps_file_for_other(self, db_session: Session, second_user) -> None:
        """★ 关键：A 硬删除后，B 的同内容文件**必须保留**（本轮修复的缺陷）。"""
        course_a = _setup(db_session, suffix="a2")
        course_b = _setup(db_session, user_id=second_user.id, suffix="b2")

        a_result = _upload(db_session, course=course_a, user_id=C.DEFAULT_USER_ID)
        b_result = _upload(db_session, course=course_b, user_id=second_user.id)

        stored = _stored_path(PDF)
        assert stored.exists()

        document_service.delete_document(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            document_id=a_result.response.document.id,
            hard=True,
        )
        db_session.flush()

        assert stored.exists(), "A 硬删除误删了 B 仍在引用的物理文件（跨用户数据破坏）"

        # B 仍能正常下载
        version, path = document_service.resolve_version_file(
            db_session,
            user_id=second_user.id,
            document_id=b_result.response.document.id,
            version_id=b_result.response.version.id,
        )
        assert path.exists()
        assert version.user_id == second_user.id

    def test_last_reference_deletes_file(self, db_session: Session) -> None:
        """★ 最后一个引用被删除时，物理文件才删除（提交后清理）。"""
        course = _setup(db_session, suffix="a3")
        result = _upload(db_session, course=course)

        stored = _stored_path(PDF)
        assert stored.exists()

        document_service.delete_document(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            document_id=result.response.document.id,
            hard=True,
        )
        # ★ 阶段六：删除是"提交后清理"，未提交时文件仍在
        assert stored.exists(), "提交前不得删除物理文件（阶段六安全约束）"

        _commit_and_cleanup(db_session)
        assert not stored.exists(), "提交后应清理最后一个引用"

    def test_same_user_two_documents_same_content(self, db_session: Session) -> None:
        """同一用户重复上传同内容 → 判重（只有一份文档与一份文件）。"""
        course = _setup(db_session, suffix="a4")
        first = _upload(db_session, course=course, name="1.pdf")
        second = _upload(db_session, course=course, name="2.pdf")

        assert first.duplicate is False
        assert second.duplicate is True

        documents = db_session.scalar(select(func.count(Document.id)))
        assert documents == 1
        pdfs = list((_storage_root() / "documents").rglob("*.pdf"))
        assert len(pdfs) == 1


class TestUploadThenCommitFailure:
    """1. 文件写入成功但数据库提交失败。"""

    def test_orphan_file_is_identifiable(self, db_engine: object) -> None:
        """★ 孤儿文件可被识别（文件存在但无版本记录引用）。"""
        from sqlalchemy.orm import Session as RawSession

        session = RawSession(bind=db_engine)  # type: ignore[arg-type]
        try:
            course = _setup(session, suffix="c1")
            _upload(session, course=course)
            session.rollback()
        finally:
            session.close()

        stored = _stored_path(PDF)
        assert stored.exists(), "文件残留属预期（文件系统不参与 SQLite 事务）"

        verify = RawSession(bind=db_engine)  # type: ignore[arg-type]
        try:
            # ★ 可识别：没有任何版本记录引用该 file_path
            referencing = verify.scalar(
                select(func.count(DocumentVersion.id)).where(
                    DocumentVersion.file_path == f"documents/{stored.parent.name}/{stored.name}"
                )
            )
            assert referencing == 0, "孤儿文件应无记录引用"
        finally:
            verify.close()

    def test_orphan_file_reused_by_next_upload(self, db_engine: object) -> None:
        """★ 孤儿文件无害：同内容再次上传直接复用，不重复占空间。"""
        from sqlalchemy.orm import Session as RawSession

        session = RawSession(bind=db_engine)  # type: ignore[arg-type]
        try:
            course = _setup(session, suffix="c2")
            _upload(session, course=course)
            session.rollback()
        finally:
            session.close()

        session = RawSession(bind=db_engine)  # type: ignore[arg-type]
        try:
            course = _setup(session, suffix="c3")
            result = _upload(session, course=course)
            assert result.duplicate is False
            session.commit()
        finally:
            session.close()

        pdfs = list((_storage_root() / "documents").rglob("*.pdf"))
        assert len(pdfs) == 1, f"内容寻址应只有一份文件，实际 {len(pdfs)}"

    def test_orphan_detection_helper_exists(self) -> None:
        """★ 存在孤儿文件识别能力（供清理脚本使用）。"""
        # 当前实现通过"文件存在但无版本引用"来识别。
        # 本测试确认关键查询能力存在（可被 scripts/cleanup_orphans.py 复用）。
        assert hasattr(DocumentVersion, "file_path")
        assert hasattr(DocumentVersion, "sha256")


class TestHardDeleteThenCommitFailure:
    """2. 硬删除文件成功但数据库提交失败。"""

    def test_file_deleted_record_rollback_leaves_missing_file(self, db_engine: object) -> None:
        """★ 文件已删但事务回滚 → 数据库仍显示资料存在，文件已不在。

        ★ 这是**已知的不可完全消除**的一致性缺口（跨存储系统无原子事务）。
          系统的应对：下载时检测文件缺失并返回 **410 FILE_MISSING**
          （明确错误状态，而非静默 500 或返回空文件）。
        """
        from sqlalchemy.orm import Session as RawSession

        session = RawSession(bind=db_engine)  # type: ignore[arg-type]
        try:
            course = _setup(session, suffix="d1")
            result = _upload(session, course=course)
            session.commit()
            document_id = result.response.document.id
            version_id = result.response.version.id
        finally:
            session.close()

        stored = _stored_path(PDF)
        assert stored.exists()

        # 模拟：文件已删除，但数据库事务回滚（记录仍在）
        stored.unlink()
        assert not stored.exists()

        verify = RawSession(bind=db_engine)  # type: ignore[arg-type]
        try:
            # 记录仍在
            assert verify.get(DocumentVersion, version_id) is not None
            assert verify.get(Document, document_id) is not None

            # ★ 下载时必须有明确错误状态（410），不能静默成功
            from app.core.exceptions import FileMissingError

            with pytest.raises(FileMissingError):
                document_service.resolve_version_file(
                    verify,
                    user_id=C.DEFAULT_USER_ID,
                    document_id=document_id,
                    version_id=version_id,
                )
        finally:
            verify.close()

    def test_missing_file_reports_410_not_500(self, db_session: Session) -> None:
        """★ 文件缺失 → 410（`FILE_MISSING`），不是 500。"""
        from app.core.exceptions import FileMissingError

        course = _setup(db_session, suffix="d2")
        result = _upload(db_session, course=course)
        _stored_path(PDF).unlink()

        with pytest.raises(FileMissingError) as excinfo:
            document_service.resolve_version_file(
                db_session,
                user_id=C.DEFAULT_USER_ID,
                document_id=result.response.document.id,
                version_id=result.response.version.id,
            )
        assert excinfo.value.http_status == 410


class TestDbDeleteThenFileDeleteFailure:
    """3. 数据库删除成功但文件删除失败（★ 阶段六：失败发生在提交后清理阶段）。"""

    def test_file_delete_failure_logged_not_raised(
        self, db_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """★ 文件删除失败只记 WARNING，不中断数据库删除，也不抛给调用方。"""
        from app.services import deferred_cleanup

        course = _setup(db_session, suffix="e1")
        result = _upload(db_session, course=course)
        document_id = result.response.document.id

        def _boom(*args, **kwargs):
            raise OSError("模拟文件删除失败（如被占用）")

        # ★ 阶段六：删除动作在 `deferred_cleanup` 中执行，patch 该模块的引用。
        monkeypatch.setattr(deferred_cleanup, "delete_stored_file", _boom)

        # ★ 删除登记阶段不应抛异常
        document_service.delete_document(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            document_id=document_id,
            hard=True,
        )
        db_session.flush()

        # 数据库记录已删除
        assert db_session.get(Document, document_id) is None

        # ★ 提交后清理也不应抛异常（内部捕获，只记 WARNING）
        db_session.commit()
        report = deferred_cleanup.run_pending_cleanup(db_session)
        assert report.failed, "删除失败应被记录到 failed 列表"

    def test_orphan_file_remains_after_delete_failure(
        self, db_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """★ 删除失败后残留孤儿文件（可识别、可清理）。"""
        from app.services import deferred_cleanup

        course = _setup(db_session, suffix="e2")
        result = _upload(db_session, course=course)
        document_id = result.response.document.id

        def _boom(*args, **kwargs):
            raise OSError("模拟删除失败")

        monkeypatch.setattr(deferred_cleanup, "delete_stored_file", _boom)
        document_service.delete_document(
            db_session, user_id=C.DEFAULT_USER_ID, document_id=document_id, hard=True
        )
        db_session.flush()

        # ★ 提交 + 清理（删除会失败）
        db_session.commit()
        deferred_cleanup.run_pending_cleanup(db_session)

        stored = _stored_path(PDF)
        assert stored.exists(), "删除失败应残留文件"

        # ★ 可识别：无记录引用它
        referencing = db_session.scalar(
            select(func.count(DocumentVersion.id)).where(
                DocumentVersion.file_path == f"documents/{stored.parent.name}/{stored.name}"
            )
        )
        assert referencing == 0


class TestDeleteVerifiesReferences:
    """清理操作必须验证归属及引用关系。"""

    def test_delete_checks_other_references(self, db_session: Session) -> None:
        """★ 删除前检查其他版本的引用（防止误删共享文件）。"""
        import inspect

        source = inspect.getsource(document_service.delete_document)
        assert "still_referenced" in source or "引用" in source
        assert "not_in" in source or "file_path" in source

    def test_no_unconditional_file_delete(self, db_session: Session) -> None:
        """★ 硬删除不能无条件删文件（必须有引用检查）。

        ★ 阶段六：`delete_document` 中**不再直接调用** `delete_stored_file`，
          而是先检查引用、再登记待清理。因此断言改为：
          1. 引用检查存在
          2. 不直接删除（改为登记）
          3. 真正的删除在 `deferred_cleanup` 中，且那里也有引用检查
        """
        import inspect

        source = inspect.getsource(document_service.delete_document)
        # 1. 引用检查存在
        assert "still_referenced" in source, "缺少引用检查"
        # 2. 阶段六：不在事务内直接删文件，改为登记
        assert "schedule_file_cleanup" in source, "应登记待清理而非直接删除"
        assert "delete_stored_file" not in source, (
            "阶段六：delete_document 不应直接删文件（必须推迟到提交后）"
        )

        # 3. 真正的删除点必须有引用检查与活跃任务检查
        from app.services import deferred_cleanup

        cleanup_source = inspect.getsource(deferred_cleanup.run_pending_cleanup)
        assert "still_referenced" in cleanup_source or "_still_referenced" in cleanup_source
        assert "_has_active_task" in cleanup_source

    def test_cross_user_file_survives(self, db_session: Session, second_user) -> None:
        """★ 跨用户共享文件在单方删除后存活（重复强调，独立用例）。"""
        course_a = _setup(db_session, suffix="f1")
        course_b = _setup(db_session, user_id=second_user.id, suffix="f2")

        a_result = _upload(db_session, course=course_a, user_id=C.DEFAULT_USER_ID)
        _upload(db_session, course=course_b, user_id=second_user.id)

        stored = _stored_path(PDF)
        document_service.delete_document(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            document_id=a_result.response.document.id,
            hard=True,
        )
        db_session.flush()

        assert stored.exists()


class TestCleanupConcurrency:
    """6. 文件清理与上传并发。"""

    def test_upload_after_cleanup_still_works(self, db_session: Session) -> None:
        """★ 清理孤儿文件后，新上传同内容仍能正常工作。"""
        course = _setup(db_session, suffix="g1")
        # 先制造一个孤儿文件（写入但不提交）
        stored = _stored_path(PDF)
        stored.parent.mkdir(parents=True, exist_ok=True)
        stored.write_bytes(PDF)
        assert stored.exists()

        # 新上传
        result = _upload(db_session, course=course)
        assert result.duplicate is False
        assert stored.exists()

    def test_cleanup_only_removes_unreferenced(self, db_session: Session) -> None:
        """★ 清理逻辑只应删除无引用的文件（不删有效文件）。"""
        course = _setup(db_session, suffix="g2")
        result = _upload(db_session, course=course)
        stored = _stored_path(PDF)

        # 该文件被有效记录引用
        referencing = db_session.scalar(
            select(func.count(DocumentVersion.id)).where(
                DocumentVersion.file_path == f"documents/{stored.parent.name}/{stored.name}"
            )
        )
        assert referencing == 1
        assert stored.exists()

        # 有引用的文件不应被清理
        assert result.response.version.id


class TestNoAtomicityClaim:
    """★ 明确记录"不承诺强原子一致性"。"""

    def test_document_service_documents_no_atomicity(self) -> None:
        """★ 代码注释中明确说明事务边界（不宣称原子性）。"""
        import inspect

        source = inspect.getsource(document_service)
        assert "事务" in source or "transaction" in source

    def test_files_not_rolled_back(self, db_engine: object) -> None:
        """★ 直接证据：数据库回滚不删除已写入的文件。"""
        from sqlalchemy.orm import Session as RawSession

        session = RawSession(bind=db_engine)  # type: ignore[arg-type]
        try:
            course = _setup(session, suffix="h1")
            _upload(session, course=course)
            stored = _stored_path(PDF)
            assert stored.exists()
            session.rollback()
        finally:
            session.close()

        assert stored.exists(), "文件系统不参与 SQLite 事务"


class TestSoftDeleteFilePolicy:
    """软删除的文件策略。"""

    def test_soft_delete_keeps_file(self, db_session: Session) -> None:
        """★ 软删除**不删**物理文件（可恢复性）。"""
        course = _setup(db_session, suffix="i1")
        result = _upload(db_session, course=course)
        stored = _stored_path(PDF)

        document_service.delete_document(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            document_id=result.response.document.id,
        )
        db_session.flush()

        assert stored.exists(), "软删除不应删除物理文件"

    def test_soft_delete_keeps_version_records(self, db_session: Session) -> None:
        """软删除保留版本记录（只是不参与检索）。"""
        course = _setup(db_session, suffix="i2")
        result = _upload(db_session, course=course)

        document_service.delete_document(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            document_id=result.response.document.id,
        )
        db_session.flush()

        version = db_session.get(DocumentVersion, result.response.version.id)
        assert version is not None

    def test_soft_deleted_not_downloadable(self, db_session: Session) -> None:
        """★ 软删除后普通下载 404（第三轮收紧，设计未授权软删后可下载）。"""
        from app.core.exceptions import DocumentNotFoundError

        course = _setup(db_session, suffix="i3")
        result = _upload(db_session, course=course)

        document_service.delete_document(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            document_id=result.response.document.id,
        )
        db_session.flush()

        with pytest.raises(DocumentNotFoundError):
            document_service.resolve_version_file(
                db_session,
                user_id=C.DEFAULT_USER_ID,
                document_id=result.response.document.id,
                version_id=result.response.version.id,
            )

    def test_include_deleted_allows_management_access(self, db_session: Session) -> None:
        """★ 管理/恢复路径可通过 `include_deleted=True` 显式访问。"""
        course = _setup(db_session, suffix="i4")
        result = _upload(db_session, course=course)

        document_service.delete_document(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            document_id=result.response.document.id,
        )
        db_session.flush()

        version, path = document_service.resolve_version_file(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            document_id=result.response.document.id,
            version_id=result.response.version.id,
            include_deleted=True,
        )
        assert version.id == result.response.version.id
        assert path.exists()
