"""18 张表设计 vs 实现对照测试（阶段六第二轮 · 专项复核一）。

设计真相源：`docs/architecture/03-database-design.md` §3。
实现真相源：`app/models/`（ORM 元数据）与实际 SQLite 表结构。

★ 本文件的定位：
   不是"抄一遍模型再断言相等"（那毫无意义），而是**从设计文档解析出字段清单**，
   与 ORM / 实际库三方比对。这样设计文档改了而代码没跟，测试会失败。

★ 解析策略：
   设计文档中每张表有一个 Markdown 字段表。本文件只取该字段表的
   **第一个表格**（字段定义），跳过后续的"关系类型对照表""索引说明"等表格，
   避免把枚举值误当成字段名。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from app.core import constants as C
from app.models import EXPECTED_TABLES, USER_SCOPED_TABLES, Base
from sqlalchemy import inspect, text

pytestmark = pytest.mark.unit

DESIGN_DOC = (
    Path(__file__).resolve().parent.parent.parent.parent
    / "docs"
    / "architecture"
    / "03-database-design.md"
)

#: 设计文档中**没有** `user_id` 列的表（归属通过父表推导）
TABLES_WITHOUT_USER_ID = {
    "users",
    # ★ 第三轮：`document_versions` 已**新增** `user_id`（用户范围内哈希去重），
    #   从本集合移出。其 user_id 同时纳入 USER_SCOPED_TABLES 校验。
    "chat_messages",
    "agent_steps",
    "document_diffs",
    "system_settings",
}


def _design_fields(table: str) -> list[str]:
    """从设计文档解析某表的字段名列表。

    Args:
        table: 表名。

    Returns:
        字段名列表（按文档顺序）；未找到时返回空列表。

    ★ 只取该小节内**第一个**字段表：从含 `| 字段 |` 表头的那一行开始，
      到第一个空行为止。后续表格（关系类型对照、索引等）不参与解析。
    """
    content = DESIGN_DOC.read_text(encoding="utf-8")
    # 定位小节起点
    pattern = re.compile(rf"^### 3\.\d+ `{re.escape(table)}`", re.MULTILINE)
    start_match = pattern.search(content)
    if start_match is None:
        return []
    start = start_match.end()
    # 小节终点：下一个 "### " 标题
    next_match = re.compile(r"^### ", re.MULTILINE).search(content, start)
    end = next_match.start() if next_match else len(content)
    section = content[start:end]

    fields: list[str] = []
    in_table = False
    for line in section.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            if in_table and fields:
                # 字段表结束
                break
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if not cells:
            continue
        first = cells[0]
        if first == "字段":
            in_table = True
            continue
        if set(first) <= {"-", ":"} and first:
            continue
        name = first.strip("`")
        if re.fullmatch(r"[a-z_][a-z0-9_]*", name):
            fields.append(name)
        elif in_table and fields:
            break
    return fields


class TestDesignDocParseable:
    """设计文档可解析性（前置保障）。"""

    def test_all_eighteen_tables_documented(self) -> None:
        """★ 18 张表在设计文档中都有字段表。"""
        for table in sorted(EXPECTED_TABLES):
            assert _design_fields(table), f"设计文档中未解析到 {table} 的字段表"

    def test_parser_does_not_capture_enum_values(self) -> None:
        """★ 解析器不把枚举值当字段（`knowledge_relations` 是易错点）。"""
        fields = _design_fields("knowledge_relations")
        # 这 8 个是"关系类型对照表"的行首，不是字段
        for bogus in (
            "belongs_to_semester",
            "belongs_to_course",
            "appears_in",
            "prerequisite_of",
            "evolves_to",
            "part_of",
            "related_to",
            "applied_in",
        ):
            assert bogus not in fields, f"{bogus} 是枚举值，不应被当作字段"


class TestFieldParity:
    """字段级对照：设计 vs ORM。"""

    @pytest.mark.parametrize("table", sorted(EXPECTED_TABLES))
    def test_design_fields_match_orm(self, table: str) -> None:
        """★ 每张表的字段集合与设计文档一致（双向）。"""
        design = set(_design_fields(table))
        orm = {column.name for column in Base.metadata.tables[table].columns}

        missing = design - orm
        extra = orm - design
        assert not missing, f"{table} 缺少设计中的字段: {sorted(missing)}"
        assert not extra, f"{table} 存在设计外字段: {sorted(extra)}"

    @pytest.mark.parametrize("table", sorted(EXPECTED_TABLES))
    def test_design_fields_exist_in_actual_db(self, db_engine: object, table: str) -> None:
        """★ 设计字段在**实际 SQLite 表**中都存在（不只是 ORM 声明）。"""
        actual = {
            column["name"]
            for column in inspect(db_engine).get_columns(table)  # type: ignore[arg-type]
        }
        design = set(_design_fields(table))
        assert design <= actual, f"{table} 实际库缺少: {sorted(design - actual)}"

    def test_no_extra_columns_in_db(self, db_engine: object) -> None:
        """★ 实际库不得有 ORM 未声明的列（防手工 ALTER 造成的漂移）。"""
        for table in sorted(EXPECTED_TABLES):
            actual = {
                column["name"]
                for column in inspect(db_engine).get_columns(table)  # type: ignore[arg-type]
            }
            orm = {column.name for column in Base.metadata.tables[table].columns}
            assert actual == orm, f"{table} 实际列与 ORM 不一致: {sorted(actual ^ orm)}"


class TestPrimaryKeys:
    """主键。"""

    @pytest.mark.parametrize(
        ("table", "expected"),
        [
            ("users", ["id"]),
            ("semesters", ["id"]),
            ("courses", ["id"]),
            ("documents", ["id"]),
            ("document_versions", ["id"]),
            ("chunks", ["id"]),
            ("concepts", ["id"]),
            ("concept_aliases", ["id"]),
            ("knowledge_relations", ["id"]),
            ("concept_occurrences", ["id"]),
            ("chat_sessions", ["id"]),
            ("chat_messages", ["id"]),
            ("citations", ["id"]),
            ("agent_runs", ["id"]),
            ("agent_steps", ["id"]),
            ("processing_tasks", ["id"]),
            ("document_diffs", ["id"]),
            ("system_settings", ["key"]),
        ],
    )
    def test_primary_key(self, table: str, expected: list[str]) -> None:
        """★ 主键与设计一致（`system_settings` 用 `key`）。"""
        actual = [column.name for column in Base.metadata.tables[table].primary_key.columns]
        assert actual == expected

    def test_single_column_pk_everywhere(self) -> None:
        """所有表都是单列主键。"""
        for table in sorted(EXPECTED_TABLES):
            assert len(Base.metadata.tables[table].primary_key.columns) == 1


class TestForeignKeys:
    """外键。"""

    def test_chunks_version_fk_cascade(self) -> None:
        """`chunks.version_id` → `document_versions.id` ON DELETE CASCADE。"""
        column = Base.metadata.tables["chunks"].columns["version_id"]
        fk = next(iter(column.foreign_keys))
        assert fk.target_fullname == "document_versions.id"
        assert fk.ondelete == "CASCADE"

    def test_chunks_parent_self_reference(self) -> None:
        """`chunks.parent_id` 自引用。"""
        column = Base.metadata.tables["chunks"].columns["parent_id"]
        fk = next(iter(column.foreign_keys))
        assert fk.target_fullname == "chunks.id"

    def test_user_fk_restrict(self) -> None:
        """★ 业务表的 `user_id` 用 RESTRICT（禁止删用户带走数据）。

        ★ 第三轮说明：`document_versions.user_id` 同时参与**两个**外键——
          1. `user_id → users.id`（RESTRICT）
          2. 复合外键 `(user_id, document_id) → documents(user_id, id)`（CASCADE）

          因此不能断言"该列的所有外键都指向 users.id"，
          而应断言"**存在**一个指向 users.id 且为 RESTRICT 的外键"。
        """
        for table in sorted(USER_SCOPED_TABLES - {"users"}):
            column = Base.metadata.tables[table].columns.get("user_id")
            if column is None:  # pragma: no cover
                continue
            user_fks = [fk for fk in column.foreign_keys if fk.target_fullname == "users.id"]
            assert user_fks, f"{table}.user_id 缺少指向 users.id 的外键"
            for fk in user_fks:
                assert fk.ondelete in {"RESTRICT", "NO ACTION", None}, (
                    f"{table}.user_id → users.id 应为 RESTRICT，实际 {fk.ondelete}"
                )

    def test_current_version_circular_fk_resolved(self) -> None:
        """★ `documents.current_version_id` 与 `document_versions.document_id` 循环外键。

        必须用 `use_alter=True`，否则 SQLite 建表会失败。
        """
        column = Base.metadata.tables["documents"].columns["current_version_id"]
        fk = next(iter(column.foreign_keys))
        assert fk.target_fullname == "document_versions.id"
        assert fk.use_alter is True

    def test_all_fk_targets_exist(self) -> None:
        """★ 所有外键目标表都真实存在（防拼写错误）。"""
        known = set(EXPECTED_TABLES)
        for table in sorted(EXPECTED_TABLES):
            for column in Base.metadata.tables[table].columns:
                for fk in column.foreign_keys:
                    target_table = fk.target_fullname.split(".")[0]
                    assert target_table in known, (
                        f"{table}.{column.name} 指向不存在的表 {target_table}"
                    )

    def test_foreign_keys_enforced_in_connection(self, db_engine: object) -> None:
        """★ `PRAGMA foreign_keys` 在**每条**连接上都是 ON。"""
        with db_engine.connect() as connection:  # type: ignore[arg-type]
            assert connection.execute(text("PRAGMA foreign_keys")).scalar() == 1
        # 再取一条新连接验证（不是只在第一条上生效）
        with db_engine.connect() as connection:  # type: ignore[arg-type]
            assert connection.execute(text("PRAGMA foreign_keys")).scalar() == 1


class TestUniqueConstraints:
    """唯一约束。"""

    @pytest.mark.parametrize(
        ("table", "columns"),
        [
            ("semesters", ["user_id", "name"]),
            ("courses", ["semester_id", "name"]),
            ("document_versions", ["document_id", "version_no"]),
            # ★ 第三轮：全局 UNIQUE(sha256) 改为用户范围 UNIQUE(user_id, sha256)
            ("document_versions", ["user_id", "sha256"]),
            ("chunks", ["version_id", "chunk_index"]),
            ("concepts", ["normalized_name"]),
            ("concept_aliases", ["alias_normalized"]),
            ("knowledge_relations", ["source_concept_id", "target_concept_id", "relation_type"]),
            ("concept_occurrences", ["concept_id", "chunk_id"]),
            ("citations", ["message_id", "citation_index"]),
            ("agent_steps", ["run_id", "step_index"]),
            ("document_diffs", ["base_version_id", "target_version_id"]),
        ],
    )
    def test_unique_constraint_exists(self, table: str, columns: list[str]) -> None:
        """★ 设计中的唯一约束都存在。"""
        found = False
        for constraint in Base.metadata.tables[table].constraints:
            if constraint.__class__.__name__ != "UniqueConstraint":
                continue
            if [column.name for column in constraint.columns] == columns:
                found = True
                break
        assert found, f"{table} 缺少唯一约束 {columns}"

    def test_sha256_unique_within_user(self, db_engine: object) -> None:
        """★ `sha256` 在**用户范围内**唯一（第三轮由全局唯一改为用户内唯一）。

        ★ 变更原因：全局唯一会导致跨用户同内容上传泄露他人 `document_id`，
          且上传者的资料无法入库（第三轮 D.1 缺陷）。

        ★ 检测方式说明：`PRAGMA index_list` 对**表级** UNIQUE 约束返回的是
          自动索引名（`sqlite_autoindex_document_versions_N`），不含列名，
          因此无法靠索引名判断。改为直接检查 ORM 约束 + 实际插入验证。
        """
        table = Base.metadata.tables["document_versions"]
        unique_sets = [
            [column.name for column in constraint.columns]
            for constraint in table.constraints
            if constraint.__class__.__name__ == "UniqueConstraint"
        ]
        assert ["user_id", "sha256"] in unique_sets, (
            f"缺少 (user_id, sha256) 唯一约束，实际: {unique_sets}"
        )
        # ★ 必须**不存在**全局 sha256 唯一约束，否则跨用户仍会被阻塞
        assert ["sha256"] not in unique_sets, "仍存在全局 sha256 唯一约束，跨用户同内容无法入库"

    def test_sha256_duplicate_rejected_by_db(self, db_engine: object) -> None:
        """★ 同一用户插入重复 sha256 必须被数据库拒绝（不只是声明层面）。

        ★ 第三轮调整：原断言"全局重复被拒"，现改为"同一用户内重复被拒"，
          并**额外**验证"不同用户相同 sha256 允许"（这正是修复的目的）。
        """
        from sqlalchemy.exc import IntegrityError

        with db_engine.connect() as connection:  # type: ignore[arg-type]
            connection.execute(
                text(
                    "INSERT INTO semesters (id, user_id, name, academic_year, term_no, "
                    "created_at, updated_at) VALUES ('s1', :uid, '学期', '2024-2025', 1, "
                    "'2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
                ),
                {"uid": C.DEFAULT_USER_ID},
            )
            connection.execute(
                text(
                    "INSERT INTO courses (id, user_id, semester_id, name, created_at, updated_at) "
                    "VALUES ('c1', :uid, 's1', '课程', '2026-01-01T00:00:00Z', "
                    "'2026-01-01T00:00:00Z')"
                ),
                {"uid": C.DEFAULT_USER_ID},
            )
            connection.execute(
                text(
                    "INSERT INTO documents (id, user_id, course_id, title, created_at, "
                    "updated_at) VALUES ('d1', :uid, 'c1', '文档', '2026-01-01T00:00:00Z', "
                    "'2026-01-01T00:00:00Z')"
                ),
                {"uid": C.DEFAULT_USER_ID},
            )
            connection.commit()

            insert_version = text(
                "INSERT INTO document_versions (id, user_id, document_id, version_no, "
                "file_name, file_path, file_ext, file_size, sha256, status, created_at) "
                "VALUES (:vid, :uid, 'd1', :vno, 'x.pdf', 'documents/aa/x.pdf', 'pdf', 1, "
                ":sha, 'pending', '2026-01-01T00:00:00Z')"
            )
            connection.execute(
                insert_version,
                {"vid": "v1", "uid": C.DEFAULT_USER_ID, "vno": 1, "sha": "a" * 64},
            )
            connection.commit()

            # ★ 同一用户 + 相同 sha256 → 必须被拒
            with pytest.raises(IntegrityError):
                connection.execute(
                    insert_version,
                    {"vid": "v2", "uid": C.DEFAULT_USER_ID, "vno": 2, "sha": "a" * 64},
                )
                connection.commit()
            connection.rollback()

            # ★ 不同用户 + 相同 sha256 → 必须允许（第三轮修复的核心目标）
            connection.execute(
                text(
                    "INSERT INTO users (id, username, display_name, is_active, created_at, "
                    "updated_at) VALUES ('u2', 'other', '他人', 1, "
                    "'2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO semesters (id, user_id, name, academic_year, term_no, "
                    "created_at, updated_at) VALUES ('s2', 'u2', '学期2', '2024-2025', 1, "
                    "'2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO courses (id, user_id, semester_id, name, created_at, updated_at) "
                    "VALUES ('c2', 'u2', 's2', '课程2', '2026-01-01T00:00:00Z', "
                    "'2026-01-01T00:00:00Z')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO documents (id, user_id, course_id, title, created_at, "
                    "updated_at) VALUES ('d2', 'u2', 'c2', '文档2', '2026-01-01T00:00:00Z', "
                    "'2026-01-01T00:00:00Z')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO document_versions (id, user_id, document_id, version_no, "
                    "file_name, file_path, file_ext, file_size, sha256, status, created_at) "
                    "VALUES ('v3', 'u2', 'd2', 1, 'x.pdf', 'documents/aa/x.pdf', 'pdf', 1, "
                    ":sha, 'pending', '2026-01-01T00:00:00Z')"
                ),
                {"sha": "a" * 64},
            )
            connection.commit()

            stored = connection.execute(
                text("SELECT COUNT(*) FROM document_versions WHERE sha256 = :sha"),
                {"sha": "a" * 64},
            ).scalar()
            assert stored == 2, "不同用户应能各自存入相同 sha256 的版本"
            connection.rollback()


class TestIndexes:
    """索引。"""

    @pytest.mark.parametrize(
        ("table", "index_name"),
        [
            ("semesters", "ix_semesters_user"),
            ("courses", "ix_courses_semester"),
            ("documents", "ix_documents_course"),
            ("documents", "ix_documents_deleted"),
            ("document_versions", "ix_versions_document"),
            ("document_versions", "ix_versions_status"),
            ("chunks", "ix_chunks_parent"),
            ("chunks", "ix_chunks_version_type"),
            ("chunks", "ix_chunks_hash"),
            ("concepts", "ix_concepts_name"),
            ("concept_occurrences", "ix_occ_concept_sem"),
            ("knowledge_relations", "ix_relations_source"),
            ("knowledge_relations", "ix_relations_target"),
            ("citations", "ix_citations_message"),
            ("processing_tasks", "ix_tasks_version"),
        ],
    )
    def test_index_exists(self, table: str, index_name: str) -> None:
        """★ 设计中的索引都存在。"""
        names = {index.name for index in Base.metadata.tables[table].indexes}
        assert index_name in names, f"{table} 缺少索引 {index_name}，实际: {sorted(names)}"

    def test_all_user_scoped_tables_indexed_on_user(self) -> None:
        """★ 设计文档明确要求 user 索引的表必须建索引。

        ★ 说明：设计文档（03 §3）只为 `semesters` 与 `courses` 显式声明了
          `ix_*_user`。其余带 `user_id` 的表，实现中额外补了 user 索引
          （超出设计，属于正向增强），但不作为"必须"项断言——
          否则测试会变成"用实现定义设计"。
          当前缺 user 索引的表见 `test_documents_lacking_user_index`。
        """
        required = {
            "semesters": "ix_semesters_user",
            "courses": "ix_courses_user",
        }
        for table, index_name in required.items():
            names = {index.name for index in Base.metadata.tables[table].indexes}
            assert index_name in names, f"{table} 缺少设计要求的 {index_name}"

    def test_documents_lacking_user_index(self) -> None:
        """记录哪些带 `user_id` 的表没有 user 索引（技术债清单，不作为失败）。

        ★ 这是**已知状态**的显式记录：一旦未来补上索引，本断言会失败并提醒
          同步更新清单，避免"悄悄变化"。
        """
        lacking: list[str] = []
        for table in sorted(USER_SCOPED_TABLES - {"users"}):
            if "user_id" not in Base.metadata.tables[table].columns:
                continue
            indexed = set()
            for index in Base.metadata.tables[table].indexes:
                indexed.update(column.name for column in index.columns)
            if "user_id" not in indexed:
                lacking.append(table)

        # 当前仅 concept_aliases 缺（其访问路径是 concept_id → alias，影响很小）
        assert lacking == ["concept_aliases"], (
            f"缺 user 索引的表清单发生变化: {lacking}；"
            "若已补齐索引，请同步更新本断言与阶段六报告的技术债条目"
        )


class TestUserOwnership:
    """用户归属。"""

    def test_user_scoped_tables_have_user_id(self) -> None:
        """★ 需要用户归属的表都有 `user_id`。"""
        for table in sorted(USER_SCOPED_TABLES):
            assert "user_id" in Base.metadata.tables[table].columns, f"{table} 缺少 user_id"

    def test_tables_without_user_id_are_as_designed(self) -> None:
        """★ 按设计**不**带 `user_id` 的表。"""
        for table in sorted(TABLES_WITHOUT_USER_ID):
            assert "user_id" not in Base.metadata.tables[table].columns, f"{table} 不应含 user_id"

    def test_user_id_is_not_nullable(self) -> None:
        """`user_id` 不得为 NULL（否则隔离会失效）。"""
        for table in sorted(USER_SCOPED_TABLES - {"users"}):
            column = Base.metadata.tables[table].columns.get("user_id")
            if column is None:  # pragma: no cover
                continue
            assert column.nullable is False, f"{table}.user_id 允许 NULL"


class TestDeletionStrategy:
    """删除策略。"""

    def test_documents_use_soft_delete(self) -> None:
        """★ 资料用软删除（`deleted_at`），不物理删。"""
        columns = {column.name for column in Base.metadata.tables["documents"].columns}
        assert "deleted_at" in columns

    def test_documents_deleted_at_indexed(self) -> None:
        """软删除列有索引（列表过滤性能）。"""
        names = {index.name for index in Base.metadata.tables["documents"].indexes}
        assert "ix_documents_deleted" in names

    def test_citations_not_cascade_deleted(self) -> None:
        """`citations` 的外键级联策略与设计一致。

        ★ 第三轮变更（队长批准"决策二"）：来源外键全部由 `CASCADE` 改为
          **`SET NULL`**，与 03 §8.3「文档物理删除 → citations 保留（快照）」
          和 §9.8「禁止因文档删除而让历史引用变成空白」保持一致。

          原设计的 CASCADE 与这两条硬约束直接冲突：硬删除资料时数据库会
          级联静默删除引用行，历史回答的 `[n]` 全部失去依据。

        ★ `message_id` 仍为 `CASCADE`：引用依附于回答消息。删除整个会话是
          用户主动放弃该段历史，回答与引用应一起删除。这与"删除**资料**
          不删引用"是两个不同场景。
        """
        expected = {
            "message_id": "CASCADE",
            "chunk_id": "SET NULL",
            "version_id": "SET NULL",
            "document_id": "SET NULL",
            "semester_id": "SET NULL",
            "course_id": "SET NULL",
            "user_id": "RESTRICT",
        }
        for column_name, ondelete in expected.items():
            column = Base.metadata.tables["citations"].columns[column_name]
            fk = next(iter(column.foreign_keys))
            assert fk.ondelete == ondelete, (
                f"citations.{column_name} ondelete={fk.ondelete}，设计为 {ondelete}"
            )

    def test_soft_delete_preserves_citations(self) -> None:
        """★ 软删除路径**不**删除引用记录（历史可核验性）。"""
        import inspect as py_inspect

        from app.services import document_service

        source = py_inspect.getsource(document_service.delete_document)
        # 软删除分支（hard 之前的部分）不得出现删除 citations
        hard_branch = source.index("if hard:")
        soft_branch = source[:hard_branch]
        assert "Citation.__table__.delete()" not in soft_branch, "软删除分支不得删除引用记录"

    def test_chunks_cascade_from_version(self) -> None:
        """★ 文本块随版本级联删除（版本删了块无意义）。"""
        column = Base.metadata.tables["chunks"].columns["version_id"]
        fk = next(iter(column.foreign_keys))
        assert fk.ondelete == "CASCADE"


class TestCheckConstraints:
    """CHECK 约束。"""

    def test_chunks_parent_consistency(self, db_session: object) -> None:
        """★ 父块 `parent_id` 必须 NULL，子块必须非 NULL。"""
        from app.models import Chunk
        from sqlalchemy.exc import IntegrityError

        bad = Chunk(
            id="aaaaaaaa_00000_parent",
            user_id=C.DEFAULT_USER_ID,
            version_id="v1",
            parent_id="some_parent",  # 父块不应有 parent_id
            chunk_index=0,
            chunk_type="parent",
            content="x",
            char_count=1,
            content_hash="a" * 64,
        )
        db_session.add(bad)  # type: ignore[attr-defined]
        with pytest.raises(IntegrityError):
            db_session.flush()  # type: ignore[attr-defined]

    def test_document_status_enum(self, db_session: object) -> None:
        """`document_versions.status` 受 CHECK 约束。"""
        from app.models import DocumentVersion
        from sqlalchemy.exc import IntegrityError

        bad = DocumentVersion(
            user_id=C.DEFAULT_USER_ID,
            document_id="d1",
            version_no=1,
            file_name="x.pdf",
            file_path="documents/aa/x.pdf",
            file_ext="pdf",
            file_size=1,
            sha256="b" * 64,
            status="bogus_status",
        )
        db_session.add(bad)  # type: ignore[attr-defined]
        with pytest.raises(IntegrityError):
            db_session.flush()  # type: ignore[attr-defined]

    def test_term_no_check(self, db_session: object) -> None:
        """`semesters.term_no` 只能是 1/2/3。"""
        from app.models import Semester
        from sqlalchemy.exc import IntegrityError

        bad = Semester(
            user_id=C.DEFAULT_USER_ID,
            name="非法学期",
            academic_year="2024-2025",
            term_no=7,
        )
        db_session.add(bad)  # type: ignore[attr-defined]
        with pytest.raises(IntegrityError):
            db_session.flush()  # type: ignore[attr-defined]


class TestModelRegistry:
    """模型注册完整性。"""

    def test_eighteen_tables(self) -> None:
        """★ 恰好包含全部预期表（18 张设计表 + study_sites）。"""
        assert len(Base.metadata.tables) == len(EXPECTED_TABLES)
        assert set(Base.metadata.tables) == set(EXPECTED_TABLES)

    def test_all_models_use_raise_lazy(self) -> None:
        """★ 所有关系用 `lazy="raise"`（禁隐式 N+1 查询）。"""
        offenders: list[str] = []
        for mapper in Base.registry.mappers:
            for relation in mapper.relationships:
                if relation.lazy != "raise":
                    offenders.append(f"{mapper.class_.__name__}.{relation.key}={relation.lazy}")
        assert offenders == [], f"存在非 raise 懒加载: {offenders}"

    def test_every_table_has_created_at_except_settings(self) -> None:
        """除 `system_settings` 外，每张表都有 `created_at`。"""
        for table in sorted(EXPECTED_TABLES - {"system_settings"}):
            columns = {column.name for column in Base.metadata.tables[table].columns}
            assert "created_at" in columns, f"{table} 缺少 created_at"


class TestIdempotentInit:
    """初始化幂等。"""

    def test_create_all_twice(self, db_engine: object) -> None:
        """★ 重复建表不报错、不丢数据。"""
        from app.core.schema_init import create_all_tables

        create_all_tables(db_engine)  # type: ignore[arg-type]
        create_all_tables(db_engine)  # type: ignore[arg-type]
        assert len(inspect(db_engine).get_table_names()) == len(EXPECTED_TABLES)  # type: ignore[arg-type]

    def test_default_user_single_row(self, db_engine: object) -> None:
        """★ 重复初始化只保留一行默认用户。"""
        from app.core.schema_init import initialize_database

        initialize_database(db_engine)  # type: ignore[arg-type]
        with db_engine.connect() as connection:  # type: ignore[arg-type]
            count = connection.execute(text("SELECT COUNT(*) FROM users")).scalar()
        assert count == 1
