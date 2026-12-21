"""哈希去重的跨用户泄露测试（阶段六第二轮 · 专项复核三发现的缺陷）。

★ 缺陷描述：
   `_find_version_by_sha()` **不区分用户**（设计上 `sha256` 全局唯一），
   上传命中重复时直接返回已有文档的 `id` / `title` / `course_id`。

   后果：用户 B 上传一个与用户 A 内容相同的文件，会拿到 **A 的 document_id**，
   并且响应里带着 A 的资料标题。这既是跨用户信息泄露，
   也让 B 无法真正入库自己那份资料（B 的课程下不会出现该文档）。

★ 本文件先**记录现状**（红），修复后转为**守护**（绿）。
"""

from __future__ import annotations

import hashlib
import io

import pytest
from app.core import constants as C
from app.models import Course, Document, DocumentVersion, Semester
from app.services import document_service
from sqlalchemy.orm import Session

from tests.conftest import SyntheticUser

pytestmark = pytest.mark.unit

PDF = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"


def _course_for(session: Session, *, user_id: str, suffix: str) -> Course:
    """为指定用户建学期 + 课程。"""
    semester = Semester(
        user_id=user_id,
        name=f"哈希学期-{suffix}",
        academic_year="2024-2025",
        term_no=1,
    )
    session.add(semester)
    session.flush()
    course = Course(user_id=user_id, semester_id=semester.id, name=f"哈希课程-{suffix}")
    session.add(course)
    session.flush()
    return course


def _upload(session: Session, *, user_id: str, course_id: str, filename: str):
    """执行一次上传。"""
    return document_service.upload_document(
        session,
        user_id=user_id,
        stream=io.BytesIO(PDF),
        filename=filename,
        declared_size=None,
        course_id=course_id,
    )


class TestSameUserDedup:
    """同一用户重复上传（正常场景，必须保持可用）。"""

    def test_same_user_duplicate_returns_existing(self, db_session: Session) -> None:
        """★ 同一用户二次上传同内容 → `duplicate=True`，返回自己已有的文档。"""
        course = _course_for(db_session, user_id=C.DEFAULT_USER_ID, suffix="s1")
        first = _upload(
            db_session, user_id=C.DEFAULT_USER_ID, course_id=course.id, filename="a.pdf"
        )
        assert first.duplicate is False
        first_id = first.response.document.id

        second = _upload(
            db_session, user_id=C.DEFAULT_USER_ID, course_id=course.id, filename="b.pdf"
        )
        assert second.duplicate is True
        assert second.response.document.id == first_id
        assert second.response.task is None

    def test_same_user_different_course_still_dedup(self, db_session: Session) -> None:
        """同一用户跨课程重复上传 → 仍判重（哈希全局唯一的设计意图）。"""
        course1 = _course_for(db_session, user_id=C.DEFAULT_USER_ID, suffix="s2")
        course2 = _course_for(db_session, user_id=C.DEFAULT_USER_ID, suffix="s3")
        first = _upload(
            db_session, user_id=C.DEFAULT_USER_ID, course_id=course1.id, filename="a.pdf"
        )
        second = _upload(
            db_session, user_id=C.DEFAULT_USER_ID, course_id=course2.id, filename="a.pdf"
        )
        assert second.duplicate is True
        assert second.response.document.id == first.response.document.id


class TestCrossUserDedup:
    """★ 跨用户重复上传（第三轮已修复，现为正常回归测试）。

    ★ 修复内容（队长批准的"方案 A"）：
      - `document_versions` 增加 `user_id` 列；
      - 唯一约束从全局 `UNIQUE(sha256)` 改为用户范围 `UNIQUE(user_id, sha256)`；
      - 去重查询显式限定当前用户；
      - 复合外键 `(user_id, document_id) → documents(user_id, id)` 保证归属一致。

    ★ 原缺陷：用户 B 上传与 A 同内容的文件时，会把 A 的 `document_id`、
      标题、`course_id` 返回给 B，且 B 的资料根本无法入库。
    """

    def test_cross_user_upload_does_not_leak_other_document(
        self, db_session: Session, second_user: SyntheticUser
    ) -> None:
        """★ 关键：B 上传与 A 同内容的文件，**不得**返回 A 的文档。

        修复后行为：B 得到**自己的**新文档（`duplicate=False`），
        A 的文档不受影响。
        """
        course_a = _course_for(db_session, user_id=C.DEFAULT_USER_ID, suffix="x1")
        course_b = _course_for(db_session, user_id=second_user.id, suffix="x2")

        a_result = _upload(
            db_session, user_id=C.DEFAULT_USER_ID, course_id=course_a.id, filename="a.pdf"
        )
        assert a_result.duplicate is False
        a_document_id = a_result.response.document.id

        b_result = _upload(
            db_session, user_id=second_user.id, course_id=course_b.id, filename="b.pdf"
        )

        # ★ 核心断言：不得把 A 的文档返回给 B
        assert b_result.response.document.id != a_document_id, "跨用户上传泄露了他人 document_id"
        assert b_result.duplicate is False, "跨用户不应判定为重复"
        assert b_result.response.document.title == "b", "标题不应来自他人资料"

    def test_cross_user_upload_creates_own_document(
        self, db_session: Session, second_user: SyntheticUser
    ) -> None:
        """★ B 的资料必须真正落在 B 的课程下。"""
        course_a = _course_for(db_session, user_id=C.DEFAULT_USER_ID, suffix="y1")
        course_b = _course_for(db_session, user_id=second_user.id, suffix="y2")

        _upload(db_session, user_id=C.DEFAULT_USER_ID, course_id=course_a.id, filename="a.pdf")
        b_result = _upload(
            db_session, user_id=second_user.id, course_id=course_b.id, filename="b.pdf"
        )

        document = db_session.get(Document, b_result.response.document.id)
        assert document is not None
        assert document.user_id == second_user.id
        assert document.course_id == course_b.id

    def test_cross_user_upload_has_task(
        self, db_session: Session, second_user: SyntheticUser
    ) -> None:
        """★ B 的新文档应产生入库任务（不是 `task=null` 的重复响应）。"""
        course_a = _course_for(db_session, user_id=C.DEFAULT_USER_ID, suffix="z1")
        course_b = _course_for(db_session, user_id=second_user.id, suffix="z2")

        _upload(db_session, user_id=C.DEFAULT_USER_ID, course_id=course_a.id, filename="a.pdf")
        b_result = _upload(
            db_session, user_id=second_user.id, course_id=course_b.id, filename="b.pdf"
        )
        assert b_result.response.task is not None

    def test_a_document_unchanged_after_b_upload(
        self, db_session: Session, second_user: SyntheticUser
    ) -> None:
        """★ A 的资料不因 B 上传而被改动。"""
        course_a = _course_for(db_session, user_id=C.DEFAULT_USER_ID, suffix="w1")
        course_b = _course_for(db_session, user_id=second_user.id, suffix="w2")

        a_result = _upload(
            db_session, user_id=C.DEFAULT_USER_ID, course_id=course_a.id, filename="a.pdf"
        )
        a_id = a_result.response.document.id
        a_version_count = a_result.response.document.version_count

        _upload(db_session, user_id=second_user.id, course_id=course_b.id, filename="b.pdf")

        document = db_session.get(Document, a_id)
        assert document is not None
        assert document.version_count == a_version_count
        assert document.course_id == course_a.id

    def test_two_versions_with_same_sha_exist(
        self, db_session: Session, second_user: SyntheticUser
    ) -> None:
        """★ 修复后同一哈希会有两条版本记录（分属不同用户）。

        ★ 设计层面的张力（需队长确认）：
          设计文档给 `document_versions.sha256` 配了**全局唯一**约束。
          若严格保留该约束，跨用户上传相同内容在数据库层就无法插入两条版本。
          本测试记录当前实现的实际状态，供队长决策。
        """
        from sqlalchemy import func, select

        course_a = _course_for(db_session, user_id=C.DEFAULT_USER_ID, suffix="v1")
        course_b = _course_for(db_session, user_id=second_user.id, suffix="v2")

        _upload(db_session, user_id=C.DEFAULT_USER_ID, course_id=course_a.id, filename="a.pdf")
        _upload(db_session, user_id=second_user.id, course_id=course_b.id, filename="b.pdf")

        sha = hashlib.sha256(PDF).hexdigest()
        count = db_session.scalar(
            select(func.count(DocumentVersion.id)).where(DocumentVersion.sha256 == sha)
        )
        assert count == 2, "若此处为 1，说明跨用户上传被哈希唯一约束拒绝或静默复用了他人的版本"


class TestDedupScopeDecision:
    """去重作用域的决策记录。"""

    def test_dedup_is_scoped_to_user(self, db_session: Session, second_user: SyntheticUser) -> None:
        """★ 去重作用域应为**用户内**，而不是全局。"""
        course_a = _course_for(db_session, user_id=C.DEFAULT_USER_ID, suffix="d1")
        course_b = _course_for(db_session, user_id=second_user.id, suffix="d2")

        a1 = _upload(
            db_session, user_id=C.DEFAULT_USER_ID, course_id=course_a.id, filename="a1.pdf"
        )
        a2 = _upload(
            db_session, user_id=C.DEFAULT_USER_ID, course_id=course_a.id, filename="a2.pdf"
        )
        b1 = _upload(db_session, user_id=second_user.id, course_id=course_b.id, filename="b1.pdf")

        assert a1.duplicate is False
        assert a2.duplicate is True, "同一用户应判重"
        assert b1.duplicate is False, "跨用户不应判重"
        assert a2.response.document.id == a1.response.document.id
        assert b1.response.document.id != a1.response.document.id

    def test_version_upload_cross_user_not_blocked(
        self, db_session: Session, second_user: SyntheticUser
    ) -> None:
        """★ 给已有资料上传新版本时，也不得因他人有同哈希而误判重复。"""
        from app.core.exceptions import DuplicateFileError

        course_a = _course_for(db_session, user_id=C.DEFAULT_USER_ID, suffix="n1")
        course_b = _course_for(db_session, user_id=second_user.id, suffix="n2")

        _upload(db_session, user_id=C.DEFAULT_USER_ID, course_id=course_a.id, filename="a.pdf")
        b_doc = _upload(db_session, user_id=second_user.id, course_id=course_b.id, filename="b.pdf")
        b_document_id = b_doc.response.document.id

        # B 给自己的文档上传与 A 相同内容的"新版本" → 应判为自己内部的重复
        with pytest.raises(DuplicateFileError):
            document_service.upload_version(
                db_session,
                user_id=second_user.id,
                document_id=b_document_id,
                stream=io.BytesIO(PDF),
                filename="b2.pdf",
                declared_size=None,
            )
