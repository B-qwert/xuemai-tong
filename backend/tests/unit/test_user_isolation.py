"""本地用户与数据隔离测试。

覆盖（任务要求第 10 项）：
- 统一当前用户入口（服务端固定默认用户，**不读客户端参数**）
- 至少两个合成用户验证隔离
- 跨用户访问返回 **404**（不是 403，避免泄露资源存在性）
- 所有业务查询带 `user_id` 过滤
- 数据库关系不允许跨用户错误关联
- 向量检索保留 `user_id` 过滤能力（INV-3 候选集）
- 文件访问归属校验
"""

from __future__ import annotations

import pytest
from app.core import constants as C
from app.core.security import DEFAULT_LOCAL_USER, resolve_current_user
from app.models import Course, Document, Semester
from app.services import course_service, document_service, knowledge_ports, semester_service
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.conftest import SyntheticUser

pytestmark = pytest.mark.unit


def _make_semester(session: Session, user_id: str, name: str) -> Semester:
    """直接建一个学期（绕过 service，用于构造跨用户数据）。"""
    semester = Semester(
        user_id=user_id,
        name=name,
        academic_year="2024-2025",
        term_no=1,
    )
    session.add(semester)
    session.flush()
    return semester


def _make_course(session: Session, user_id: str, semester_id: str, name: str) -> Course:
    """直接建一个课程。"""
    course = Course(user_id=user_id, semester_id=semester_id, name=name)
    session.add(course)
    session.flush()
    return course


class TestCurrentUser:
    """统一当前用户入口。"""

    def test_resolves_default_local_user(self, db_session: Session) -> None:
        """★ P0 恒返回默认本地用户。"""
        user = resolve_current_user(db_session)
        assert user.id == C.DEFAULT_USER_ID
        assert user.username == C.DEFAULT_USERNAME

    def test_default_user_constant_matches_db(self, db_session: Session) -> None:
        """常量与数据库首行一致。"""
        user = resolve_current_user(db_session)
        assert user.id == DEFAULT_LOCAL_USER.id
        assert user.display_name == DEFAULT_LOCAL_USER.display_name

    def test_missing_default_user_raises(self, db_session: Session) -> None:
        """★ 默认用户缺失时必须报错，不得静默降级为"无归属"。"""
        from app.models import User

        db_session.execute(User.__table__.delete().where(User.id == C.DEFAULT_USER_ID))
        db_session.flush()
        with pytest.raises(RuntimeError, match="默认本地用户"):
            resolve_current_user(db_session)


class TestSemesterIsolation:
    """学期隔离。"""

    def test_list_only_returns_own_semesters(
        self, db_session: Session, second_user: SyntheticUser
    ) -> None:
        """★ 列表只返回当前用户的学期。"""
        _make_semester(db_session, C.DEFAULT_USER_ID, "我的学期")
        _make_semester(db_session, second_user.id, "他人学期")

        page = semester_service.list_semesters(
            db_session, user_id=C.DEFAULT_USER_ID, page=1, page_size=20
        )
        names = [item.name for item in page.items]
        assert "我的学期" in names
        assert "他人学期" not in names

    def test_detail_of_other_user_returns_404(
        self, db_session: Session, second_user: SyntheticUser
    ) -> None:
        """★ 跨用户详情返回 404（不是 403）。"""
        from app.core.exceptions import SemesterNotFoundError

        other = _make_semester(db_session, second_user.id, "他人学期")
        with pytest.raises(SemesterNotFoundError) as excinfo:
            semester_service.get_semester(
                db_session, user_id=C.DEFAULT_USER_ID, semester_id=other.id
            )
        assert excinfo.value.http_status == 404

    def test_update_other_user_returns_404(
        self, db_session: Session, second_user: SyntheticUser
    ) -> None:
        """★ 跨用户更新返回 404，且不修改数据。"""
        from app.core.exceptions import SemesterNotFoundError
        from app.schemas.semester import SemesterUpdate

        other = _make_semester(db_session, second_user.id, "他人学期")
        with pytest.raises(SemesterNotFoundError):
            semester_service.update_semester(
                db_session,
                user_id=C.DEFAULT_USER_ID,
                semester_id=other.id,
                payload=SemesterUpdate(name="被篡改"),
            )
        db_session.refresh(other)
        assert other.name == "他人学期"

    def test_delete_other_user_returns_404(
        self, db_session: Session, second_user: SyntheticUser
    ) -> None:
        """★ 跨用户删除返回 404，且数据仍存在。"""
        from app.core.exceptions import SemesterNotFoundError

        other = _make_semester(db_session, second_user.id, "他人学期")
        with pytest.raises(SemesterNotFoundError):
            semester_service.delete_semester(
                db_session, user_id=C.DEFAULT_USER_ID, semester_id=other.id
            )
        assert db_session.scalar(select(Semester).where(Semester.id == other.id)) is not None

    def test_same_name_allowed_across_users(
        self, db_session: Session, second_user: SyntheticUser
    ) -> None:
        """★ 不同用户可使用同名学期（唯一约束是 `(user_id, name)`）。"""
        from app.schemas.semester import SemesterCreate

        _make_semester(db_session, second_user.id, "同名学期")
        created = semester_service.create_semester(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            payload=SemesterCreate(name="同名学期", academic_year="2024-2025", term_no=1),
        )
        assert created.name == "同名学期"


class TestCourseIsolation:
    """课程隔离与跨用户关联防护。"""

    def test_list_only_returns_own_courses(
        self, db_session: Session, second_user: SyntheticUser
    ) -> None:
        """列表只返回当前用户的课程。"""
        own_semester = _make_semester(db_session, C.DEFAULT_USER_ID, "我的学期")
        other_semester = _make_semester(db_session, second_user.id, "他人学期")
        _make_course(db_session, C.DEFAULT_USER_ID, own_semester.id, "我的课程")
        _make_course(db_session, second_user.id, other_semester.id, "他人课程")

        page = course_service.list_courses(
            db_session, user_id=C.DEFAULT_USER_ID, page=1, page_size=20
        )
        names = [item.name for item in page.items]
        assert "我的课程" in names
        assert "他人课程" not in names

    def test_create_course_under_other_users_semester_rejected(
        self, db_session: Session, second_user: SyntheticUser
    ) -> None:
        """★ 关键：不得把课程挂到别人的学期下（跨用户错误关联）。"""
        from app.core.exceptions import SemesterNotFoundError
        from app.schemas.course import CourseCreate

        other_semester = _make_semester(db_session, second_user.id, "他人学期")
        with pytest.raises(SemesterNotFoundError):
            course_service.create_course(
                db_session,
                user_id=C.DEFAULT_USER_ID,
                payload=CourseCreate(semester_id=other_semester.id, name="越权课程"),
            )

    def test_detail_of_other_user_course_returns_404(
        self, db_session: Session, second_user: SyntheticUser
    ) -> None:
        """跨用户课程详情 → 404。"""
        from app.core.exceptions import CourseNotFoundError

        other_semester = _make_semester(db_session, second_user.id, "他人学期")
        other_course = _make_course(db_session, second_user.id, other_semester.id, "他人课程")
        with pytest.raises(CourseNotFoundError):
            course_service.get_course(
                db_session, user_id=C.DEFAULT_USER_ID, course_id=other_course.id
            )


class TestDocumentIsolation:
    """资料隔离与文件访问归属。"""

    def _build_document(
        self, session: Session, *, user_id: str, title: str
    ) -> tuple[Document, object]:
        """构造文档 + 版本（用于归属测试）。"""
        from app.models import DocumentVersion

        semester = _make_semester(session, user_id, f"{title}-学期")
        course = _make_course(session, user_id, semester.id, f"{title}-课程")
        document = Document(user_id=user_id, course_id=course.id, title=title)
        session.add(document)
        session.flush()
        version = DocumentVersion(
            user_id=user_id,
            document_id=document.id,
            version_no=1,
            file_name=f"{title}.pdf",
            file_path="documents/aa/nonexistent.pdf",
            file_ext="pdf",
            file_size=100,
            sha256=(user_id[:8] + "0" * 56)[:64],
            status=C.DocumentStatus.READY.value,
            chunk_count=1,
        )
        session.add(version)
        session.flush()
        document.current_version_id = version.id
        session.flush()
        return document, version

    def test_list_only_returns_own_documents(
        self, db_session: Session, second_user: SyntheticUser
    ) -> None:
        """列表只返回当前用户的文档。"""
        self._build_document(db_session, user_id=C.DEFAULT_USER_ID, title="我的资料")
        self._build_document(db_session, user_id=second_user.id, title="他人资料")

        page = document_service.list_documents(
            db_session, user_id=C.DEFAULT_USER_ID, page=1, page_size=20
        )
        titles = [item.title for item in page.items]
        assert "我的资料" in titles
        assert "他人资料" not in titles

    def test_detail_of_other_user_document_returns_404(
        self, db_session: Session, second_user: SyntheticUser
    ) -> None:
        """★ 跨用户文档详情 → 404。"""
        from app.core.exceptions import DocumentNotFoundError

        other, _ = self._build_document(db_session, user_id=second_user.id, title="他人资料")
        with pytest.raises(DocumentNotFoundError):
            document_service.get_document(
                db_session, user_id=C.DEFAULT_USER_ID, document_id=other.id
            )

    def test_delete_other_user_document_returns_404(
        self, db_session: Session, second_user: SyntheticUser
    ) -> None:
        """★ 跨用户删除 → 404，且文档未被软删除。"""
        from app.core.exceptions import DocumentNotFoundError

        other, _ = self._build_document(db_session, user_id=second_user.id, title="他人资料")
        with pytest.raises(DocumentNotFoundError):
            document_service.delete_document(
                db_session, user_id=C.DEFAULT_USER_ID, document_id=other.id
            )
        db_session.refresh(other)
        assert other.deleted_at is None

    def test_file_access_of_other_user_returns_404(
        self, db_session: Session, second_user: SyntheticUser
    ) -> None:
        """★ 文件下载/预览的归属校验（不因文件存在就放行）。"""
        from app.core.exceptions import DocumentNotFoundError

        other, other_version = self._build_document(
            db_session, user_id=second_user.id, title="他人资料"
        )
        with pytest.raises(DocumentNotFoundError):
            document_service.resolve_version_file(
                db_session,
                user_id=C.DEFAULT_USER_ID,
                document_id=other.id,
                version_id=other_version.id,
            )


class TestRetrievalUserFilter:
    """向量/BM25 检索必须保留 `user_id` 过滤能力（U-07 / U-08 / U-23）。"""

    def test_eligible_versions_scoped_by_user(
        self, db_session: Session, second_user: SyntheticUser
    ) -> None:
        """★ 可检索版本集合按用户隔离（INV-3 第 1 层）。"""
        from app.models import DocumentVersion

        semester = _make_semester(db_session, second_user.id, "他人学期")
        course = _make_course(db_session, second_user.id, semester.id, "他人课程")
        document = Document(user_id=second_user.id, course_id=course.id, title="他人资料")
        db_session.add(document)
        db_session.flush()
        version = DocumentVersion(
            user_id=second_user.id,
            document_id=document.id,
            version_no=1,
            file_name="x.pdf",
            file_path="documents/aa/x.pdf",
            file_ext="pdf",
            file_size=10,
            sha256="c" * 64,
            status=C.DocumentStatus.READY.value,
            chunk_count=3,
        )
        db_session.add(version)
        db_session.flush()
        document.current_version_id = version.id
        db_session.flush()

        own_scope = knowledge_ports.Scope(user_id=C.DEFAULT_USER_ID)
        other_scope = knowledge_ports.Scope(user_id=second_user.id)

        assert version.id not in knowledge_ports.eligible_version_ids(db_session, own_scope)
        assert version.id in knowledge_ports.eligible_version_ids(db_session, other_scope)

    def test_bm25_corpus_scoped_by_user(
        self, db_session: Session, second_user: SyntheticUser
    ) -> None:
        """★ BM25 语料查询带 `user_id` 条件。"""
        scope = knowledge_ports.Scope(user_id=second_user.id)
        statement = knowledge_ports.bm25_corpus_statement(scope)
        compiled = str(statement.compile(compile_kwargs={"literal_binds": True}))
        assert "chunks.user_id" in compiled

    def test_eligible_requires_ready_status(self, db_session: Session) -> None:
        """★ INV-3：非 ready 版本不得进入候选集。"""
        from app.models import DocumentVersion

        semester = _make_semester(db_session, C.DEFAULT_USER_ID, "学期")
        course = _make_course(db_session, C.DEFAULT_USER_ID, semester.id, "课程")
        document = Document(user_id=C.DEFAULT_USER_ID, course_id=course.id, title="资料")
        db_session.add(document)
        db_session.flush()
        version = DocumentVersion(
            user_id=C.DEFAULT_USER_ID,
            document_id=document.id,
            version_no=1,
            file_name="x.pdf",
            file_path="documents/aa/x.pdf",
            file_ext="pdf",
            file_size=10,
            sha256="d" * 64,
            status=C.DocumentStatus.EMBEDDING.value,
            chunk_count=5,
        )
        db_session.add(version)
        db_session.flush()
        document.current_version_id = version.id
        db_session.flush()

        scope = knowledge_ports.Scope(user_id=C.DEFAULT_USER_ID)
        assert knowledge_ports.eligible_version_ids(db_session, scope) == []

    def test_eligible_excludes_deleted_document(self, db_session: Session) -> None:
        """★ 文档软删除后立即从候选集排除（03 §9.7）。"""
        from app.models import DocumentVersion
        from app.utils.time import utc_now_iso

        semester = _make_semester(db_session, C.DEFAULT_USER_ID, "学期")
        course = _make_course(db_session, C.DEFAULT_USER_ID, semester.id, "课程")
        document = Document(user_id=C.DEFAULT_USER_ID, course_id=course.id, title="资料")
        db_session.add(document)
        db_session.flush()
        version = DocumentVersion(
            user_id=C.DEFAULT_USER_ID,
            document_id=document.id,
            version_no=1,
            file_name="x.pdf",
            file_path="documents/aa/x.pdf",
            file_ext="pdf",
            file_size=10,
            sha256="e" * 64,
            status=C.DocumentStatus.READY.value,
            chunk_count=5,
        )
        db_session.add(version)
        db_session.flush()
        document.current_version_id = version.id
        db_session.flush()

        scope = knowledge_ports.Scope(user_id=C.DEFAULT_USER_ID)
        assert version.id in knowledge_ports.eligible_version_ids(db_session, scope)

        document.deleted_at = utc_now_iso()
        db_session.flush()
        assert version.id not in knowledge_ports.eligible_version_ids(db_session, scope)
