"""知识端口（RAG / 智能体预留接口）测试。

覆盖（任务要求第 14 项）：
- INV-3：只有 ready 版本参与检索（三层防御第 1 层）
- 删除后立即排除
- 用户范围过滤（学期/课程/文档类型）
- 引用快照在原文删除后仍可展示
- `semantic_support` 恒为 `not_checked`（不得虚报语义核验）
- 概念/关系表为空时如实返回空（不得返回阶段五合成图谱）
- 版本关系（不足两版返回 None）
"""

from __future__ import annotations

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
from app.services import knowledge_ports
from app.utils.time import utc_now_iso
from sqlalchemy.orm import Session

pytestmark = pytest.mark.unit


def _seed(session: Session, *, suffix: str = "1", status: str = "ready") -> dict[str, str]:
    """构造一套学期/课程/文档/版本/块数据。"""
    semester = Semester(
        user_id=C.DEFAULT_USER_ID,
        name=f"学期-{suffix}",
        academic_year="2024-2025",
        term_no=1,
        start_date="2024-09-02",
    )
    session.add(semester)
    session.flush()

    course = Course(user_id=C.DEFAULT_USER_ID, semester_id=semester.id, name=f"课程-{suffix}")
    session.add(course)
    session.flush()

    document = Document(
        user_id=C.DEFAULT_USER_ID,
        course_id=course.id,
        title=f"文档-{suffix}",
        doc_type="slide",
    )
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
        chunk_count=2,
        page_count=10,
    )
    session.add(version)
    session.flush()
    document.current_version_id = version.id
    session.flush()

    parent = Chunk(
        id=f"{version.id[:8]}_00000_parent",
        user_id=C.DEFAULT_USER_ID,
        version_id=version.id,
        parent_id=None,
        chunk_index=0,
        chunk_type="parent",
        content="父块：梯度下降与学习率。",
        char_count=14,
        content_hash="1" * 64,
        page_start=3,
        page_end=3,
    )
    child = Chunk(
        id=f"{version.id[:8]}_00001_child",
        user_id=C.DEFAULT_USER_ID,
        version_id=version.id,
        parent_id=parent.id,
        chunk_index=1,
        chunk_type="child",
        content="子块：学习率过大导致震荡，过小收敛慢。",
        char_count=20,
        content_hash="2" * 64,
        page_start=3,
        page_end=3,
        para_start=7,
        section_path="第5章 优化算法",
    )
    session.add_all([parent, child])
    session.flush()

    return {
        "semester_id": semester.id,
        "course_id": course.id,
        "document_id": document.id,
        "version_id": version.id,
        "parent_id": parent.id,
        "child_id": child.id,
    }


class TestEligibleVersions:
    """INV-3：可检索版本集合。"""

    def test_ready_version_is_eligible(self, db_session: Session) -> None:
        """ready 且 chunk_count > 0 → 可检索。"""
        ids = _seed(db_session)
        scope = knowledge_ports.Scope(user_id=C.DEFAULT_USER_ID)
        assert ids["version_id"] in knowledge_ports.eligible_version_ids(db_session, scope)

    @pytest.mark.parametrize("status", ["pending", "parsing", "chunking", "embedding", "failed"])
    def test_non_ready_version_excluded(self, db_session: Session, status: str) -> None:
        """★ 非 ready 状态全部排除。"""
        ids = _seed(db_session, status=status)
        scope = knowledge_ports.Scope(user_id=C.DEFAULT_USER_ID)
        assert ids["version_id"] not in knowledge_ports.eligible_version_ids(db_session, scope)

    def test_zero_chunk_version_excluded(self, db_session: Session) -> None:
        """`chunk_count = 0` 的 ready 版本也排除（必须有块）。"""
        ids = _seed(db_session)
        version = db_session.get(DocumentVersion, ids["version_id"])
        version.chunk_count = 0
        db_session.flush()

        scope = knowledge_ports.Scope(user_id=C.DEFAULT_USER_ID)
        assert ids["version_id"] not in knowledge_ports.eligible_version_ids(db_session, scope)

    def test_non_current_version_excluded(self, db_session: Session) -> None:
        """★ 只有 `current_version_id` 指向的版本可检索（避免多版本重复召回）。"""
        ids = _seed(db_session)
        document = db_session.get(Document, ids["document_id"])

        newer = DocumentVersion(
            user_id=C.DEFAULT_USER_ID,
            document_id=document.id,
            version_no=2,
            file_name="y.pdf",
            file_path="documents/bb/y.pdf",
            file_ext="pdf",
            file_size=200,
            sha256="9" * 64,
            status=C.DocumentStatus.READY.value,
            chunk_count=2,
        )
        db_session.add(newer)
        db_session.flush()
        document.current_version_id = newer.id
        db_session.flush()

        scope = knowledge_ports.Scope(user_id=C.DEFAULT_USER_ID)
        eligible = knowledge_ports.eligible_version_ids(db_session, scope)
        assert newer.id in eligible
        assert ids["version_id"] not in eligible

    def test_deleted_document_excluded(self, db_session: Session) -> None:
        """★ 文档软删除后排除。"""
        ids = _seed(db_session)
        document = db_session.get(Document, ids["document_id"])
        document.deleted_at = utc_now_iso()
        db_session.flush()

        scope = knowledge_ports.Scope(user_id=C.DEFAULT_USER_ID)
        assert ids["version_id"] not in knowledge_ports.eligible_version_ids(db_session, scope)

    def test_is_version_eligible_helper(self, db_session: Session) -> None:
        """后置过滤辅助函数（第 3 层防御）。"""
        ids = _seed(db_session)
        assert knowledge_ports.is_version_eligible(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=ids["version_id"]
        )
        document = db_session.get(Document, ids["document_id"])
        document.deleted_at = utc_now_iso()
        db_session.flush()
        assert not knowledge_ports.is_version_eligible(
            db_session, user_id=C.DEFAULT_USER_ID, version_id=ids["version_id"]
        )


class TestScopeFilters:
    """范围过滤。"""

    def test_course_scope(self, db_session: Session) -> None:
        """按课程过滤。"""
        first = _seed(db_session, suffix="1")
        second = _seed(db_session, suffix="2")

        scope = knowledge_ports.Scope(user_id=C.DEFAULT_USER_ID, course_ids=[first["course_id"]])
        eligible = knowledge_ports.eligible_version_ids(db_session, scope)
        assert first["version_id"] in eligible
        assert second["version_id"] not in eligible

    def test_semester_scope(self, db_session: Session) -> None:
        """按学期过滤。"""
        first = _seed(db_session, suffix="3")
        second = _seed(db_session, suffix="4")

        scope = knowledge_ports.Scope(
            user_id=C.DEFAULT_USER_ID, semester_ids=[first["semester_id"]]
        )
        eligible = knowledge_ports.eligible_version_ids(db_session, scope)
        assert first["version_id"] in eligible
        assert second["version_id"] not in eligible

    def test_doc_type_scope(self, db_session: Session) -> None:
        """按文档类型过滤。"""
        ids = _seed(db_session, suffix="5")
        scope_match = knowledge_ports.Scope(user_id=C.DEFAULT_USER_ID, doc_types=["slide"])
        scope_miss = knowledge_ports.Scope(user_id=C.DEFAULT_USER_ID, doc_types=["paper"])
        assert ids["version_id"] in knowledge_ports.eligible_version_ids(db_session, scope_match)
        assert ids["version_id"] not in knowledge_ports.eligible_version_ids(db_session, scope_miss)

    def test_other_user_scope_returns_nothing(
        self, db_session: Session, second_user: object
    ) -> None:
        """★ 其他用户看不到本用户资料。"""
        _seed(db_session, suffix="6")
        scope = knowledge_ports.Scope(user_id=second_user.id)
        assert knowledge_ports.eligible_version_ids(db_session, scope) == []


class TestChunkRefs:
    """块引用加载。"""

    def test_loads_child_with_location(self, db_session: Session) -> None:
        """★ 块引用含完整来源定位。"""
        ids = _seed(db_session)
        refs = knowledge_ports.load_chunk_refs(
            db_session, user_id=C.DEFAULT_USER_ID, chunk_ids=[ids["child_id"]]
        )
        assert ids["child_id"] in refs
        ref = refs[ids["child_id"]]
        assert ref.page_start == 3
        assert ref.section_path == "第5章 优化算法"
        assert ref.document_title == "文档-1"
        assert ref.course_name == "课程-1"
        assert ref.semester_name == "学期-1"
        assert ref.parent_id == ids["parent_id"]
        assert ref.doc_type == "slide"

    def test_location_dict(self, db_session: Session) -> None:
        """`location()` 提供引用卡片所需字段。"""
        ids = _seed(db_session)
        ref = knowledge_ports.load_chunk_refs(
            db_session, user_id=C.DEFAULT_USER_ID, chunk_ids=[ids["child_id"]]
        )[ids["child_id"]]
        location = ref.location()
        assert location["page"] == 3
        assert location["document_title"] == "文档-1"

    def test_other_user_chunks_not_returned(self, db_session: Session, second_user: object) -> None:
        """★ 其他用户的块不可加载（引用合法性校验的基础）。"""
        ids = _seed(db_session)
        refs = knowledge_ports.load_chunk_refs(
            db_session,
            user_id=second_user.id,
            chunk_ids=[ids["child_id"]],
        )
        assert refs == {}

    def test_empty_input_returns_empty(self, db_session: Session) -> None:
        """空输入不报错。"""
        assert (
            knowledge_ports.load_chunk_refs(db_session, user_id=C.DEFAULT_USER_ID, chunk_ids=[])
            == {}
        )


class TestBm25Corpus:
    """BM25 语料查询。"""

    def test_corpus_includes_only_child_chunks(self, db_session: Session) -> None:
        """★ 父块不参与 BM25（03 §3.5）。"""
        ids = _seed(db_session)
        scope = knowledge_ports.Scope(user_id=C.DEFAULT_USER_ID)
        statement = knowledge_ports.bm25_corpus_statement(scope)
        rows = db_session.execute(statement).all()
        chunk_ids = {row[0] for row in rows}
        assert ids["child_id"] in chunk_ids
        assert ids["parent_id"] not in chunk_ids

    def test_corpus_excludes_non_ready(self, db_session: Session) -> None:
        """非 ready 版本的块不在语料中。"""
        _seed(db_session, suffix="7", status="embedding")
        scope = knowledge_ports.Scope(user_id=C.DEFAULT_USER_ID)
        rows = db_session.execute(knowledge_ports.bm25_corpus_statement(scope)).all()
        assert rows == []


class TestCitationSnapshots:
    """引用快照（03 §9.8）。"""

    def _make_citation(self, session: Session, ids: dict[str, str]) -> str:
        """构造一条引用。"""
        chat_session = ChatSession(user_id=C.DEFAULT_USER_ID, title="会话")
        session.add(chat_session)
        session.flush()
        message = ChatMessage(
            session_id=chat_session.id, role="assistant", content="答案 [1]", status="completed"
        )
        session.add(message)
        session.flush()
        citation = Citation(
            id="cit_01HQ0000000000000000001",
            user_id=C.DEFAULT_USER_ID,
            message_id=message.id,
            citation_index=1,
            chunk_id=ids["child_id"],
            version_id=ids["version_id"],
            document_id=ids["document_id"],
            semester_id=ids["semester_id"],
            course_id=ids["course_id"],
            document_title="文档-1",
            semester_name="学期-1",
            course_name="课程-1",
            page_no=3,
            section_path="第5章 优化算法",
            quote="学习率过大导致震荡",
            relevance="high",
        )
        session.add(citation)
        session.flush()
        return citation.id

    def test_snapshot_semantic_support_not_checked(self, db_session: Session) -> None:
        """★ `semantic_support` 恒为 `not_checked`（ID 合法 ≠ 语义受支持）。"""
        ids = _seed(db_session)
        citation_id = self._make_citation(db_session, ids)
        snapshots = knowledge_ports.load_citation_snapshots(
            db_session, user_id=C.DEFAULT_USER_ID, citation_ids=[citation_id]
        )
        assert snapshots[citation_id].semantic_support == "not_checked"

    def test_snapshot_survives_document_deletion(self, db_session: Session) -> None:
        """★ 文档删除后引用快照仍可展示，仅标记失效。"""
        ids = _seed(db_session)
        citation_id = self._make_citation(db_session, ids)

        document = db_session.get(Document, ids["document_id"])
        document.deleted_at = utc_now_iso()
        citation = db_session.get(Citation, citation_id)
        citation.is_valid = 0
        db_session.flush()

        snapshot = knowledge_ports.load_citation_snapshots(
            db_session, user_id=C.DEFAULT_USER_ID, citation_ids=[citation_id]
        )[citation_id]
        assert snapshot.is_valid is False
        assert snapshot.file_available is False
        # ★ 快照字段仍完整
        assert snapshot.document_title == "文档-1"
        assert snapshot.course_name == "课程-1"
        assert snapshot.quote == "学习率过大导致震荡"
        assert snapshot.page_no == 3

    def test_other_user_citation_not_returned(
        self, db_session: Session, second_user: object
    ) -> None:
        """跨用户引用不可读取。"""
        ids = _seed(db_session)
        citation_id = self._make_citation(db_session, ids)
        snapshots = knowledge_ports.load_citation_snapshots(
            db_session,
            user_id=second_user.id,
            citation_ids=[citation_id],
        )
        assert snapshots == {}


class TestDocumentStatus:
    """资料状态快照。"""

    def test_searchable_flag_true_for_ready(self, db_session: Session) -> None:
        """ready + 有块 + 未删除 → `searchable=True`。"""
        _seed(db_session)
        statuses = knowledge_ports.list_document_status(db_session, user_id=C.DEFAULT_USER_ID)
        assert len(statuses) == 1
        assert statuses[0].searchable is True

    def test_searchable_flag_false_when_deleted(self, db_session: Session) -> None:
        """★ 已删除 → `searchable=False`。"""
        ids = _seed(db_session)
        document = db_session.get(Document, ids["document_id"])
        document.deleted_at = utc_now_iso()
        db_session.flush()

        statuses = knowledge_ports.list_document_status(db_session, user_id=C.DEFAULT_USER_ID)
        assert statuses[0].deleted is True
        assert statuses[0].searchable is False

    def test_searchable_flag_false_when_not_ready(self, db_session: Session) -> None:
        """非 ready → `searchable=False`。"""
        _seed(db_session, suffix="8", status="embedding")
        statuses = knowledge_ports.list_document_status(db_session, user_id=C.DEFAULT_USER_ID)
        assert statuses[0].searchable is False


class TestVersionPair:
    """版本关系。"""

    def test_none_when_single_version(self, db_session: Session) -> None:
        """★ 不足两版 → None（对应契约 422 `SINGLE_VERSION`）。"""
        ids = _seed(db_session)
        assert (
            knowledge_ports.latest_version_pair(
                db_session, user_id=C.DEFAULT_USER_ID, document_id=ids["document_id"]
            )
            is None
        )

    def test_returns_latest_two(self, db_session: Session) -> None:
        """返回最新两版关系。"""
        ids = _seed(db_session)
        document = db_session.get(Document, ids["document_id"])
        newer = DocumentVersion(
            user_id=C.DEFAULT_USER_ID,
            document_id=document.id,
            version_no=2,
            file_name="y.pdf",
            file_path="documents/bb/y.pdf",
            file_ext="pdf",
            file_size=200,
            sha256="8" * 64,
            status=C.DocumentStatus.READY.value,
            chunk_count=1,
        )
        db_session.add(newer)
        db_session.flush()

        pair = knowledge_ports.latest_version_pair(
            db_session, user_id=C.DEFAULT_USER_ID, document_id=document.id
        )
        assert pair is not None
        assert pair.base_version_id == ids["version_id"]
        assert pair.target_version_id == newer.id
        assert pair.base_version_no == 1
        assert pair.target_version_no == 2


class TestGraphPorts:
    """知识图谱查询入口。"""

    def test_concepts_empty_when_not_extracted(self, db_session: Session) -> None:
        """★ 概念表为空时如实返回空列表（不得返回合成图谱）。"""
        assert knowledge_ports.list_concepts(db_session, user_id=C.DEFAULT_USER_ID) == []

    def test_timeline_empty_when_no_occurrence(self, db_session: Session) -> None:
        """无出现记录时时间线为空。"""
        assert (
            knowledge_ports.concept_timeline(
                db_session, user_id=C.DEFAULT_USER_ID, concept_id="cpt_none"
            )
            == []
        )

    def test_relation_count_zero(self, db_session: Session) -> None:
        """关系数为 0（未抽取）。"""
        assert knowledge_ports.relation_count(db_session, user_id=C.DEFAULT_USER_ID) == 0

    def test_relation_count_scoped_by_user(self, db_session: Session, second_user: object) -> None:
        """关系统计按用户过滤。"""
        assert knowledge_ports.relation_count(db_session, user_id=second_user.id) == 0
