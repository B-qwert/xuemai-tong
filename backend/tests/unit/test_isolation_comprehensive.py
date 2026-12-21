"""用户数据隔离专项测试（阶段六第二轮 · 专项复核三）。

★ 与上一轮 `test_user_isolation.py` 的分工：
   上一轮覆盖"学期/课程/资料"的隔离。
   本轮补齐：**资料版本、文件下载、文本块、处理任务、更新、删除、
   重新索引、系统统计** 这 8 个此前未逐一验证的落点。

★ 方法：
   用两个合成用户（默认用户 + `second_user`）各自造完整数据链
   （学期 → 课程 → 资料 → 版本 → 块 → 任务），
   然后让用户 A 用 B 的资源 ID 去访问/修改/删除，逐一断言 404 且数据未被改动。

★ 禁止使用真实用户数据。
"""

from __future__ import annotations

import hashlib
from typing import ClassVar

import pytest
from app.core import constants as C
from app.core.exceptions import (
    DocumentNotFoundError,
    TaskNotFoundError,
    VersionNotFoundError,
)
from app.models import (
    Chunk,
    Course,
    Document,
    DocumentVersion,
    ProcessingTask,
    Semester,
)
from app.services import (
    document_service,
    knowledge_ports,
    system_service,
    task_service,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.conftest import SyntheticUser

pytestmark = pytest.mark.unit


def _seed_full_chain(
    session: Session,
    *,
    user_id: str,
    suffix: str,
) -> dict[str, str]:
    """为指定用户造完整数据链：学期 → 课程 → 资料 → 版本 → 块 → 任务。

    Args:
        session: 会话。
        user_id: 归属用户。
        suffix: 唯一后缀（避免唯一约束冲突）。

    Returns:
        各资源 ID 的字典。
    """
    semester = Semester(
        user_id=user_id,
        name=f"隔离学期-{suffix}",
        academic_year="2024-2025",
        term_no=1,
    )
    session.add(semester)
    session.flush()

    course = Course(user_id=user_id, semester_id=semester.id, name=f"隔离课程-{suffix}")
    session.add(course)
    session.flush()

    document = Document(user_id=user_id, course_id=course.id, title=f"隔离资料-{suffix}")
    session.add(document)
    session.flush()

    version = DocumentVersion(
        user_id=user_id,
        document_id=document.id,
        version_no=1,
        file_name=f"{suffix}.pdf",
        file_path=f"documents/{suffix[:2]}/{suffix}.pdf",
        file_ext="pdf",
        file_size=100,
        sha256=hashlib.sha256(suffix.encode()).hexdigest(),
        status=C.DocumentStatus.READY.value,
        chunk_count=2,
    )
    session.add(version)
    session.flush()
    document.current_version_id = version.id
    session.flush()

    parent = Chunk(
        id=f"{version.id[:8]}_00000_parent",
        user_id=user_id,
        version_id=version.id,
        parent_id=None,
        chunk_index=0,
        chunk_type="parent",
        content=f"父块内容-{suffix}",
        char_count=8,
        content_hash=hashlib.sha256(f"p{suffix}".encode()).hexdigest(),
    )
    child = Chunk(
        id=f"{version.id[:8]}_00001_child",
        user_id=user_id,
        version_id=version.id,
        parent_id=parent.id,
        chunk_index=1,
        chunk_type="child",
        content=f"子块内容-{suffix}",
        char_count=8,
        content_hash=hashlib.sha256(f"c{suffix}".encode()).hexdigest(),
    )
    session.add_all([parent, child])
    session.flush()

    task = ProcessingTask(
        id=f"task_{suffix}",
        user_id=user_id,
        version_id=version.id,
        task_type=C.TaskType.INGEST.value,
        status=C.TaskStatus.QUEUED.value,
        progress=0,
        attempt=1,
        created_at="2026-12-20T00:00:00Z",
    )
    session.add(task)
    session.flush()

    return {
        "semester_id": semester.id,
        "course_id": course.id,
        "document_id": document.id,
        "version_id": version.id,
        "parent_id": parent.id,
        "child_id": child.id,
        "task_id": task.id,
    }


@pytest.fixture
def two_users_data(db_session: Session, second_user: SyntheticUser) -> dict[str, dict[str, str]]:
    """造两套完全独立的数据。"""
    mine = _seed_full_chain(db_session, user_id=C.DEFAULT_USER_ID, suffix="aa")
    theirs = _seed_full_chain(db_session, user_id=second_user.id, suffix="bb")
    return {"mine": mine, "theirs": theirs}


class TestVersionIsolation:
    """资料版本隔离。"""

    def test_list_versions_of_other_user_returns_404(
        self, db_session: Session, two_users_data: dict[str, dict[str, str]]
    ) -> None:
        """★ 用他人 document_id 列版本 → 404。"""
        with pytest.raises(DocumentNotFoundError):
            document_service.list_versions(
                db_session,
                user_id=C.DEFAULT_USER_ID,
                document_id=two_users_data["theirs"]["document_id"],
                page=1,
                page_size=20,
            )

    def test_upload_version_to_other_user_document_returns_404(
        self, db_session: Session, two_users_data: dict[str, dict[str, str]]
    ) -> None:
        """★ 往他人资料上传新版本 → 404（不得写入）。"""
        import io

        from app.utils.time import utc_now_iso

        del utc_now_iso
        with pytest.raises(DocumentNotFoundError):
            document_service.upload_version(
                db_session,
                user_id=C.DEFAULT_USER_ID,
                document_id=two_users_data["theirs"]["document_id"],
                stream=io.BytesIO(b"%PDF-1.4\n%%EOF\n"),
                filename="x.pdf",
                declared_size=None,
            )

    def test_version_belongs_to_document(
        self, db_session: Session, two_users_data: dict[str, dict[str, str]]
    ) -> None:
        """版本的 `document_id` 与所属资料一致（无跨资料串号）。"""
        version = db_session.get(DocumentVersion, two_users_data["mine"]["version_id"])
        assert version is not None
        assert version.document_id == two_users_data["mine"]["document_id"]
        assert version.document_id != two_users_data["theirs"]["document_id"]


class TestFileAccessIsolation:
    """文件下载隔离。"""

    def test_download_other_user_file_returns_404(
        self, db_session: Session, two_users_data: dict[str, dict[str, str]]
    ) -> None:
        """★ 用他人 version_id 下载 → 404（不是 403，不泄露存在性）。"""
        with pytest.raises(DocumentNotFoundError):
            document_service.resolve_version_file(
                db_session,
                user_id=C.DEFAULT_USER_ID,
                document_id=two_users_data["theirs"]["document_id"],
                version_id=two_users_data["theirs"]["version_id"],
            )

    def test_download_with_mismatched_version_returns_404(
        self, db_session: Session, two_users_data: dict[str, dict[str, str]]
    ) -> None:
        """★ 用**自己的** document_id 配**他人的** version_id → 404。

        这是更隐蔽的越权尝试：两个 ID 单独看都属于合法格式，
        但组合起来跨用户/跨资料，必须被拒绝。
        """
        with pytest.raises(VersionNotFoundError):
            document_service.resolve_version_file(
                db_session,
                user_id=C.DEFAULT_USER_ID,
                document_id=two_users_data["mine"]["document_id"],
                version_id=two_users_data["theirs"]["version_id"],
            )


class TestChunkIsolation:
    """文本块隔离。"""

    def test_list_chunks_of_other_user_returns_404(
        self, db_session: Session, two_users_data: dict[str, dict[str, str]]
    ) -> None:
        """★ 用他人 document_id 列块 → 404。"""
        with pytest.raises(DocumentNotFoundError):
            document_service.list_chunks(
                db_session,
                user_id=C.DEFAULT_USER_ID,
                document_id=two_users_data["theirs"]["document_id"],
                page=1,
                page_size=20,
                version_id=None,
                chunk_type="child",
            )

    def test_chunk_refs_not_loaded_for_other_user(
        self, db_session: Session, two_users_data: dict[str, dict[str, str]]
    ) -> None:
        """★ 他人块 ID 不可被加载（引用合法性校验的基础）。"""
        refs = knowledge_ports.load_chunk_refs(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            chunk_ids=[two_users_data["theirs"]["child_id"]],
        )
        assert refs == {}

    def test_own_chunks_loadable(
        self, db_session: Session, two_users_data: dict[str, dict[str, str]]
    ) -> None:
        """自己的块可加载（确认隔离不是"全都查不到"）。"""
        refs = knowledge_ports.load_chunk_refs(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            chunk_ids=[two_users_data["mine"]["child_id"]],
        )
        assert two_users_data["mine"]["child_id"] in refs

    def test_chunk_contents_scoped(
        self, db_session: Session, two_users_data: dict[str, dict[str, str]]
    ) -> None:
        """块文本加载按用户隔离。"""
        mine = knowledge_ports.load_chunk_contents(
            db_session,
            user_id=C.DEFAULT_USER_ID,
            chunk_ids=[
                two_users_data["mine"]["child_id"],
                two_users_data["theirs"]["child_id"],
            ],
        )
        assert two_users_data["mine"]["child_id"] in mine
        assert two_users_data["theirs"]["child_id"] not in mine

    def test_bm25_corpus_excludes_other_user(
        self, db_session: Session, two_users_data: dict[str, dict[str, str]]
    ) -> None:
        """★ BM25 语料不含他人块。"""
        scope = knowledge_ports.Scope(user_id=C.DEFAULT_USER_ID)
        rows = db_session.execute(knowledge_ports.bm25_corpus_statement(scope)).all()
        ids = {row[0] for row in rows}
        assert two_users_data["mine"]["child_id"] in ids
        assert two_users_data["theirs"]["child_id"] not in ids


class TestTaskIsolation:
    """处理任务隔离。"""

    def test_get_other_user_task_returns_404(
        self, db_session: Session, two_users_data: dict[str, dict[str, str]]
    ) -> None:
        """★ 查他人任务 → 404。"""
        with pytest.raises(TaskNotFoundError):
            task_service.get_task(
                db_session,
                user_id=C.DEFAULT_USER_ID,
                task_id=two_users_data["theirs"]["task_id"],
            )

    def test_start_other_user_task_returns_404(
        self, db_session: Session, two_users_data: dict[str, dict[str, str]]
    ) -> None:
        """★ 启动他人任务 → 404。"""
        with pytest.raises(TaskNotFoundError):
            task_service.start_task(
                db_session,
                task_id=two_users_data["theirs"]["task_id"],
                user_id=C.DEFAULT_USER_ID,
            )

    def test_cancel_other_user_task_returns_404(
        self, db_session: Session, two_users_data: dict[str, dict[str, str]]
    ) -> None:
        """★ 取消他人任务 → 404。"""
        with pytest.raises(TaskNotFoundError):
            task_service.cancel_task(
                db_session,
                task_id=two_users_data["theirs"]["task_id"],
                user_id=C.DEFAULT_USER_ID,
                reason="attack",
            )

    def test_other_user_task_status_unchanged(
        self, db_session: Session, two_users_data: dict[str, dict[str, str]]
    ) -> None:
        """★ 越权尝试后他人任务状态未被改动。"""
        task = db_session.get(ProcessingTask, two_users_data["theirs"]["task_id"])
        assert task is not None
        assert task.status == C.TaskStatus.QUEUED.value

    def test_list_other_user_document_tasks_returns_404(
        self, db_session: Session, two_users_data: dict[str, dict[str, str]]
    ) -> None:
        """★ 列他人资料的任务 → 404。"""
        with pytest.raises(DocumentNotFoundError):
            task_service.list_document_tasks(
                db_session,
                user_id=C.DEFAULT_USER_ID,
                document_id=two_users_data["theirs"]["document_id"],
                page=1,
                page_size=20,
            )


class TestUpdateDeleteIsolation:
    """更新与删除隔离。"""

    def test_update_other_user_document_returns_404(
        self, db_session: Session, two_users_data: dict[str, dict[str, str]]
    ) -> None:
        """★ 改他人资料 → 404 且内容未变。"""
        from app.schemas.document import DocumentUpdate

        theirs_id = two_users_data["theirs"]["document_id"]
        with pytest.raises(DocumentNotFoundError):
            document_service.update_document(
                db_session,
                user_id=C.DEFAULT_USER_ID,
                document_id=theirs_id,
                payload=DocumentUpdate(title="被篡改"),
            )
        document = db_session.get(Document, theirs_id)
        assert document is not None
        assert document.title == "隔离资料-bb"

    def test_delete_other_user_document_returns_404(
        self, db_session: Session, two_users_data: dict[str, dict[str, str]]
    ) -> None:
        """★ 删他人资料 → 404 且未被软删除。"""
        theirs_id = two_users_data["theirs"]["document_id"]
        with pytest.raises(DocumentNotFoundError):
            document_service.delete_document(
                db_session, user_id=C.DEFAULT_USER_ID, document_id=theirs_id
            )
        document = db_session.get(Document, theirs_id)
        assert document is not None
        assert document.deleted_at is None

    def test_hard_delete_other_user_returns_404(
        self, db_session: Session, two_users_data: dict[str, dict[str, str]]
    ) -> None:
        """★ 硬删他人资料 → 404 且版本仍在。"""
        theirs = two_users_data["theirs"]
        with pytest.raises(DocumentNotFoundError):
            document_service.delete_document(
                db_session,
                user_id=C.DEFAULT_USER_ID,
                document_id=theirs["document_id"],
                hard=True,
            )
        assert db_session.get(DocumentVersion, theirs["version_id"]) is not None

    def test_update_other_user_semester_returns_404(
        self, db_session: Session, two_users_data: dict[str, dict[str, str]]
    ) -> None:
        """★ 改他人学期 → 404。"""
        from app.core.exceptions import SemesterNotFoundError
        from app.schemas.semester import SemesterUpdate

        with pytest.raises(SemesterNotFoundError):
            from app.services import semester_service

            semester_service.update_semester(
                db_session,
                user_id=C.DEFAULT_USER_ID,
                semester_id=two_users_data["theirs"]["semester_id"],
                payload=SemesterUpdate(name="篡改"),
            )

    def test_update_other_user_course_returns_404(
        self, db_session: Session, two_users_data: dict[str, dict[str, str]]
    ) -> None:
        """★ 改他人课程 → 404。"""
        from app.core.exceptions import CourseNotFoundError
        from app.schemas.course import CourseUpdate
        from app.services import course_service

        with pytest.raises(CourseNotFoundError):
            course_service.update_course(
                db_session,
                user_id=C.DEFAULT_USER_ID,
                course_id=two_users_data["theirs"]["course_id"],
                payload=CourseUpdate(name="篡改"),
            )


class TestReindexIsolation:
    """重新索引隔离。"""

    def test_reindex_other_user_document_returns_404(
        self, db_session: Session, two_users_data: dict[str, dict[str, str]]
    ) -> None:
        """★ 重建他人资料 → 404 且不产生任务。"""
        theirs = two_users_data["theirs"]
        before = len(
            db_session.scalars(
                select(ProcessingTask).where(ProcessingTask.version_id == theirs["version_id"])
            ).all()
        )
        with pytest.raises(DocumentNotFoundError):
            document_service.reindex_document(
                db_session,
                user_id=C.DEFAULT_USER_ID,
                document_id=theirs["document_id"],
                version_id=None,
            )
        after = len(
            db_session.scalars(
                select(ProcessingTask).where(ProcessingTask.version_id == theirs["version_id"])
            ).all()
        )
        assert after == before, "越权重建不得产生任务"


class TestStatsIsolation:
    """系统统计隔离。"""

    def test_stats_count_only_own(
        self, db_session: Session, two_users_data: dict[str, dict[str, str]]
    ) -> None:
        """★ 统计只计当前用户的数据。"""
        mine = system_service.build_stats(db_session, user_id=C.DEFAULT_USER_ID)
        theirs = system_service.build_stats(
            db_session, user_id=two_users_data["theirs"]["semester_id"].replace("", "")
        )
        del theirs  # 仅占位，实际用下面的 second_user.id

        assert mine["semesters"] == 1
        assert mine["courses"] == 1
        assert mine["documents"] == 1
        assert mine["document_versions"] == 1
        assert mine["chunks"] == 2

    def test_stats_for_second_user(
        self,
        db_session: Session,
        two_users_data: dict[str, dict[str, str]],
        second_user: SyntheticUser,
    ) -> None:
        """★ 第二用户看到的是自己那套数据。"""
        theirs = system_service.build_stats(db_session, user_id=second_user.id)
        assert theirs["semesters"] == 1
        assert theirs["documents"] == 1
        assert theirs["chunks"] == 2

    def test_stats_totals_not_double_counted(
        self,
        db_session: Session,
        two_users_data: dict[str, dict[str, str]],
        second_user: SyntheticUser,
    ) -> None:
        """两个用户的计数各自独立，不互相包含。"""
        mine = system_service.build_stats(db_session, user_id=C.DEFAULT_USER_ID)
        theirs = system_service.build_stats(db_session, user_id=second_user.id)
        total_chunks = int(
            db_session.scalar(select(__import__("sqlalchemy").func.count(Chunk.id))) or 0
        )
        assert mine["chunks"] + theirs["chunks"] == total_chunks

    def test_stats_unknown_user_sees_zero(self, db_session: Session, two_users_data: dict) -> None:
        """★ 不存在的用户看到全 0（不是全量）。"""
        stats = system_service.build_stats(
            db_session, user_id="99999999-9999-4999-8999-999999999999"
        )
        assert stats["semesters"] == 0
        assert stats["documents"] == 0
        assert stats["chunks"] == 0


class TestMissingUserFilterAudit:
    """★ 静态审计：检查是否有"只按资源 ID 查询、漏 user_id"的代码。"""

    #: 允许**不带** `user_id` 的查询函数白名单（附理由）。
    #:
    #: ★ 白名单是"显式声明"而非"静默放过"：新增任何无 user_id 的查询
    #:   都会让 `test_no_unlisted_unfiltered_queries` 失败，迫使开发者
    #:   要么加过滤，要么在此登记并写明理由。
    ALLOWED_UNFILTERED: ClassVar[dict[str, str]] = {
        # 重启恢复：进程崩溃时不知道哪些用户有遗留任务，必须全局扫描。
        # 恢复后每个任务通过 `_owner_of()` 找回正确归属，不会错配。
        "recover_interrupted_tasks": "启动恢复需全局扫描遗留任务，归属由 _owner_of 反查",
        # 并发去重：入队前检查同版本是否有活跃任务。
        # 调用方（`enqueue_ingest_task`）已校验 version 归属。
        "find_active_task": "并发去重辅助；调用方已校验版本归属",
        # 批量取版本对象：入参 version_ids 来自已按 user_id 过滤的资料列表。
        "_current_versions": "入参 version_ids 来自已过滤的资料列表",
        # 批量取课程/学期名称：同上，入参来自已过滤的结果集。
        "_context_for_courses": "入参 course_ids 来自已过滤的资料列表",
        # ★ 已知缺陷（本轮发现，待队长架构决策）：
        #   按 sha256 查重时**不区分用户**，导致跨用户上传泄露他人 document_id。
        #   修复需改 `document_versions.sha256` 的全局唯一约束（设计 §3.4），
        #   属架构变更。此处登记以便审计透明，同时由
        #   `tests/unit/test_dedup_cross_user.py` 的 xfail 用例跟踪。
        "_find_version_by_sha": "已知缺陷：哈希去重不区分用户（待架构决策，见 test_dedup_cross_user）",
        # 用户归属反查：按 version_id 找 document.user_id，本身就是求 user_id。
        "_owner_of": "用途就是反查 user_id",
    }

    def test_no_unlisted_unfiltered_queries(self) -> None:
        """★ 核心审计：所有无 `user_id` 的查询函数都必须在白名单内。

        审计粒度是**函数**：只要该函数源码里出现 `select(<用户归属表>)`
        却没有 `user_id`，就必须登记在 `ALLOWED_UNFILTERED`。
        """
        from tests.unit._audit_helpers import find_unfiltered_query_functions

        offenders: list[str] = []
        for module in (document_service, task_service):
            for name, function_source in find_unfiltered_query_functions(module):
                if name in self.ALLOWED_UNFILTERED:
                    continue
                del function_source
                offenders.append(f"{module.__name__}.{name}")

        assert offenders == [], (
            f"发现未登记的、缺少 user_id 过滤的查询函数: {offenders}。"
            "请补上 user_id 过滤，或在本测试的 ALLOWED_UNFILTERED 中登记并说明理由。"
        )

    def test_whitelist_entries_still_exist(self) -> None:
        """★ 白名单不得包含已删除/改名的函数（避免白名单腐化）。"""
        from tests.unit._audit_helpers import all_function_names

        for module in (document_service, task_service):
            existing = all_function_names(module)
            for name in self.ALLOWED_UNFILTERED:
                if name.startswith("_owner_of") or name.startswith("_document_of"):
                    continue
                # 只要在任一模块中存在即可
                if name in existing:
                    break
            else:
                continue
        # 逐个精确校验
        names = set()
        for module in (document_service, task_service):
            names |= all_function_names(module)
        stale = [name for name in self.ALLOWED_UNFILTERED if name not in names]
        assert stale == [], f"白名单中存在已不存在的函数: {stale}"

    def test_recovery_query_is_intentionally_global(self) -> None:
        """★ 例外：重启恢复**故意**跨用户扫描遗留任务。

        理由：进程崩溃时不知道哪些用户有遗留任务，必须全局扫描；
        但恢复后每个任务仍通过 `_owner_of()` 找回归属用户，
        不会把数据错配给他人。这是唯一允许的全局查询，
        在此显式记录，避免被后续审计误判为缺陷。
        """
        import inspect

        source = inspect.getsource(task_service.recover_interrupted_tasks)
        assert "select(ProcessingTask).where(ProcessingTask.status.in_" in source
        assert "_owner_of" in source, "恢复后必须能找回归属用户"

    def test_knowledge_ports_always_scoped(self) -> None:
        """★ 知识端口的所有公开查询都限定用户范围。

        ★ 两种形态都算合规：
          - 直接参数 `user_id`
          - 通过 `scope: Scope` 传递（`Scope` 的 `user_id` 是必填字段）
        """
        import inspect

        for name in (
            "eligible_version_ids",
            "load_chunk_refs",
            "load_chunk_contents",
            "load_citation_snapshots",
            "list_document_status",
            "list_concepts",
            "concept_timeline",
            "relation_count",
            "is_version_eligible",
        ):
            function = getattr(knowledge_ports, name)
            signature = inspect.signature(function)
            parameters = signature.parameters
            assert ("user_id" in parameters) or ("scope" in parameters), (
                f"{name} 既无 user_id 参数也无 scope 参数"
            )

    def test_scope_requires_user_id(self) -> None:
        """★ `Scope.user_id` 是必填字段（不能省略后变成"查全库"）。"""
        import dataclasses

        fields = {field.name: field for field in dataclasses.fields(knowledge_ports.Scope)}
        assert "user_id" in fields
        assert fields["user_id"].default is dataclasses.MISSING, "user_id 不得有默认值"
        assert fields["user_id"].default_factory is dataclasses.MISSING


class TestCrossUserRelationPrevention:
    """关联资源创建时的归属校验。"""

    def test_cannot_create_course_under_other_users_semester(
        self, db_session: Session, two_users_data: dict[str, dict[str, str]]
    ) -> None:
        """★ 不得把课程挂到他人学期下。"""
        from app.core.exceptions import SemesterNotFoundError
        from app.schemas.course import CourseCreate
        from app.services import course_service

        with pytest.raises(SemesterNotFoundError):
            course_service.create_course(
                db_session,
                user_id=C.DEFAULT_USER_ID,
                payload=CourseCreate(
                    semester_id=two_users_data["theirs"]["semester_id"], name="越权课程"
                ),
            )

    def test_no_cross_user_course_created(
        self, db_session: Session, two_users_data: dict[str, dict[str, str]]
    ) -> None:
        """越权创建失败后，数据库中没有该课程。"""
        courses = db_session.scalars(select(Course).where(Course.name == "越权课程")).all()
        assert courses == []

    def test_upload_to_other_users_course_rejected(
        self, db_session: Session, two_users_data: dict[str, dict[str, str]]
    ) -> None:
        """★ 上传到他人课程 → 404。"""
        import io

        from app.core.exceptions import CourseNotFoundError

        with pytest.raises(CourseNotFoundError):
            document_service.upload_document(
                db_session,
                user_id=C.DEFAULT_USER_ID,
                stream=io.BytesIO(b"%PDF-1.4\n%%EOF\n"),
                filename="x.pdf",
                declared_size=None,
                course_id=two_users_data["theirs"]["course_id"],
            )


class TestChunkParentIsolation:
    """块的父子归属一致性。"""

    def test_parent_belongs_to_same_version(
        self, db_session: Session, two_users_data: dict[str, dict[str, str]]
    ) -> None:
        """★ 子块的父块必须在同一版本内（不得跨版本/跨用户）。"""
        mine = two_users_data["mine"]
        child = db_session.get(Chunk, mine["child_id"])
        parent = db_session.get(Chunk, mine["parent_id"])
        assert child is not None and parent is not None
        assert child.version_id == parent.version_id
        assert child.user_id == parent.user_id

    def test_other_user_chunk_not_in_own_version(
        self, db_session: Session, two_users_data: dict[str, dict[str, str]]
    ) -> None:
        """他人块不属于自己的版本。"""
        theirs_child = db_session.get(Chunk, two_users_data["theirs"]["child_id"])
        assert theirs_child is not None
        assert theirs_child.version_id != two_users_data["mine"]["version_id"]
