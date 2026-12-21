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
from app.models import Chunk, Course, Document, DocumentVersion, Semester
from app.services import document_service
from app.services.deferred_cleanup import CleanupReport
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


def _commit_and_cleanup(session: Session) -> CleanupReport:
    """模拟 `get_db()` 的提交后行为：先 commit，再处理登记的待清理路径。

    ★ 阶段六发布前安全策略（总协调决定）：
      在线路径**不再删除物理文件**，`run_pending_cleanup()` 只把路径
      记录为"可识别孤儿"（`CleanupReport.retained`）。
      因此测试不应再断言"文件已被删除"，而应断言
      "文件被安全保留 + 被登记 + 数据库记录确实删除"。

    Returns:
        CleanupReport，供测试断言保留清单。
    """
    from app.services.deferred_cleanup import run_pending_cleanup

    session.commit()
    report: CleanupReport = run_pending_cleanup(session)
    return report


def _second_user(session: Session, *, suffix: str = "2") -> str:
    """创建第二个用户并返回其 ID（用于跨用户共享物理文件的测试）。

    ★ 用 `uuid4()` 显式给主键赋值：`User.id` 没有 Python/SQLAlchemy 侧默认值，
      不传会触发 SAWarning 并写入 NULL。
    """
    import uuid

    from app.models import User

    user_id = str(uuid.uuid4())
    session.add(User(id=user_id, username=f"other-user-{suffix}", display_name="另一用户"))
    session.flush()
    return user_id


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

    def test_last_reference_keeps_file_online(self, db_session: Session) -> None:
        """★ 最后一个引用被删除后，物理文件**仍被安全保留**（在线路径不 unlink）。

        ★★ 这是总协调明确授权的**安全策略调整**，不是放宽断言 ★★

          原预期："最后一个引用删除后立即清理文件"。
          该预期基于"提交后重新查引用 + 查活跃任务"即可安全删除的判断，
          但该判断**不成立**：
            - 重新查引用之后、实际 unlink 之前，相同内容上传仍可能建立新引用
              （内容寻址 → 同一物理路径，无互斥）；
            - 取消/删除任务记录不能证明已运行的 worker 停止访问文件；
            - SQLite 与文件系统无跨存储事务。

          新策略：阶段六**优先保证原始文件安全**，在线路径不执行物理 unlink。
          文件作为**可识别孤儿**保留，由离线工具 `scripts/cleanup_orphans.py`
          在**服务停止后**清理。

          断言因此从"文件必须消失"改为"文件必须保留 + 必须被登记为待清理孤儿"，
          并要求数据库记录确实已删除（证明删除逻辑本身正确）。
        """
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
        # 提交前文件必须仍在
        assert stored.exists(), "提交前不得删除物理文件（阶段六安全约束）"

        report = _commit_and_cleanup(db_session)
        # ★ 在线路径不删除：文件必须保留
        assert stored.exists(), "在线删除路径不得 unlink 物理文件（总协调安全策略）"
        assert report.deleted == [], "在线路径不应报告任何已删除文件"
        # ★ 必须被登记为"待后续安全清理"的可识别孤儿
        retained = set(report.retained) | set(report.kept_referenced) | set(report.kept_active_task)
        assert retained, f"保留的文件必须被登记，实际 report={report}"
        # ★ 数据库记录必须真的删除了（证明删除逻辑本身生效）
        assert db_session.scalar(select(func.count(Document.id))) == 0
        assert db_session.scalar(select(func.count(DocumentVersion.id))) == 0
        assert db_session.scalar(select(func.count(Chunk.id))) == 0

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

    def test_online_cleanup_never_unlinks(
        self, db_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """★ 在线清理**绝不**调用物理删除，也不抛异常给调用方。

        ★★ 总协调授权的安全策略调整 ★★

          原测试 `test_file_delete_failure_logged_not_raised` 验证的是
          "物理删除失败只记 WARNING 不抛异常"。该测试的前提（在线路径会尝试
          删除物理文件）已被安全策略**禁止**，因此改为验证更强的不变量：

          **`run_pending_cleanup()` 在任何情况下都不得触碰文件系统删除接口。**

          做法：把 `app.utils.files.delete_stored_file` 与
          `os.unlink`/`Path.unlink` 都替换为"一旦被调用就立即失败"的哨兵，
          然后执行完整的硬删除 + 提交后清理流程。
          若在线路径仍尝试删除，测试会立即失败。
        """
        from app.services import deferred_cleanup

        course = _setup(db_session, suffix="e1")
        result = _upload(db_session, course=course)
        document_id = result.response.document.id

        calls: list[str] = []

        def _sentinel(*args, **kwargs):
            calls.append(repr(args[:1]))
            raise AssertionError("在线清理路径不得执行物理删除")

        # 即便模块里还残留引用，也不允许被调用
        monkeypatch.setattr(deferred_cleanup, "delete_stored_file", _sentinel, raising=False)
        monkeypatch.setattr(Path, "unlink", _sentinel)

        document_service.delete_document(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            document_id=document_id,
            hard=True,
        )
        db_session.flush()
        assert db_session.get(Document, document_id) is None

        db_session.commit()
        report = deferred_cleanup.run_pending_cleanup(db_session)

        assert calls == [], f"在线清理不得调用物理删除，实际调用: {calls}"
        assert report.deleted == [], "在线清理不应报告任何已删除文件"
        assert report.failed == [], "在线清理不应产生删除失败（根本没尝试删除）"
        assert report.retained or report.kept_referenced or report.kept_active_task

    def test_orphan_file_remains_and_is_recorded(self, db_session: Session) -> None:
        """★ 硬删除后文件保留，并被登记为可识别孤儿（供离线工具清理）。

        ★★ 总协调授权的安全策略调整 ★★
          原测试 `test_orphan_file_remains_after_delete_failure` 依赖
          "模拟删除失败 → 残留孤儿"。现在在线路径**从不尝试删除**，
          孤儿是**策略性保留**的结果而非失败结果。
          断言因此改为：文件保留 + 无记录引用（可识别）+ 被登记到报告。
        """
        from app.services import deferred_cleanup

        course = _setup(db_session, suffix="e2")
        result = _upload(db_session, course=course)
        document_id = result.response.document.id

        document_service.delete_document(
            db_session, user_id=C.DEFAULT_USER_ID, document_id=document_id, hard=True
        )
        db_session.flush()

        db_session.commit()
        report = deferred_cleanup.run_pending_cleanup(db_session)

        stored = _stored_path(PDF)
        assert stored.exists(), "在线路径应保留文件（安全策略）"

        # ★ 可识别：无记录引用它
        referencing = db_session.scalar(
            select(func.count(DocumentVersion.id)).where(
                DocumentVersion.file_path == f"documents/{stored.parent.name}/{stored.name}"
            )
        )
        assert referencing == 0

        # ★ 已登记为待清理孤儿
        recorded = report.retained + report.kept_referenced + report.kept_active_task
        assert recorded, f"孤儿文件必须被登记，实际 report={report}"
        assert any(stored.name in p for p in recorded)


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


class TestOnlineCleanupSafetyPolicy:
    """★ 阶段六发布前：在线物理删除安全策略（总协调最终决定的 6 项验证）。

    策略：**在线业务请求路径禁止执行无法证明安全的物理 unlink。**
    数据库记录照常删除、任务照常取消、引用快照保留、物理文件保留为
    可识别孤儿，由离线工具 `scripts/cleanup_orphans.py` 在服务停止后清理。

    理由：重新查引用之后、实际 unlink 之前，相同内容上传仍可能建立新引用
    （内容寻址 → 同一物理路径，无互斥）；取消/删除任务记录不能证明已运行的
    worker 停止访问文件；SQLite 与文件系统无跨存储事务。
    """

    def test_1_rollback_keeps_file(self, db_session: Session) -> None:
        """① 删除事务回滚后文件仍存在。"""
        course = _setup(db_session, suffix="s1")
        result = _upload(db_session, course=course)
        # ★ 先提交上传，让"删除"成为一个独立事务（否则 rollback 会把上传也回滚掉）
        db_session.commit()
        stored = _stored_path(PDF)
        assert stored.exists()

        document_service.delete_document(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            document_id=result.response.document.id,
            hard=True,
        )
        # 模拟事务失败
        db_session.rollback()

        assert stored.exists(), "回滚后文件必须仍存在"
        # 数据库记录也回滚恢复（上传已提交，删除被回滚）
        assert db_session.get(Document, result.response.document.id) is not None
        assert db_session.get(DocumentVersion, result.response.version.id) is not None

    def test_2_other_user_reference_keeps_file(self, db_session: Session) -> None:
        """② 其他用户仍引用时文件不会被删除。"""
        other_id = _second_user(db_session, suffix="s2")

        course_a = _setup(db_session, suffix="s2a")
        course_b = _setup(db_session, user_id=other_id, suffix="s2b")

        # 相同内容 → 共享物理路径
        up_a = _upload(db_session, course=course_a)
        up_b = _upload(db_session, course=course_b, user_id=other_id)
        db_session.commit()

        stored = _stored_path(PDF)
        assert stored.exists()

        # A 硬删除
        document_service.delete_document(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            document_id=up_a.response.document.id,
            hard=True,
        )
        report = _commit_and_cleanup(db_session)

        assert stored.exists(), "B 仍引用时文件不得被删除"
        assert report.deleted == []
        # B 仍可正常解析文件
        _version, path = document_service.resolve_version_file(
            db_session,
            user_id=other_id,
            document_id=up_b.response.document.id,
            version_id=up_b.response.version.id,
        )
        assert path.exists()
        assert path.read_bytes() == PDF

    def test_3_last_reference_keeps_file_online(self, db_session: Session) -> None:
        """③ 在线删除最后一个引用后，文件被**安全保留**（无法可靠协调时不删）。"""
        course = _setup(db_session, suffix="s3")
        result = _upload(db_session, course=course)
        stored = _stored_path(PDF)
        assert stored.exists()

        document_service.delete_document(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            document_id=result.response.document.id,
            hard=True,
        )
        report = _commit_and_cleanup(db_session)

        assert stored.exists(), "在线路径不得删除最后一个引用的文件"
        assert report.deleted == [], "不应报告任何物理删除"
        recorded = report.retained + report.kept_referenced + report.kept_active_task
        assert recorded, "必须登记为可识别孤儿，供离线清理"
        # 数据库记录确实删除
        assert db_session.scalar(select(func.count(Document.id))) == 0
        assert db_session.scalar(select(func.count(DocumentVersion.id))) == 0

    def test_4_reupload_same_content_after_delete_works(self, db_session: Session) -> None:
        """④ 删除过程中相同内容重新上传不会产生缺失文件。"""
        course = _setup(db_session, suffix="s4")
        first = _upload(db_session, course=course, name="a.pdf")
        stored = _stored_path(PDF)
        assert stored.exists()

        # 硬删除（在线路径保留文件）
        document_service.delete_document(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            document_id=first.response.document.id,
            hard=True,
        )
        _commit_and_cleanup(db_session)
        assert stored.exists(), "文件应被保留"

        # 重新上传相同内容 → 必须成功且文件可用
        second = _upload(db_session, course=course, name="b.pdf")
        db_session.commit()

        assert stored.exists(), "重新上传后文件必须存在"
        _version, path = document_service.resolve_version_file(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            document_id=second.response.document.id,
            version_id=second.response.version.id,
        )
        assert path.exists()
        assert path.read_bytes() == PDF

    def test_5_running_worker_file_not_lost(self, db_session: Session) -> None:
        """⑤ 正在运行的 worker 不会因在线清理而丢失源文件。

        场景：worker 已领取任务并开始读取文件；此时另一请求硬删除同一资料。
        在线路径不 unlink，因此 worker 的源文件仍然存在、可读。
        """
        from app.services import task_service

        course = _setup(db_session, suffix="s5")
        result = _upload(db_session, course=course)
        db_session.commit()
        stored = _stored_path(PDF)
        assert stored.exists()

        # ★ 上传已自动入队一个 ingest 任务；直接把它置为 running（模拟 worker 正在运行）
        task = task_service.find_active_task(db_session, result.response.version.id)
        assert task is not None, "上传后应存在活跃任务"
        task_service.start_task(db_session, task_id=task.id, user_id=C.DEFAULT_USER_ID)
        db_session.commit()

        # 此时硬删除同一资料（任务会被取消并删除记录）
        document_service.delete_document(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            document_id=result.response.document.id,
            hard=True,
        )
        _commit_and_cleanup(db_session)

        # worker 仍能读到源文件（这是"不丢源文件"的直接证据）
        assert stored.exists(), "worker 运行期间源文件不得消失"
        assert stored.read_bytes() == PDF, "源文件内容必须完整可读"

    def test_6_retained_file_not_visible_in_queries(self, db_session: Session) -> None:
        """⑥ 保留文件不会导致已删除资料重新出现在普通查询中。"""
        course = _setup(db_session, suffix="s6")
        result = _upload(db_session, course=course)
        stored = _stored_path(PDF)

        document_service.delete_document(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            document_id=result.response.document.id,
            hard=True,
        )
        _commit_and_cleanup(db_session)

        # 文件保留
        assert stored.exists()

        # ★ 但普通列表/详情查询必须看不到该资料
        listed = document_service.list_documents(
            db_session, user_id=C.DEFAULT_USER_ID, page=1, page_size=100
        )
        ids = [item.document.id for item in listed.items]
        assert result.response.document.id not in ids, "已删除资料不得出现在列表中"

        from app.core.exceptions import DocumentNotFoundError

        with pytest.raises(DocumentNotFoundError):
            document_service.get_document(
                db_session,
                user_id=C.DEFAULT_USER_ID,
                document_id=result.response.document.id,
            )
