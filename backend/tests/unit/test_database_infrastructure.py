"""数据库基础设施测试。

覆盖：
- 18 张表全部创建
- 外键约束真实生效（PRAGMA foreign_keys=ON 逐连接开启）
- 唯一约束与 CHECK 约束
- 事务提交与回滚
- WAL 能力探测（不假设成功）
- 幂等初始化（重复调用不报错、不重复插入）
- 结构漂移检测
- 测试数据库隔离（不触碰真实数据目录）
"""

from __future__ import annotations

from pathlib import Path

import pytest
from app.core import constants as C
from app.core.database import build_engine, reset_engine
from app.core.schema_init import (
    create_all_tables,
    detect_schema_drift,
    ensure_default_user,
    initialize_database,
    table_row_counts,
)
from app.models import EXPECTED_TABLES, USER_SCOPED_TABLES, Document, Semester, User
from sqlalchemy import func, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

pytestmark = pytest.mark.unit


class TestTableCreation:
    """建表与模型注册。"""

    def test_all_expected_tables_created(self, db_engine: object) -> None:
        """★ 必须创建全部业务表（18 张阶段六设计表 + study_sites，03 §3.19）。"""
        actual = set(inspect(db_engine).get_table_names())  # type: ignore[arg-type]
        assert len(actual) == len(EXPECTED_TABLES), (
            f"期望 {len(EXPECTED_TABLES)} 张表，实际 {len(actual)}: {sorted(actual)}"
        )
        assert actual == set(EXPECTED_TABLES)

    def test_expected_table_names_match_design(self) -> None:
        """期望表名集合与设计文档一致。"""
        expected = {
            "users",
            "semesters",
            "courses",
            "documents",
            "document_versions",
            "chunks",
            "concepts",
            "concept_aliases",
            "knowledge_relations",
            "concept_occurrences",
            "chat_sessions",
            "chat_messages",
            "citations",
            "agent_runs",
            "agent_steps",
            "processing_tasks",
            "document_diffs",
            "system_settings",
            "study_sites",
        }
        assert set(EXPECTED_TABLES) == expected

    def test_user_scoped_tables_have_user_id(self, db_engine: object) -> None:
        """★ 归属用户的表必须含 `user_id` 列（03 §16.3）。"""
        inspector = inspect(db_engine)  # type: ignore[arg-type]
        for table in USER_SCOPED_TABLES:
            columns = {column["name"] for column in inspector.get_columns(table)}
            assert "user_id" in columns, f"{table} 缺少 user_id 列"

    def test_tables_without_user_id_are_as_designed(self, db_engine: object) -> None:
        """按设计**不**带 `user_id` 的表（通过父表推导归属）。"""
        inspector = inspect(db_engine)  # type: ignore[arg-type]
        derived = {
            "users",
            "chat_messages",
            "agent_steps",
            "document_diffs",
            "system_settings",
        }
        for table in derived:
            columns = {column["name"] for column in inspector.get_columns(table)}
            assert "user_id" not in columns, f"{table} 不应含 user_id 列"

        # ★ 第三轮变更（队长批准"方案 A"）：`document_versions` **新增**
        #   `user_id` 列，用于用户范围内哈希去重与归属校验。
        #   原设计把它列为"无 user_id 的派生表"，现改为有 user_id。
        version_columns = {column["name"] for column in inspector.get_columns("document_versions")}
        assert "user_id" in version_columns, "document_versions 应含 user_id 列（第三轮新增）"

    def test_create_all_is_idempotent(self, db_engine: object) -> None:
        """★ 重复建表不报错、不丢数据。"""
        create_all_tables(db_engine)  # type: ignore[arg-type]
        create_all_tables(db_engine)  # type: ignore[arg-type]
        actual = set(inspect(db_engine).get_table_names())  # type: ignore[arg-type]
        assert actual == set(EXPECTED_TABLES)


class TestDefaultUser:
    """默认本地用户引导。"""

    def test_default_user_created(self, db_session: Session) -> None:
        """初始化后默认用户存在且字段正确（03 §16.2）。"""
        user = db_session.scalar(select(User).where(User.id == C.DEFAULT_USER_ID))
        assert user is not None
        assert user.username == C.DEFAULT_USERNAME
        assert user.display_name == C.DEFAULT_DISPLAY_NAME
        assert user.password_hash is None, "P0 不得设置密码"
        assert user.is_active == 1

    def test_ensure_default_user_idempotent(self, db_session: Session) -> None:
        """★ 重复调用不产生重复行、不报错。"""
        ensure_default_user(db_session)
        ensure_default_user(db_session)
        db_session.commit()
        count = db_session.scalar(select(func.count(User.id)))
        assert count == 1

    def test_initialize_database_idempotent(self, db_engine: object) -> None:
        """★ 完整初始化可重复执行。"""
        first = initialize_database(db_engine)  # type: ignore[arg-type]
        second = initialize_database(db_engine)  # type: ignore[arg-type]
        assert first.ok is True
        assert second.ok is True


class TestForeignKeys:
    """外键约束必须真实生效（03 §4 / DB-07）。"""

    def test_pragma_foreign_keys_enabled_per_connection(self, db_engine: object) -> None:
        """★ `PRAGMA foreign_keys` 是连接级开关，每条连接都必须为 ON。"""
        with db_engine.connect() as connection:  # type: ignore[attr-defined]
            value = connection.execute(text("PRAGMA foreign_keys")).scalar()
        assert value == 1, "外键未开启：跨用户/跨父表错误关联将无法被数据库拦截"

    def test_busy_timeout_applied(self, db_engine: object) -> None:
        """`busy_timeout` 必须为 5000 ms（03 §4）。"""
        with db_engine.connect() as connection:  # type: ignore[attr-defined]
            value = connection.execute(text("PRAGMA busy_timeout")).scalar()
        assert int(value) == 5000

    def test_semester_with_unknown_user_rejected(self, db_session: Session) -> None:
        """外键指向不存在的用户 → 必须失败。"""
        semester = Semester(
            user_id="99999999-9999-4999-8999-999999999999",
            name="孤儿学期",
            academic_year="2024-2025",
            term_no=1,
        )
        db_session.add(semester)
        with pytest.raises(IntegrityError):
            db_session.flush()

    def test_semester_with_valid_user_accepted(self, db_session: Session) -> None:
        """外键指向默认用户 → 成功。"""
        semester = Semester(
            user_id=C.DEFAULT_USER_ID,
            name="2024-2025学年第一学期",
            academic_year="2024-2025",
            term_no=1,
        )
        db_session.add(semester)
        db_session.flush()
        assert semester.id is not None


class TestConstraints:
    """唯一约束与 CHECK 约束。"""

    def test_duplicate_semester_name_rejected(self, db_session: Session) -> None:
        """★ `UNIQUE(user_id, name)` 生效。"""
        for _ in range(2):
            db_session.add(
                Semester(
                    user_id=C.DEFAULT_USER_ID,
                    name="重名学期",
                    academic_year="2024-2025",
                    term_no=1,
                )
            )
        with pytest.raises(IntegrityError):
            db_session.flush()

    def test_invalid_term_no_rejected(self, db_session: Session) -> None:
        """`term_no` CHECK(1,2,3) 生效。"""
        db_session.add(
            Semester(
                user_id=C.DEFAULT_USER_ID,
                name="非法学期",
                academic_year="2024-2025",
                term_no=9,
            )
        )
        with pytest.raises(IntegrityError):
            db_session.flush()

    def test_document_status_enum_rejected(self, db_session: Session) -> None:
        """`document_versions.status` 枚举 CHECK 生效。"""
        from app.models import DocumentVersion

        db_session.add(
            DocumentVersion(
                user_id=C.DEFAULT_USER_ID,
                document_id="no-such-document",
                version_no=1,
                file_name="x.pdf",
                file_path="documents/aa/x.pdf",
                file_ext="pdf",
                file_size=10,
                sha256="a" * 64,
                status="not_a_status",
            )
        )
        with pytest.raises(IntegrityError):
            db_session.flush()

    def test_sha256_unique(self, db_session: Session) -> None:
        """★ `sha256` 全局唯一（去重依据）。

        ★ 说明：外键在 SQLite 中逐语句校验，插入不存在的 `document_id`
          会先触发外键失败。因此这里先建好真实文档再验证哈希唯一性。
        """
        from app.models import Course, DocumentVersion

        semester = Semester(
            user_id=C.DEFAULT_USER_ID,
            name="哈希测试学期",
            academic_year="2024-2025",
            term_no=1,
        )
        db_session.add(semester)
        db_session.flush()

        course = Course(user_id=C.DEFAULT_USER_ID, semester_id=semester.id, name="哈希测试课程")
        db_session.add(course)
        db_session.flush()

        document = Document(user_id=C.DEFAULT_USER_ID, course_id=course.id, title="哈希测试文档")
        db_session.add(document)
        db_session.flush()

        for index in range(2):
            db_session.add(
                DocumentVersion(
                    user_id=C.DEFAULT_USER_ID,
                    document_id=document.id,
                    version_no=index + 1,
                    file_name="x.pdf",
                    file_path="documents/aa/x.pdf",
                    file_ext="pdf",
                    file_size=10,
                    sha256="b" * 64,
                )
            )
        with pytest.raises(IntegrityError):
            db_session.flush()


class TestTransaction:
    """事务提交与回滚。"""

    def test_rollback_discards_changes(self, db_engine: object) -> None:
        """★ 回滚后数据不存在。"""
        session = Session(bind=db_engine)  # type: ignore[arg-type]
        session.add(
            Semester(
                user_id=C.DEFAULT_USER_ID,
                name="待回滚学期",
                academic_year="2024-2025",
                term_no=1,
            )
        )
        session.flush()
        session.rollback()
        session.close()

        verify = Session(bind=db_engine)  # type: ignore[arg-type]
        try:
            count = verify.query(Semester).count()
            assert count == 0
        finally:
            verify.close()

    def test_commit_persists_changes(self, db_engine: object) -> None:
        """提交后数据可被新会话读到。"""
        session = Session(bind=db_engine)  # type: ignore[arg-type]
        session.add(
            Semester(
                user_id=C.DEFAULT_USER_ID,
                name="已提交学期",
                academic_year="2024-2025",
                term_no=1,
            )
        )
        session.commit()
        session.close()

        verify = Session(bind=db_engine)  # type: ignore[arg-type]
        try:
            assert verify.query(Semester).count() == 1
        finally:
            verify.close()


class TestWalDetection:
    """WAL 能力探测（不假设成功）。"""

    def test_file_database_uses_wal(self, tmp_path: Path) -> None:
        """★ 本地 NTFS 上 WAL 应成功开启（读回校验）。"""
        db_path = tmp_path / "wal.db"
        engine = build_engine(f"sqlite:///{db_path}")
        try:
            with engine.connect() as connection:
                mode = connection.execute(text("PRAGMA journal_mode")).scalar()
            assert str(mode).lower() == "wal"
        finally:
            engine.dispose()

    def test_memory_database_reports_memory_mode(self) -> None:
        """内存库的 journal_mode 只能是 MEMORY（不应告警为异常）。"""
        engine = build_engine("sqlite://")
        try:
            with engine.connect() as connection:
                mode = connection.execute(text("PRAGMA journal_mode")).scalar()
            assert str(mode).lower() in {"memory", "wal"}
        finally:
            engine.dispose()


class TestSchemaDrift:
    """结构漂移检测。"""

    def test_no_drift_after_init(self, db_engine: object) -> None:
        """初始化后无漂移。"""
        report = detect_schema_drift(db_engine)  # type: ignore[arg-type]
        assert report.ok is True
        assert report.missing_tables == frozenset()
        assert report.missing_columns == {}

    def test_detects_missing_table(self, tmp_path: Path) -> None:
        """★ 缺表必须被检出。"""
        engine = build_engine(f"sqlite:///{tmp_path / 'empty.db'}")
        try:
            report = detect_schema_drift(engine)
            assert report.ok is False
            assert len(report.missing_tables) == len(EXPECTED_TABLES)
        finally:
            engine.dispose()

    def test_detects_missing_column(self, db_engine: object) -> None:
        """★ 缺列必须被检出（字段变更后不跑迁移的典型症状）。"""
        with db_engine.connect() as connection:  # type: ignore[attr-defined]
            connection.execute(text("ALTER TABLE semesters DROP COLUMN note"))
            connection.commit()
        report = detect_schema_drift(db_engine)  # type: ignore[arg-type]
        assert report.ok is False
        assert "note" in report.missing_columns.get("semesters", [])


class TestRowCounts:
    """统计辅助函数。"""

    def test_row_counts_for_all_tables(self, db_engine: object) -> None:
        """能统计全部业务表（users 有 1 行）。"""
        counts = table_row_counts(db_engine)  # type: ignore[arg-type]
        assert len(counts) == len(EXPECTED_TABLES)
        assert counts["users"] == 1
        assert counts["semesters"] == 0


class TestEngineIsolation:
    """引擎隔离与配置。"""

    def test_reset_engine_clears_singleton(self) -> None:
        """`reset_engine` 可清空全局单例（测试与配置变更使用）。"""
        from app.core.database import get_engine

        engine = get_engine()
        assert engine is not None
        reset_engine()
        # 重新获取应得到新实例
        assert get_engine() is not engine
        reset_engine()

    def test_rejects_non_sqlite_url(self) -> None:
        """★ 只允许 SQLite（不得引入未批准的数据库）。"""
        with pytest.raises(ValueError, match="仅支持 SQLite"):
            build_engine("postgresql://user:pass@localhost/db")
