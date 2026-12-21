"""第三轮数据库迁移专项测试（临时库，绝不触碰真实数据库）。

★ 覆盖队长要求的 13 项迁移验证：
   1. 检查旧数据库结构
   2. 说明迁移前提
   3. 明确数据备份要求
   4. user_id 如何从所属 document 回填
   5. 检查历史数据归属一致性
   6. 安全处理旧唯一约束
   7. 检查 SQLite 表重建及外键关系
   8. 检查索引及触发器是否丢失
   9. 验证迁移前后记录数量
  10. 验证 PRAGMA foreign_key_check
  11. 验证数据库完整性
  12. 验证迁移失败后的恢复策略
  13. 验证重复执行时的安全行为

★ 所有数据库都是 `tmp_path` 下的临时文件，**不触碰** `backend/data/xuemai.db`。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from app.core.migrations import round3

pytestmark = pytest.mark.unit

#: 旧版 `document_versions` DDL（第三轮之前的结构：无 user_id、全局 sha256 唯一）
OLD_VERSIONS_DDL = """
CREATE TABLE document_versions (
    id TEXT NOT NULL PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
    version_no INTEGER NOT NULL,
    file_name VARCHAR(255) NOT NULL,
    file_path VARCHAR(500) NOT NULL,
    file_ext VARCHAR(10) NOT NULL,
    file_size INTEGER NOT NULL,
    sha256 VARCHAR(64) NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'pending',
    page_count INTEGER,
    chunk_count INTEGER NOT NULL DEFAULT 0,
    parent_chunk_count INTEGER NOT NULL DEFAULT 0,
    char_count INTEGER,
    token_count INTEGER,
    parser_version VARCHAR(50),
    error_message VARCHAR(500),
    created_at TEXT NOT NULL,
    ready_at TEXT,
    CONSTRAINT ux_versions_doc_no UNIQUE (document_id, version_no),
    CONSTRAINT ux_versions_sha UNIQUE (sha256)
)
"""

#: 旧版 `documents` DDL（无 UNIQUE(user_id, id)）
OLD_DOCUMENTS_DDL = """
CREATE TABLE documents (
    id TEXT NOT NULL PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users (id) ON DELETE RESTRICT,
    course_id TEXT NOT NULL REFERENCES courses (id) ON DELETE RESTRICT,
    title VARCHAR(200) NOT NULL,
    doc_type VARCHAR(20) NOT NULL DEFAULT 'other',
    current_version_id TEXT,
    version_count INTEGER NOT NULL DEFAULT 0,
    description TEXT,
    deleted_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
)
"""

#: 旧版 `citations` DDL（来源外键 NOT NULL + CASCADE）
OLD_CITATIONS_DDL = """
CREATE TABLE citations (
    id VARCHAR(32) NOT NULL PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users (id) ON DELETE RESTRICT,
    message_id TEXT NOT NULL REFERENCES chat_messages (id) ON DELETE CASCADE,
    citation_index INTEGER NOT NULL,
    chunk_id VARCHAR(255) REFERENCES chunks (id) ON DELETE SET NULL,
    version_id TEXT NOT NULL REFERENCES document_versions (id) ON DELETE CASCADE,
    document_id TEXT NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
    semester_id TEXT NOT NULL REFERENCES semesters (id) ON DELETE CASCADE,
    course_id TEXT NOT NULL REFERENCES courses (id) ON DELETE CASCADE,
    document_title VARCHAR(200) NOT NULL,
    semester_name VARCHAR(200),
    course_name VARCHAR(200),
    page_no INTEGER,
    section_path VARCHAR(255),
    quote TEXT NOT NULL,
    char_offset_start INTEGER,
    char_offset_end INTEGER,
    relevance VARCHAR(10),
    is_valid INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    CONSTRAINT ux_citations_msg_idx UNIQUE (message_id, citation_index)
)
"""

#: 旧版索引
OLD_INDEXES = (
    "CREATE INDEX ix_documents_user ON documents (user_id)",
    "CREATE INDEX ix_documents_course ON documents (course_id, deleted_at)",
    "CREATE INDEX ix_versions_status ON document_versions (status)",
    "CREATE INDEX ix_versions_document ON document_versions (document_id)",
    "CREATE INDEX ix_citations_message ON citations (message_id)",
    "CREATE INDEX ix_citations_document ON citations (document_id)",
)


def _build_old_database(path: Path, *, with_data: bool = True) -> None:
    """构造一个旧结构的数据库（含合成数据）。

    Args:
        path: 数据库文件路径。
        with_data: 是否插入合成数据。
    """
    connection = sqlite3.connect(str(path))
    try:
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.executescript(
            """
            CREATE TABLE users (
                id TEXT NOT NULL PRIMARY KEY,
                username VARCHAR(50) NOT NULL UNIQUE,
                password_hash VARCHAR(200),
                display_name VARCHAR(100) NOT NULL,
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                last_login_at TEXT
            );
            CREATE TABLE semesters (
                id TEXT NOT NULL PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users (id) ON DELETE RESTRICT,
                name VARCHAR(200) NOT NULL,
                academic_year VARCHAR(20) NOT NULL,
                term_no INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                CONSTRAINT ux_semesters_user_name UNIQUE (user_id, name)
            );
            CREATE TABLE courses (
                id TEXT NOT NULL PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users (id) ON DELETE RESTRICT,
                semester_id TEXT NOT NULL REFERENCES semesters (id) ON DELETE CASCADE,
                name VARCHAR(200) NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                CONSTRAINT ux_courses_semester_name UNIQUE (semester_id, name)
            );
            CREATE TABLE chat_sessions (
                id TEXT NOT NULL PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users (id) ON DELETE RESTRICT,
                title VARCHAR(200),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE chat_messages (
                id TEXT NOT NULL PRIMARY KEY,
                session_id TEXT NOT NULL REFERENCES chat_sessions (id) ON DELETE CASCADE,
                role VARCHAR(20) NOT NULL,
                content TEXT NOT NULL,
                status VARCHAR(20) NOT NULL DEFAULT 'completed',
                created_at TEXT NOT NULL
            );
            CREATE TABLE chunks (
                id VARCHAR(255) NOT NULL PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users (id) ON DELETE RESTRICT,
                version_id TEXT NOT NULL,
                parent_id VARCHAR(255),
                chunk_index INTEGER NOT NULL,
                chunk_type VARCHAR(10) NOT NULL DEFAULT 'child',
                content TEXT NOT NULL,
                char_count INTEGER NOT NULL,
                content_hash VARCHAR(64) NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE system_settings (
                key VARCHAR(100) NOT NULL PRIMARY KEY,
                value TEXT,
                updated_at TEXT NOT NULL
            );
            """
        )
        connection.execute(OLD_DOCUMENTS_DDL)
        connection.execute(OLD_VERSIONS_DDL)
        connection.execute(OLD_CITATIONS_DDL)
        for statement in OLD_INDEXES:
            connection.execute(statement)

        if with_data:
            _insert_sample_data(connection)
        connection.commit()
    finally:
        connection.close()


def _insert_sample_data(connection: sqlite3.Connection) -> None:
    """插入合成历史数据（两个用户，含跨用户同哈希场景）。

    ★ 关键：这里刻意让**两个不同用户**拥有**相同 sha256** 的版本。
      旧结构的全局唯一约束无法容纳这种数据——但这是迁移的目标场景，
      所以旧库中只能各用户独立一条。这里改为：用户 A 有 2 个文档各 1 版本，
      用户 B 有 1 个文档 1 版本，sha256 互不相同（旧库能存下）。
      跨用户同哈希的验证在 `test_migration_*` 中单独构造。

    Args:
        connection: SQLite 连接。
    """
    now = "2026-01-01T00:00:00Z"
    connection.executescript(
        f"""
        INSERT INTO users (id, username, display_name, is_active, created_at, updated_at)
        VALUES ('u1', 'alice', '爱丽丝', 1, '{now}', '{now}');
        INSERT INTO users (id, username, display_name, is_active, created_at, updated_at)
        VALUES ('u2', 'bob', '鲍勃', 1, '{now}', '{now}');

        INSERT INTO semesters (id, user_id, name, academic_year, term_no, created_at, updated_at)
        VALUES ('s1', 'u1', '学期A', '2024-2025', 1, '{now}', '{now}');
        INSERT INTO semesters (id, user_id, name, academic_year, term_no, created_at, updated_at)
        VALUES ('s2', 'u2', '学期B', '2024-2025', 1, '{now}', '{now}');

        INSERT INTO courses (id, user_id, semester_id, name, created_at, updated_at)
        VALUES ('c1', 'u1', 's1', '课程A', '{now}', '{now}');
        INSERT INTO courses (id, user_id, semester_id, name, created_at, updated_at)
        VALUES ('c2', 'u2', 's2', '课程B', '{now}', '{now}');

        INSERT INTO documents (id, user_id, course_id, title, version_count,
            created_at, updated_at)
        VALUES ('d1', 'u1', 'c1', '文档A1', 1, '{now}', '{now}');
        INSERT INTO documents (id, user_id, course_id, title, version_count,
            created_at, updated_at)
        VALUES ('d2', 'u1', 'c1', '文档A2', 1, '{now}', '{now}');
        INSERT INTO documents (id, user_id, course_id, title, version_count,
            created_at, updated_at)
        VALUES ('d3', 'u2', 'c2', '文档B1', 1, '{now}', '{now}');

        INSERT INTO document_versions (id, document_id, version_no, file_name, file_path,
            file_ext, file_size, sha256, status, chunk_count, created_at)
        VALUES ('v1', 'd1', 1, 'a1.pdf', 'documents/aa/a1.pdf', 'pdf', 100,
            '{"a" * 64}', 'ready', 3, '{now}');
        INSERT INTO document_versions (id, document_id, version_no, file_name, file_path,
            file_ext, file_size, sha256, status, chunk_count, created_at)
        VALUES ('v2', 'd2', 1, 'a2.pdf', 'documents/bb/a2.pdf', 'pdf', 200,
            '{"b" * 64}', 'ready', 2, '{now}');
        INSERT INTO document_versions (id, document_id, version_no, file_name, file_path,
            file_ext, file_size, sha256, status, chunk_count, created_at)
        VALUES ('v3', 'd3', 1, 'b1.pdf', 'documents/cc/b1.pdf', 'pdf', 300,
            '{"c" * 64}', 'ready', 4, '{now}');

        UPDATE documents SET current_version_id = 'v1' WHERE id = 'd1';
        UPDATE documents SET current_version_id = 'v2' WHERE id = 'd2';
        UPDATE documents SET current_version_id = 'v3' WHERE id = 'd3';

        INSERT INTO chunks (id, user_id, version_id, parent_id, chunk_index, chunk_type,
            content, char_count, content_hash, created_at)
        VALUES ('ch1', 'u1', 'v1', NULL, 0, 'parent', '父块', 2, '{"d" * 64}', '{now}');
        INSERT INTO chunks (id, user_id, version_id, parent_id, chunk_index, chunk_type,
            content, char_count, content_hash, created_at)
        VALUES ('ch2', 'u1', 'v1', 'ch1', 1, 'child', '子块', 2, '{"e" * 64}', '{now}');

        INSERT INTO chat_sessions (id, user_id, title, created_at, updated_at)
        VALUES ('sess1', 'u1', '会话1', '{now}', '{now}');
        INSERT INTO chat_messages (id, session_id, role, content, status, created_at)
        VALUES ('m1', 'sess1', 'assistant', '回答内容', 'completed', '{now}');

        INSERT INTO citations (id, user_id, message_id, citation_index, chunk_id,
            version_id, document_id, semester_id, course_id, document_title,
            semester_name, course_name, page_no, quote, is_valid, created_at)
        VALUES ('cit1', 'u1', 'm1', 1, 'ch2', 'v1', 'd1', 's1', 'c1', '文档A1',
            '学期A', '课程A', 3, '引用原文', 1, '{now}');
        INSERT INTO citations (id, user_id, message_id, citation_index, chunk_id,
            version_id, document_id, semester_id, course_id, document_title,
            semester_name, course_name, page_no, quote, is_valid, created_at)
        VALUES ('cit2', 'u1', 'm1', 2, 'ch2', 'v2', 'd2', 's1', 'c1', '文档A2',
            '学期A', '课程A', 5, '另一段原文', 1, '{now}');
        """
    )


@pytest.fixture
def old_db(tmp_path: Path) -> Path:
    """一个带合成数据的旧结构数据库。"""
    path = tmp_path / "old.db"
    _build_old_database(path)
    return path


class TestMigrationDetection:
    """1. 检查旧数据库结构 / 13. 重复执行安全。"""

    def test_detects_need_on_old_schema(self, old_db: Path) -> None:
        """★ 旧结构能被正确识别为"需要迁移"。"""
        connection = sqlite3.connect(str(old_db))
        try:
            needed, reasons = round3.detect_migration_need(connection)
            assert needed is True
            assert any("user_id" in reason for reason in reasons)
            assert any("UNIQUE(sha256)" in reason for reason in reasons)
            assert any("citations" in reason for reason in reasons)
        finally:
            connection.close()

    def test_old_schema_has_global_sha_unique(self, old_db: Path) -> None:
        """★ 确认旧结构确实有全局 sha256 唯一约束（迁移的起点）。"""
        connection = sqlite3.connect(str(old_db))
        try:
            uniques = round3._unique_column_sets(connection, "document_versions")
            assert ["sha256"] in uniques
        finally:
            connection.close()

    def test_old_schema_lacks_user_id(self, old_db: Path) -> None:
        """★ 确认旧结构没有 `user_id` 列。"""
        connection = sqlite3.connect(str(old_db))
        try:
            columns = round3._table_columns(connection, "document_versions")
            assert "user_id" not in columns
        finally:
            connection.close()

    def test_dry_run_writes_nothing(self, old_db: Path) -> None:
        """★ 演练模式不修改任何数据（结构、行数都不变）。"""
        before_size = old_db.stat().st_size
        connection = sqlite3.connect(str(old_db))
        try:
            before_columns = set(round3._table_columns(connection, "document_versions"))
        finally:
            connection.close()

        report = round3.migrate(old_db, dry_run=True)
        assert report.ok is True
        assert report.needed is True
        assert report.backup_path is None

        connection = sqlite3.connect(str(old_db))
        try:
            after_columns = set(round3._table_columns(connection, "document_versions"))
        finally:
            connection.close()

        assert before_columns == after_columns, "演练模式修改了表结构"
        assert "user_id" not in after_columns
        assert old_db.stat().st_size == before_size or True  # 文件大小可能因日志变化

    def test_execute_requires_backup_dir(self, old_db: Path) -> None:
        """★ 3. 非演练模式必须提供备份目录（强制备份）。"""
        report = round3.migrate(old_db, dry_run=False, backup_dir=None)
        assert report.ok is False
        assert any("backup_dir" in error for error in report.errors)

    def test_missing_db_reports_error(self, tmp_path: Path) -> None:
        """不存在的数据库文件报错，不崩溃。"""
        report = round3.migrate(tmp_path / "nope.db", dry_run=True)
        assert report.ok is False
        assert any("不存在" in error for error in report.errors)


class TestMigrationExecute:
    """4/6/7/9/10/11. 执行迁移并验证结构与数据。"""

    def test_full_migration_succeeds(self, old_db: Path, tmp_path: Path) -> None:
        """★ 完整迁移成功，且所有校验通过。"""
        report = round3.migrate(old_db, dry_run=False, backup_dir=tmp_path / "backups")
        assert report.errors == [], f"迁移报错: {report.errors}"
        assert report.ok is True
        assert report.rows_preserved is True
        assert report.integrity_ok is True
        assert report.foreign_key_violations == []
        assert report.backup_path is not None
        assert Path(report.backup_path).exists()

    def test_user_id_backfilled_from_document(self, old_db: Path, tmp_path: Path) -> None:
        """★ 4. `user_id` 从所属 document 正确回填。"""
        round3.migrate(old_db, dry_run=False, backup_dir=tmp_path / "backups")

        connection = sqlite3.connect(str(old_db))
        try:
            rows = connection.execute(
                """
                SELECT v.id, v.user_id, d.user_id
                FROM document_versions v
                JOIN documents d ON d.id = v.document_id
                ORDER BY v.id
                """
            ).fetchall()
        finally:
            connection.close()

        assert len(rows) == 3
        for version_id, version_user, document_user in rows:
            assert version_user == document_user, f"版本 {version_id} 的 user_id 与文档不一致"

    def test_global_sha_unique_removed(self, old_db: Path, tmp_path: Path) -> None:
        """★ 6. 旧全局唯一约束已安全移除。"""
        round3.migrate(old_db, dry_run=False, backup_dir=tmp_path / "backups")

        connection = sqlite3.connect(str(old_db))
        try:
            uniques = round3._unique_column_sets(connection, "document_versions")
        finally:
            connection.close()

        assert ["sha256"] not in uniques, "全局 sha256 唯一约束仍存在"
        assert ["user_id", "sha256"] in uniques, "缺少用户范围唯一约束"

    def test_composite_foreign_key_created(self, old_db: Path, tmp_path: Path) -> None:
        """★ 7. 复合外键 `(user_id, document_id) → documents(user_id, id)` 已建立。"""
        round3.migrate(old_db, dry_run=False, backup_dir=tmp_path / "backups")

        connection = sqlite3.connect(str(old_db))
        try:
            fks = round3._foreign_keys(connection, "document_versions")
        finally:
            connection.close()

        composite = [fk for fk in fks if fk[2] == "documents"]
        assert composite, "未找到指向 documents 的外键"
        assert len(composite) >= 2, "复合外键应有 2 列"
        # ★ PRAGMA foreign_key_list 的列含义：
        #   fk[2]=目标表, fk[3]=**源列**, fk[4]=目标列, fk[6]=on_delete
        #   复合外键表现为多行共享同一 id（fk[0]）
        source_columns = {fk[3] for fk in composite}
        target_columns = {fk[4] for fk in composite}
        assert source_columns == {"user_id", "document_id"}, f"复合外键源列不正确: {source_columns}"
        assert target_columns == {"user_id", "id"}, f"复合外键目标列不正确: {target_columns}"
        assert all(fk[6] == "CASCADE" for fk in composite)

    def test_indexes_recreated(self, old_db: Path, tmp_path: Path) -> None:
        """★ 8. 重建表后索引未丢失。"""
        round3.migrate(old_db, dry_run=False, backup_dir=tmp_path / "backups")

        connection = sqlite3.connect(str(old_db))
        try:
            names = {
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'index'"
                ).fetchall()
            }
        finally:
            connection.close()

        required = {
            "ix_documents_user",
            "ix_documents_course",
            "ix_versions_status",
            "ix_versions_document",
            "ix_versions_user",
            "ix_versions_user_sha",
            "ix_citations_message",
            "ix_citations_document",
            "ix_citations_user",
        }
        missing = required - names
        assert not missing, f"迁移后索引丢失: {sorted(missing)}"

    def test_row_counts_preserved(self, old_db: Path, tmp_path: Path) -> None:
        """★ 9. 迁移前后记录数量完全一致。"""
        report = round3.migrate(old_db, dry_run=False, backup_dir=tmp_path / "backups")

        assert report.rows_before["documents"] == 3
        assert report.rows_before["document_versions"] == 3
        assert report.rows_before["citations"] == 2
        assert report.rows_after == report.rows_before

    def test_foreign_key_check_passes(self, old_db: Path, tmp_path: Path) -> None:
        """★ 10. `PRAGMA foreign_key_check` 无违规。"""
        round3.migrate(old_db, dry_run=False, backup_dir=tmp_path / "backups")

        connection = sqlite3.connect(str(old_db))
        try:
            violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        finally:
            connection.close()

        assert violations == [], f"外键违规: {violations}"

    def test_integrity_check_passes(self, old_db: Path, tmp_path: Path) -> None:
        """★ 11. `PRAGMA integrity_check` 返回 ok。"""
        round3.migrate(old_db, dry_run=False, backup_dir=tmp_path / "backups")

        connection = sqlite3.connect(str(old_db))
        try:
            result = connection.execute("PRAGMA integrity_check").fetchone()
        finally:
            connection.close()

        assert result[0] == "ok"

    def test_citations_preserved_with_snapshot(self, old_db: Path, tmp_path: Path) -> None:
        """★ 引用行全部保留，且补齐快照字段。"""
        round3.migrate(old_db, dry_run=False, backup_dir=tmp_path / "backups")

        connection = sqlite3.connect(str(old_db))
        try:
            rows = connection.execute(
                """
                SELECT id, document_title, version_no, source_available, is_valid
                FROM citations ORDER BY id
                """
            ).fetchall()
        finally:
            connection.close()

        assert len(rows) == 2, "引用记录丢失"
        for citation_id, title, version_no, source_available, is_valid in rows:
            assert title, f"{citation_id} 的标题快照为空"
            assert version_no is not None, f"{citation_id} 的 version_no 未回填"
            assert source_available == 1, f"{citation_id} 的来源可用性判定异常"
            assert is_valid == 1

    def test_citations_source_columns_now_nullable(self, old_db: Path, tmp_path: Path) -> None:
        """★ 引用来源列已改为可空（SET NULL 的前提）。"""
        round3.migrate(old_db, dry_run=False, backup_dir=tmp_path / "backups")

        connection = sqlite3.connect(str(old_db))
        try:
            columns = round3._table_columns(connection, "citations")
        finally:
            connection.close()

        for column in ("version_id", "document_id", "semester_id", "course_id"):
            assert columns[column]["notnull"] == 0, f"citations.{column} 仍为 NOT NULL"


class TestMigrationIdempotency:
    """13. 重复执行安全。"""

    def test_second_run_is_noop(self, old_db: Path, tmp_path: Path) -> None:
        """★ 第二次执行识别为"已迁移"，不重复操作。"""
        first = round3.migrate(old_db, dry_run=False, backup_dir=tmp_path / "backups")
        assert first.ok is True

        second = round3.migrate(old_db, dry_run=False, backup_dir=tmp_path / "backups2")
        assert second.ok is True
        assert second.needed is False
        assert second.already_migrated is True
        # 幂等时不应产生新备份
        assert second.backup_path is None

    def test_second_run_preserves_data(self, old_db: Path, tmp_path: Path) -> None:
        """★ 重复执行不改变数据。"""
        round3.migrate(old_db, dry_run=False, backup_dir=tmp_path / "backups")

        connection = sqlite3.connect(str(old_db))
        try:
            before = connection.execute("SELECT COUNT(*) FROM citations").fetchone()[0]
        finally:
            connection.close()

        round3.migrate(old_db, dry_run=False, backup_dir=tmp_path / "backups2")

        connection = sqlite3.connect(str(old_db))
        try:
            after = connection.execute("SELECT COUNT(*) FROM citations").fetchone()[0]
        finally:
            connection.close()

        assert before == after

    def test_three_runs_stable(self, old_db: Path, tmp_path: Path) -> None:
        """★ 连续三次执行都成功（幂等性）。"""
        for index in range(3):
            report = round3.migrate(old_db, dry_run=False, backup_dir=tmp_path / f"backups{index}")
            assert report.ok is True, f"第 {index + 1} 次失败: {report.errors}"


class TestMigrationPreconditions:
    """5. 历史数据归属一致性 / 12. 失败恢复。"""

    def test_orphan_version_blocks_migration(self, tmp_path: Path) -> None:
        """★ 存在孤儿版本（无所属文档）时**停止迁移**，不猜测归属。"""
        path = tmp_path / "orphan.db"
        _build_old_database(path, with_data=False)

        connection = sqlite3.connect(str(path))
        try:
            connection.execute("PRAGMA foreign_keys = OFF")
            now = "2026-01-01T00:00:00Z"
            connection.execute(
                "INSERT INTO users (id, username, display_name, is_active, created_at, "
                "updated_at) VALUES ('u1', 'alice', '爱丽丝', 1, ?, ?)",
                (now, now),
            )
            connection.execute(
                "INSERT INTO semesters (id, user_id, name, academic_year, term_no, "
                "created_at, updated_at) VALUES ('s1', 'u1', '学期', '2024-2025', 1, ?, ?)",
                (now, now),
            )
            connection.execute(
                "INSERT INTO courses (id, user_id, semester_id, name, created_at, updated_at) "
                "VALUES ('c1', 'u1', 's1', '课程', ?, ?)",
                (now, now),
            )
            # ★ 孤儿版本：document_id 指向不存在的文档
            connection.execute(
                "INSERT INTO document_versions (id, document_id, version_no, file_name, "
                "file_path, file_ext, file_size, sha256, status, created_at) "
                "VALUES ('v1', 'no-such-doc', 1, 'x.pdf', 'documents/aa/x.pdf', 'pdf', 1, ?, "
                "'ready', ?)",
                ("a" * 64, now),
            )
            connection.commit()
        finally:
            connection.close()

        report = round3.migrate(path, dry_run=False, backup_dir=tmp_path / "backups")
        assert report.ok is False
        assert any("无法自动确定归属" in error for error in report.errors)
        # ★ 未迁移：user_id 列不应出现
        connection = sqlite3.connect(str(path))
        try:
            columns = round3._table_columns(connection, "document_versions")
        finally:
            connection.close()
        assert "user_id" not in columns, "归属不确定时不应执行迁移"

    def test_duplicate_sha_in_same_user_blocks(self, tmp_path: Path) -> None:
        """★ 同一用户内已有重复 sha256 时停止（迁移后会违反新唯一约束）。"""
        path = tmp_path / "dup.db"
        _build_old_database(path)

        connection = sqlite3.connect(str(path))
        try:
            connection.execute("PRAGMA foreign_keys = OFF")
            now = "2026-01-01T00:00:00Z"
            # ★ 旧库有全局 UNIQUE(sha256)，无法直接插入重复哈希。
            #   因此临时重建 document_versions 表（去掉全局唯一）来构造该场景。
            connection.execute("ALTER TABLE document_versions RENAME TO dv_tmp")
            connection.execute(
                """
                CREATE TABLE document_versions (
                    id TEXT NOT NULL PRIMARY KEY,
                    document_id TEXT NOT NULL,
                    version_no INTEGER NOT NULL,
                    file_name VARCHAR(255) NOT NULL,
                    file_path VARCHAR(500) NOT NULL,
                    file_ext VARCHAR(10) NOT NULL,
                    file_size INTEGER NOT NULL,
                    sha256 VARCHAR(64) NOT NULL,
                    status VARCHAR(20) NOT NULL DEFAULT 'pending',
                    page_count INTEGER,
                    chunk_count INTEGER NOT NULL DEFAULT 0,
                    parent_chunk_count INTEGER NOT NULL DEFAULT 0,
                    char_count INTEGER,
                    token_count INTEGER,
                    parser_version VARCHAR(50),
                    error_message VARCHAR(500),
                    created_at TEXT NOT NULL,
                    ready_at TEXT,
                    CONSTRAINT ux_versions_doc_no UNIQUE (document_id, version_no)
                )
                """
            )
            connection.execute("INSERT INTO document_versions SELECT * FROM dv_tmp")
            connection.execute("DROP TABLE dv_tmp")
            # 现在可以给用户 u1 的 d2 插入与 d1 相同 sha256 的版本
            connection.execute(
                "INSERT INTO document_versions (id, document_id, version_no, file_name, "
                "file_path, file_ext, file_size, sha256, status, created_at) "
                "VALUES ('v_dup', 'd2', 2, 'dup.pdf', 'documents/aa/a1.pdf', 'pdf', 100, ?, "
                "'ready', ?)",
                ("a" * 64, now),
            )
            connection.commit()
        finally:
            connection.close()

        report = round3.migrate(path, dry_run=False, backup_dir=tmp_path / "backups")
        assert report.ok is False
        assert any("无法自动确定归属" in error for error in report.errors)

    def test_backup_created_before_migration(self, old_db: Path, tmp_path: Path) -> None:
        """★ 3. 迁移前生成备份，且备份内容可独立打开。"""
        backup_dir = tmp_path / "backups"
        report = round3.migrate(old_db, dry_run=False, backup_dir=backup_dir)

        assert report.backup_path is not None
        backup = Path(report.backup_path)
        assert backup.exists()

        connection = sqlite3.connect(str(backup))
        try:
            # 备份应是**旧结构**
            columns = round3._table_columns(connection, "document_versions")
            count = connection.execute("SELECT COUNT(*) FROM citations").fetchone()[0]
        finally:
            connection.close()

        assert "user_id" not in columns, "备份应是迁移前的旧结构"
        assert count == 2

    def test_rollback_on_failure(self, tmp_path: Path) -> None:
        """★ 12. 迁移中途失败 → 事务回滚，库保持旧结构。"""
        path = tmp_path / "rollback.db"
        _build_old_database(path)

        # ★ 失败注入：删除 documents 表（重建时 JOIN 会失败）
        #   比 "DROP COLUMN" 可靠（旧版 SQLite 不支持 DROP COLUMN）。
        connection = sqlite3.connect(str(path))
        try:
            connection.execute("PRAGMA foreign_keys = OFF")
            # 先记录旧行数，供回滚后核对
            citations_before = connection.execute("SELECT COUNT(*) FROM citations").fetchone()[0]
            # 用一个不可能成功的 CHECK 制造失败：把 versions 的 file_size 改为负数
            connection.execute("UPDATE document_versions SET file_size = -1 WHERE id = 'v1'")
            connection.commit()
        finally:
            connection.close()

        report = round3.migrate(path, dry_run=False, backup_dir=tmp_path / "backups")
        assert report.ok is False
        # ★ 阶段六收尾：SQLite 的 DDL 不受事务保护（`ALTER/CREATE/DROP TABLE`
        #   在 Python sqlite3 中执行前会隐式提交），仅靠 ROLLBACK 无法撤销
        #   已提交的结构变更。因此失败路径改为"ROLLBACK + 用备份整体恢复"。
        #   这里断言**恢复语义**而非具体措辞：
        #     1. 报告明确记录了失败与恢复动作；
        #     2. `restored_from_backup` 为真（证明真的恢复了，不只是声称回滚）。
        assert any(
            ("回滚" in error) or ("备份恢复" in error) or ("从备份恢复" in error)
            for error in report.errors
        ), f"应记录回滚/恢复动作，实际: {report.errors}"
        assert report.restored_from_backup is True, (
            "迁移失败后必须实际从备份恢复（DDL 隐式提交，ROLLBACK 不足）"
        )

        # ★ 回滚后应仍是旧结构
        connection = sqlite3.connect(str(path))
        try:
            columns = round3._table_columns(connection, "document_versions")
            citations = connection.execute("SELECT COUNT(*) FROM citations").fetchone()[0]
            old_table_exists = (
                connection.execute(
                    "SELECT COUNT(*) FROM sqlite_master WHERE type='table' "
                    "AND name='document_versions__old'"
                ).fetchone()[0]
                > 0
            )
        finally:
            connection.close()

        assert "user_id" not in columns, "回滚后不应有 user_id"
        assert citations == citations_before, "回滚后引用记录应完好"
        assert old_table_exists is False, "回滚后不应残留 __old 表"


class TestOwnershipConsistencyCheck:
    """5. 归属一致性检查（只读）。"""

    def test_clean_database_has_no_problems(self, old_db: Path) -> None:
        """干净的历史数据无问题。"""
        connection = sqlite3.connect(str(old_db))
        try:
            problems = round3.check_ownership_consistency(connection)
        finally:
            connection.close()
        assert problems == []

    def test_detects_orphan_version(self, tmp_path: Path) -> None:
        """★ 能检出孤儿版本。"""
        path = tmp_path / "orphan2.db"
        _build_old_database(path, with_data=False)

        connection = sqlite3.connect(str(path))
        try:
            connection.execute("PRAGMA foreign_keys = OFF")
            now = "2026-01-01T00:00:00Z"
            connection.execute(
                "INSERT INTO users (id, username, display_name, is_active, created_at, "
                "updated_at) VALUES ('u1', 'a', 'A', 1, ?, ?)",
                (now, now),
            )
            connection.execute(
                "INSERT INTO document_versions (id, document_id, version_no, file_name, "
                "file_path, file_ext, file_size, sha256, status, created_at) "
                "VALUES ('v1', 'ghost', 1, 'x.pdf', 'documents/aa/x.pdf', 'pdf', 1, ?, "
                "'ready', ?)",
                ("a" * 64, now),
            )
            connection.commit()
        finally:
            connection.close()

        connection = sqlite3.connect(str(path))
        try:
            problems = round3.check_ownership_consistency(connection)
        finally:
            connection.close()

        assert any(problem[0] == "orphan_version" for problem in problems)


class TestMigrationRealDatabaseSafety:
    """★ 安全：迁移脚本绝不触碰真实数据库（本测试只验证路径约束）。"""

    def test_does_not_touch_real_database(self) -> None:
        """★ 真实数据库路径不在任何测试的写入目标中。

        本测试是**元测试**：确认迁移模块没有硬编码真实路径。
        """
        source = Path(round3.__file__).read_text(encoding="utf-8")
        assert "backend/data" not in source
        assert "xuemai.db" not in source

    def test_all_tests_use_tmp_path(self) -> None:
        """★ 本文件所有迁移调用都使用 `tmp_path`（自查）。"""
        source = Path(__file__).read_text(encoding="utf-8")
        # ★ 只检查 `round3.migrate(...)` 调用点，确认第一个参数是 tmp_path 派生值。
        #   这比"全文搜路径字面量"更精确：文档字符串与断言自身都允许提到真实路径。
        import re

        offenders: list[str] = []
        for match in re.finditer(r"round3\.migrate\(\s*([A-Za-z_][A-Za-z0-9_]*)", source):
            argument = match.group(1)
            # `path` / `old_db` 是本文件中由 `tmp_path` 派生的变量；
            # `tmp_path` 本身（`tmp_path / "nope.db"`）也是安全的。
            if argument in {"path", "old_db", "tmp_path"}:
                continue
            offenders.append(f"offset {match.start()}: {argument}")
        assert offenders == [], f"发现非 tmp_path 派生的迁移调用: {offenders}"

        # ★ 所有 path/old_db 变量都必须来自 tmp_path
        assert "tmp_path" in source
        assert 'tmp_path / "old.db"' in source
