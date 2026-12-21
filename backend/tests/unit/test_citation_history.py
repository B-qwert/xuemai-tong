"""引用历史保留与硬删除专项测试（第三轮 · 决策二）。

★ 核心原则（队长批准）：
  1. 引用是历史回答使用过的证据记录。
  2. 删除源资料**不应无条件删除**历史回答的全部引用。
  3. 硬删除后不能继续访问原始文件。
  4. 删除后不能继续检索相关文本块。
  5. 引用快照不得绕过用户隔离。
  6. 只保留必要历史信息，不额外保存完整原始文件。
  7. 不伪造来源仍然可用的状态。

★ 与设计文档的对应：
   - 03 §8.3 删除影响矩阵：文档（物理）→ citations **保留（快照）**
   - 03 §9.8 历史引用快照：禁止因文档删除而让历史引用变成空白或报错
   - 03 §9.9 索引重建：禁止删除 citations 记录

★ 本轮修复的实际缺陷：
   原 `delete_document(hard=True)` 执行
   `DELETE FROM citations WHERE document_id = ?`，与上述三条硬约束相反。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from app.core import constants as C
from app.models import (
    ChatMessage,
    ChatSession,
    Chunk,
    Citation,
    Course,
    Document,
    DocumentVersion,
    Semester,
)
from app.services import document_service
from sqlalchemy import func, select
from sqlalchemy.orm import Session

pytestmark = pytest.mark.unit

PDF = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"


@pytest.fixture(autouse=True)
def _isolated_storage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """隔离存储目录。"""
    from app.core.config import settings

    monkeypatch.setattr(settings, "DOCUMENT_STORAGE_DIR", tmp_path / "storage" / "documents")


def _seed_with_citation(
    session: Session,
    *,
    suffix: str = "1",
    user_id: str | None = None,
) -> dict[str, str]:
    """构造一条完整链路：学期→课程→资料→版本→块→会话→消息→引用。

    Args:
        session: 会话。
        suffix: 唯一后缀。
        user_id: 归属用户（默认取默认用户）。

    Returns:
        各资源 ID。
    """
    owner = user_id or C.DEFAULT_USER_ID
    semester = Semester(
        user_id=owner, name=f"引用学期-{suffix}", academic_year="2024-2025", term_no=1
    )
    session.add(semester)
    session.flush()

    course = Course(user_id=owner, semester_id=semester.id, name=f"引用课程-{suffix}")
    session.add(course)
    session.flush()

    document = Document(
        user_id=owner, course_id=course.id, title=f"引用资料-{suffix}", version_count=1
    )
    session.add(document)
    session.flush()

    version = DocumentVersion(
        user_id=owner,
        document_id=document.id,
        version_no=1,
        file_name=f"{suffix}.pdf",
        file_path=f"documents/{suffix[:2]}/{suffix}.pdf",
        file_ext="pdf",
        file_size=len(PDF),
        sha256=(suffix * 64)[:64],
        status=C.DocumentStatus.READY.value,
        chunk_count=1,
    )
    session.add(version)
    session.flush()
    document.current_version_id = version.id

    parent = Chunk(
        id=f"{version.id[:8]}_00000_parent",
        user_id=owner,
        version_id=version.id,
        parent_id=None,
        chunk_index=0,
        chunk_type="parent",
        content="父块内容",
        char_count=4,
        content_hash=(suffix * 64)[:64],
    )
    session.add(parent)
    session.flush()

    child = Chunk(
        id=f"{version.id[:8]}_00001_child",
        user_id=owner,
        version_id=version.id,
        parent_id=parent.id,
        chunk_index=1,
        chunk_type="child",
        content="引用原文片段",
        char_count=6,
        content_hash=(suffix.upper() * 64)[:64],
    )
    session.add(child)
    session.flush()

    chat_session = ChatSession(
        user_id=owner, title=f"会话-{suffix}", created_at="2026-01-01T00:00:00Z"
    )
    session.add(chat_session)
    session.flush()

    message = ChatMessage(
        session_id=chat_session.id,
        role="assistant",
        content="回答内容 [1]",
        status="completed",
        created_at="2026-01-01T00:00:00Z",
    )
    session.add(message)
    session.flush()

    citation = Citation(
        id=f"cit_{suffix}",
        user_id=owner,
        message_id=message.id,
        citation_index=1,
        chunk_id=child.id,
        version_id=version.id,
        document_id=document.id,
        semester_id=semester.id,
        course_id=course.id,
        document_title=document.title,
        semester_name=semester.name,
        course_name=course.name,
        version_no=1,
        source_available=1,
        page_no=3,
        section_path="第1章 > 1.1",
        quote="引用原文片段",
        relevance="high",
        is_valid=1,
    )
    session.add(citation)
    session.flush()

    return {
        "semester_id": semester.id,
        "course_id": course.id,
        "document_id": document.id,
        "version_id": version.id,
        "parent_id": parent.id,
        "child_id": child.id,
        "session_id": chat_session.id,
        "message_id": message.id,
        "citation_id": citation.id,
    }


class TestCitationSnapshotFields:
    """1. 快照字段完整性。"""

    def test_all_snapshot_fields_present(self, db_session: Session) -> None:
        """★ 设计 §9.8 要求的快照字段都存在。"""
        ids = _seed_with_citation(db_session)
        citation = db_session.get(Citation, ids["citation_id"])
        assert citation is not None

        assert citation.document_title == "引用资料-1"
        assert citation.semester_name == "引用学期-1"
        assert citation.course_name == "引用课程-1"
        assert citation.version_no == 1
        assert citation.page_no == 3
        assert citation.section_path == "第1章 > 1.1"
        assert citation.quote == "引用原文片段"

    def test_version_no_is_new_field(self, db_session: Session) -> None:
        """★ `version_no` 是第三轮新增的快照字段（原实现缺失）。"""
        columns = {column.name for column in Citation.__table__.columns}
        assert "version_no" in columns

    def test_source_available_is_new_field(self, db_session: Session) -> None:
        """★ `source_available` 是第三轮新增字段。"""
        columns = {column.name for column in Citation.__table__.columns}
        assert "source_available" in columns

    def test_source_available_defaults_true(self, db_session: Session) -> None:
        """新建引用时 `source_available` 默认为 1（当时来源可用）。"""
        ids = _seed_with_citation(db_session, suffix="2")
        citation = db_session.get(Citation, ids["citation_id"])
        assert citation is not None
        assert citation.source_available == 1


class TestHardDeleteKeepsCitation:
    """2. 硬删除保留引用快照（★ 本轮修复的核心缺陷）。"""

    def test_hard_delete_keeps_citation_row(self, db_session: Session) -> None:
        """★ 硬删除资料后，引用行**必须保留**（原实现会删除它）。"""
        ids = _seed_with_citation(db_session)
        document_service.delete_document(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            document_id=ids["document_id"],
            hard=True,
        )
        db_session.flush()

        citation = db_session.get(Citation, ids["citation_id"])
        assert citation is not None, "硬删除资料时引用被误删（违反 03 §8.3 / §9.8）"

    def test_hard_delete_keeps_snapshot_content(self, db_session: Session) -> None:
        """★ 快照内容在硬删除后仍可展示。"""
        ids = _seed_with_citation(db_session, suffix="3")
        document_service.delete_document(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            document_id=ids["document_id"],
            hard=True,
        )
        db_session.flush()

        citation = db_session.get(Citation, ids["citation_id"])
        assert citation is not None
        assert citation.document_title == "引用资料-3"
        assert citation.course_name == "引用课程-3"
        assert citation.quote == "引用原文片段"
        assert citation.page_no == 3

    def test_hard_delete_nulls_source_pointers(self, db_session: Session) -> None:
        """★ 来源指针被置 NULL（`ON DELETE SET NULL`），而非保留失效 ID。"""
        ids = _seed_with_citation(db_session, suffix="4")
        document_service.delete_document(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            document_id=ids["document_id"],
            hard=True,
        )
        db_session.flush()
        db_session.expire_all()

        citation = db_session.get(Citation, ids["citation_id"])
        assert citation is not None
        assert citation.document_id is None, "document_id 应被置 NULL"
        assert citation.version_id is None, "version_id 应被置 NULL"

    def test_hard_delete_marks_invalid(self, db_session: Session) -> None:
        """★ 引用被标记 `is_valid=0`（证据已失效）。"""
        ids = _seed_with_citation(db_session, suffix="5")
        document_service.delete_document(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            document_id=ids["document_id"],
            hard=True,
        )
        db_session.flush()
        db_session.expire_all()

        citation = db_session.get(Citation, ids["citation_id"])
        assert citation is not None
        assert citation.is_valid == 0

    def test_source_available_not_faked(self, db_session: Session) -> None:
        """★ 不伪造来源可用状态：`source_available` 保持引用创建时的值。"""
        ids = _seed_with_citation(db_session, suffix="6")
        document_service.delete_document(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            document_id=ids["document_id"],
            hard=True,
        )
        db_session.flush()
        db_session.expire_all()

        citation = db_session.get(Citation, ids["citation_id"])
        assert citation is not None
        # 创建时来源可用（1）；删除后不应被改写成 0（那是"当时不可用"）
        assert citation.source_available == 1
        # 而 is_valid=0 才是"现在失效"的正确表达
        assert citation.is_valid == 0


class TestHardDeleteRemovesSource:
    """3/4. 硬删除后来源不可访问、块不可检索。"""

    def test_chunks_deleted(self, db_session: Session) -> None:
        """★ 文本块被删除（不可检索）。"""
        ids = _seed_with_citation(db_session, suffix="7")
        document_service.delete_document(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            document_id=ids["document_id"],
            hard=True,
        )
        db_session.flush()

        remaining = db_session.scalar(
            select(func.count(Chunk.id)).where(Chunk.version_id == ids["version_id"])
        )
        assert remaining == 0

    def test_file_retained_online(self, db_session: Session, tmp_path: Path) -> None:
        """★ 硬删除后原始文件**保留**（在线路径不 unlink）。

        ★★ 总协调授权的安全策略调整（不是放宽断言）★★

          原预期："提交后删除原始文件"。
          新策略：阶段六优先保证原始文件安全，在线业务请求路径**禁止**执行
                  无法证明安全的物理 unlink。文件作为可识别孤儿保留，
                  由离线工具 `scripts/cleanup_orphans.py` 在服务停止后清理。

          断言因此改为：
            1. 数据库记录与引用快照处理正确（删除逻辑本身生效）；
            2. 原始文件保留（安全优先）；
            3. 文件被登记为待清理孤儿。
        """
        from app.core.config import settings
        from app.services.deferred_cleanup import run_pending_cleanup

        ids = _seed_with_citation(db_session, suffix="8")
        storage_root = Path(settings.DOCUMENT_STORAGE_DIR).resolve().parent
        # 手工创建文件（seed 只建记录，未真正落盘）
        version = db_session.get(DocumentVersion, ids["version_id"])
        assert version is not None
        stored = storage_root / version.file_path
        stored.parent.mkdir(parents=True, exist_ok=True)
        stored.write_bytes(PDF)
        assert stored.exists()

        document_service.delete_document(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            document_id=ids["document_id"],
            hard=True,
        )
        # ★ 阶段六：提交前文件保留（提交失败不丢文件）
        assert stored.exists(), "提交前不得删除原始文件"

        db_session.commit()
        report = run_pending_cleanup(db_session)

        # 1. 数据库记录已删除
        assert db_session.get(Document, ids["document_id"]) is None
        # 2. 原始文件保留
        assert stored.exists(), "在线路径不得 unlink 原始文件（总协调安全策略）"
        # 3. 已登记为待清理孤儿
        assert report.deleted == []
        recorded = report.retained + report.kept_referenced + report.kept_active_task
        assert recorded, f"保留文件必须被登记，实际 report={report}"

    def test_download_after_hard_delete_404(self, db_session: Session) -> None:
        """★ 硬删除后下载 → 404。"""
        from app.core.exceptions import DocumentNotFoundError

        ids = _seed_with_citation(db_session, suffix="9")
        document_service.delete_document(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            document_id=ids["document_id"],
            hard=True,
        )
        db_session.flush()

        with pytest.raises(DocumentNotFoundError):
            document_service.resolve_version_file(
                db_session,
                user_id=C.DEFAULT_USER_ID,
                document_id=ids["document_id"],
                version_id=ids["version_id"],
            )

    def test_citation_still_queryable_by_message(self, db_session: Session) -> None:
        """★ 引用仍可按消息查询（历史回答的 [n] 依据不丢）。"""
        ids = _seed_with_citation(db_session, suffix="10")
        document_service.delete_document(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            document_id=ids["document_id"],
            hard=True,
        )
        db_session.flush()

        citations = db_session.scalars(
            select(Citation).where(Citation.message_id == ids["message_id"])
        ).all()
        assert len(citations) == 1
        assert citations[0].citation_index == 1


class TestSoftDeleteKeepsEverything:
    """软删除：保留块与文件，只标记失效。"""

    def test_soft_delete_keeps_citation(self, db_session: Session) -> None:
        """软删除保留引用行。"""
        ids = _seed_with_citation(db_session, suffix="11")
        document_service.delete_document(
            db_session, user_id=C.DEFAULT_USER_ID, document_id=ids["document_id"]
        )
        db_session.flush()

        citation = db_session.get(Citation, ids["citation_id"])
        assert citation is not None
        assert citation.is_valid == 0
        # 软删除不置空指针（记录还在，只是不参与检索）
        assert citation.document_id == ids["document_id"]

    def test_soft_delete_keeps_chunks(self, db_session: Session) -> None:
        """软删除保留文本块（设计 §8.3：软删 → chunks 保留）。"""
        ids = _seed_with_citation(db_session, suffix="12")
        document_service.delete_document(
            db_session, user_id=C.DEFAULT_USER_ID, document_id=ids["document_id"]
        )
        db_session.flush()

        remaining = db_session.scalar(
            select(func.count(Chunk.id)).where(Chunk.version_id == ids["version_id"])
        )
        assert remaining == 2

    def test_soft_deleted_excluded_from_retrieval(self, db_session: Session) -> None:
        """★ 软删除后不参与检索（INV-3）。"""
        from app.services import knowledge_ports

        ids = _seed_with_citation(db_session, suffix="13")
        eligible_before = knowledge_ports.eligible_version_ids(
            db_session, knowledge_ports.Scope(user_id=C.DEFAULT_USER_ID)
        )
        assert ids["version_id"] in eligible_before

        document_service.delete_document(
            db_session, user_id=C.DEFAULT_USER_ID, document_id=ids["document_id"]
        )
        db_session.flush()

        eligible_after = knowledge_ports.eligible_version_ids(
            db_session, knowledge_ports.Scope(user_id=C.DEFAULT_USER_ID)
        )
        assert ids["version_id"] not in eligible_after


class TestCitationUserIsolation:
    """5. 引用快照不得绕过用户隔离。"""

    def test_citation_has_user_id(self) -> None:
        """`citations.user_id` 必填（隔离基础）。"""
        column = Citation.__table__.columns["user_id"]
        assert column.nullable is False

    def test_citations_scoped_by_user(self, db_session: Session, second_user) -> None:
        """★ 按用户查询引用不串号。"""
        mine = _seed_with_citation(db_session, suffix="14", user_id=C.DEFAULT_USER_ID)
        theirs = _seed_with_citation(db_session, suffix="15", user_id=second_user.id)

        my_citations = db_session.scalars(
            select(Citation).where(Citation.user_id == C.DEFAULT_USER_ID)
        ).all()
        assert {citation.id for citation in my_citations} == {mine["citation_id"]}

        their_citations = db_session.scalars(
            select(Citation).where(Citation.user_id == second_user.id)
        ).all()
        assert {citation.id for citation in their_citations} == {theirs["citation_id"]}

    def test_cross_user_hard_delete_does_not_affect_other(
        self, db_session: Session, second_user
    ) -> None:
        """★ 删除 A 的资料不影响 B 的引用。"""
        mine = _seed_with_citation(db_session, suffix="16", user_id=C.DEFAULT_USER_ID)
        theirs = _seed_with_citation(db_session, suffix="17", user_id=second_user.id)

        document_service.delete_document(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            document_id=mine["document_id"],
            hard=True,
        )
        db_session.flush()
        db_session.expire_all()

        their_citation = db_session.get(Citation, theirs["citation_id"])
        assert their_citation is not None
        assert their_citation.document_id == theirs["document_id"]
        assert their_citation.is_valid == 1


class TestSessionDeletion:
    """6. 删除问答会话时仍遵循数据保留策略。"""

    def test_deleting_message_cascades_citation(self, db_session: Session) -> None:
        """★ 删除回答消息 → 引用随之删除（CASCADE，用户主动放弃该段历史）。"""
        ids = _seed_with_citation(db_session, suffix="18")
        # ★ 用 SQL DELETE 而非 `session.delete()`：
        #   ORM 的 delete 会尝试把子表外键置 NULL（因为它不知道 CASCADE），
        #   而真实删除路径（以及数据库实际行为）是 `ON DELETE CASCADE`。
        db_session.execute(
            ChatMessage.__table__.delete().where(ChatMessage.id == ids["message_id"])
        )
        db_session.flush()

        assert db_session.get(Citation, ids["citation_id"]) is None

    def test_deleting_session_cascades_all(self, db_session: Session) -> None:
        """★ 删除会话 → 消息与引用一起删除。"""
        ids = _seed_with_citation(db_session, suffix="19")
        # ★ 同样用 SQL DELETE（理由见上一个测试）
        db_session.execute(
            ChatMessage.__table__.delete().where(ChatMessage.session_id == ids["session_id"])
        )
        db_session.execute(
            ChatSession.__table__.delete().where(ChatSession.id == ids["session_id"])
        )
        db_session.flush()

        assert db_session.get(ChatMessage, ids["message_id"]) is None
        assert db_session.get(Citation, ids["citation_id"]) is None

    def test_session_cascade_is_different_from_document_delete(self) -> None:
        """★ 记录两个场景的区别（`message_id` 为 CASCADE 是有意的）。"""
        message_fk = next(iter(Citation.__table__.columns["message_id"].foreign_keys))
        document_fk = next(iter(Citation.__table__.columns["document_id"].foreign_keys))

        assert message_fk.ondelete == "CASCADE", "删除消息应带走引用"
        assert document_fk.ondelete == "SET NULL", "删除资料应保留引用"


class TestSemanticSupportNotFaked:
    """7. 不将 `semantic_support=not_checked` 改成已完成事实核验。"""

    def test_not_checked_still_present_in_codebase(self) -> None:
        """★ `not_checked` 仍存在于代码中（未被改成 supported）。"""
        from pathlib import Path as PathType

        app_dir = PathType(__file__).resolve().parent.parent.parent / "app"
        found = False
        for path in app_dir.rglob("*.py"):
            source = path.read_text(encoding="utf-8", errors="replace")
            if "not_checked" in source:
                found = True
                break
        assert found, "`semantic_support=not_checked` 被移除或改写"

    def test_citation_has_no_verified_flag(self) -> None:
        """★ 引用表没有"已核验"字段（不伪造事实核验状态）。"""
        columns = {column.name for column in Citation.__table__.columns}
        assert "verified" not in columns
        assert "semantic_support" not in columns, "语义支持属于回答级状态，不应硬塞进 citations 表"


class TestCitationNotAffectedByChunkDeletion:
    """块删除后引用仍可展示（`chunk_id` SET NULL）。"""

    def test_chunk_id_set_null_after_chunk_delete(self, db_session: Session) -> None:
        """★ 删除块 → 引用保留，`chunk_id` 置 NULL。"""
        ids = _seed_with_citation(db_session, suffix="20")
        chunk = db_session.get(Chunk, ids["child_id"])
        assert chunk is not None
        db_session.delete(chunk)
        db_session.flush()
        db_session.expire_all()

        citation = db_session.get(Citation, ids["citation_id"])
        assert citation is not None
        assert citation.chunk_id is None
        assert citation.quote == "引用原文片段"


class TestCitationIntegrityAfterDelete:
    """删除后整体完整性。"""

    def test_no_orphan_citation_pointers(self, db_engine: object) -> None:
        """★ 硬删除后不存在"引用指向已不存在的资料"。"""
        from app.core.schema_check import check_integrity
        from sqlalchemy.orm import Session as RawSession

        session = RawSession(bind=db_engine)  # type: ignore[arg-type]
        try:
            ids = _seed_with_citation(session, suffix="21")
            session.commit()

            document_service.delete_document(
                session,
                user_id=C.DEFAULT_USER_ID,
                document_id=ids["document_id"],
                hard=True,
            )
            session.commit()
        finally:
            session.close()

        report = check_integrity(db_engine)  # type: ignore[arg-type]
        assert report.checked is True
        assert report.ok is True, f"存在孤立记录: {report.as_dict()}"

    def test_citation_count_preserved_across_hard_delete(self, db_engine: object) -> None:
        """★ 引用总数在硬删除前后不变（这是核心断言）。"""
        from sqlalchemy.orm import Session as RawSession

        session = RawSession(bind=db_engine)  # type: ignore[arg-type]
        try:
            ids = _seed_with_citation(session, suffix="22")
            session.commit()
            before = session.scalar(select(func.count(Citation.id)))

            document_service.delete_document(
                session,
                user_id=C.DEFAULT_USER_ID,
                document_id=ids["document_id"],
                hard=True,
            )
            session.commit()
            after = session.scalar(select(func.count(Citation.id)))
        finally:
            session.close()

        assert before == after == 1
