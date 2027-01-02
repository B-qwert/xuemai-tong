"""数据库结构分层检查测试（阶段六第二轮 · 决策一与决策二）。

覆盖：

决策一（列名修复的正确性）：
- `chunks.version_id` 在 ORM 模型、设计文档、实际表结构三方一致
- 正常结构 → 各层通过
- 缺失关键列 → 被检出（不得因修复而放宽）
- 旧结构（`document_version_id`）→ 被检出为缺列，而不是"通过"
- `REQUIRED_TABLES` 与 `CORE_TABLES` 同源，防止再次漂移

决策二（分层结构检查）：
- L1 服务存活
- L2 六张核心表
- L3 全部 18 张设计表
- L4 AI 依赖独立状态（**不**影响数据库结论）
- 层间不互相掩盖（L2 通过但 L3 失败必须能被发现）
- 检查是只读的（不建表、不改表、不写数据）
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from app.core import schema_check
from app.core.schema_check import (
    CORE_TABLES,
    LAYER_AI_DEPENDENCIES,
    LAYER_ALL_TABLES,
    LAYER_CORE_TABLES,
    LAYER_SERVICE_ALIVE,
    check_integrity,
    evaluate_ai_dependencies,
    evaluate_schema,
)
from app.models import EXPECTED_TABLES
from app.services import health_service
from sqlalchemy import create_engine, inspect, text

pytestmark = pytest.mark.unit


def _design_doc_path() -> Path:
    """定位数据库设计文档。"""
    return (
        Path(__file__).resolve().parent.parent.parent.parent
        / "docs"
        / "architecture"
        / "03-database-design.md"
    )


def _replace_table_with_minimal(engine: object, table: str) -> None:
    """把某表替换成只有 `id` 列的残缺表，用于模拟"缺列"。

    ★ 为什么不用 `ALTER TABLE ... DROP COLUMN`：
      SQLite 拒绝删除被 UNIQUE 约束或索引引用的列
      （`error in table X after drop column`）。
      重建成最小表既可靠，又更接近"迁移只跑了一半"的真实故障形态。

    Args:
        engine: 目标 Engine。
        table: 表名。
    """
    with engine.connect() as connection:  # type: ignore[attr-defined]
        connection.execute(text(f"ALTER TABLE {table} RENAME TO {table}_old"))
        connection.execute(text(f"CREATE TABLE {table} (id TEXT PRIMARY KEY)"))
        connection.execute(text(f"DROP TABLE {table}_old"))
        connection.commit()


class TestChunkColumnName:
    """★ 决策一：确认 `chunks.version_id` 是列名修复，不是设计变更。"""

    def test_orm_model_uses_version_id(self) -> None:
        """ORM 模型字段名为 `version_id`。"""
        from app.models import Chunk

        columns = {column.name for column in Chunk.__table__.columns}
        assert "version_id" in columns
        assert "document_version_id" not in columns

    def test_actual_table_uses_version_id(self, db_engine: object) -> None:
        """SQLite 实际表结构为 `version_id`。"""
        columns = {
            column["name"]
            for column in inspect(db_engine).get_columns("chunks")  # type: ignore[arg-type]
        }
        assert "version_id" in columns
        assert "document_version_id" not in columns

    def test_design_doc_uses_version_id(self) -> None:
        """设计文档 §3.5 的字段表使用 `version_id`。"""
        text_content = _design_doc_path().read_text(encoding="utf-8")
        # 截取 chunks 小节
        start = text_content.index("### 3.5 `chunks`")
        end = text_content.index("### 3.6", start)
        section = text_content[start:end]
        assert "`version_id`" in section
        assert "`document_version_id`" not in section

    def test_foreign_key_targets_document_versions(self) -> None:
        """`chunks.version_id` 外键指向 `document_versions.id`。"""
        from app.models import Chunk

        column = Chunk.__table__.columns["version_id"]
        targets = {fk.target_fullname for fk in column.foreign_keys}
        assert "document_versions.id" in targets

    def test_required_tables_single_source(self) -> None:
        """★ `REQUIRED_TABLES` 与 `CORE_TABLES` 是同一对象（防再次漂移）。"""
        assert health_service.REQUIRED_TABLES is CORE_TABLES

    def test_chunks_entry_matches_orm(self) -> None:
        """`CORE_TABLES["chunks"]` 的每个列都真实存在于 ORM。"""
        from app.models import Chunk

        orm_columns = {column.name for column in Chunk.__table__.columns}
        assert CORE_TABLES["chunks"] <= orm_columns


class TestLayerServiceAlive:
    """L1：服务存活。"""

    def test_ok_on_healthy_database(self, db_engine: object) -> None:
        """正常库 → L1 通过。"""
        report = evaluate_schema(db_engine)  # type: ignore[arg-type]
        layer = report.layer(LAYER_SERVICE_ALIVE)
        assert layer is not None
        assert layer.ok is True

    def test_reports_error_on_unreachable_path(self, tmp_path: Path) -> None:
        """★ 不可用路径 → L1 失败，且给出结构化结果（不抛异常）。"""
        bad = tmp_path / "a_directory"
        bad.mkdir()
        engine = create_engine(f"sqlite:///{bad}")
        try:
            report = evaluate_schema(engine)
        finally:
            engine.dispose()
        assert report.ok is False
        assert report.error is not None
        layer = report.layer(LAYER_SERVICE_ALIVE)
        assert layer is not None
        assert layer.ok is False

    def test_error_does_not_leak_path(self, tmp_path: Path) -> None:
        """★ 失败原因只记录异常类型，不含绝对路径。"""
        bad = tmp_path / "dir2"
        bad.mkdir()
        engine = create_engine(f"sqlite:///{bad}")
        try:
            report = evaluate_schema(engine)
        finally:
            engine.dispose()
        assert str(tmp_path) not in (report.error or "")
        layer = report.layer(LAYER_SERVICE_ALIVE)
        assert str(tmp_path) not in (layer.detail if layer else "")


class TestLayerCoreTables:
    """L2：六张核心表。"""

    def test_passes_on_full_schema(self, db_engine: object) -> None:
        """18 张表齐全 → L2 通过。"""
        layer = evaluate_schema(db_engine).layer(LAYER_CORE_TABLES)  # type: ignore[arg-type]
        assert layer is not None
        assert layer.ok is True
        assert layer.checked_tables == 6

    def test_detects_missing_core_table(self, db_engine: object) -> None:
        """★ 缺核心表 → L2 失败并列出表名。"""
        with db_engine.connect() as connection:  # type: ignore[attr-defined]
            connection.execute(text("DROP TABLE chunks"))
            connection.commit()
        layer = evaluate_schema(db_engine).layer(LAYER_CORE_TABLES)  # type: ignore[arg-type]
        assert layer is not None
        assert layer.ok is False
        assert "chunks" in layer.missing_tables

    def test_detects_missing_core_column(self, db_engine: object) -> None:
        """★ 核心表缺关键列 → L2 失败。"""
        _replace_table_with_minimal(db_engine, "semesters")
        layer = evaluate_schema(db_engine).layer(LAYER_CORE_TABLES)  # type: ignore[arg-type]
        assert layer is not None
        assert layer.ok is False
        assert any(table == "semesters" for table, _ in layer.missing_columns)


class TestLayerAllTables:
    """L3：全部 18 张设计表。"""

    def test_passes_on_full_schema(self, db_engine: object) -> None:
        """18 张表齐全 → L3 通过。"""
        layer = evaluate_schema(db_engine).layer(LAYER_ALL_TABLES)  # type: ignore[arg-type]
        assert layer is not None
        assert layer.ok is True
        assert layer.checked_tables == len(EXPECTED_TABLES)

    def test_checks_every_table(self, db_engine: object) -> None:
        """L3 的检查范围是全部 18 张设计表。"""
        layer = evaluate_schema(db_engine).layer(LAYER_ALL_TABLES)  # type: ignore[arg-type]
        assert layer is not None
        assert layer.checked_tables == len(EXPECTED_TABLES)

    @pytest.mark.parametrize(
        "table",
        ["concepts", "knowledge_relations", "chat_sessions", "agent_runs", "document_diffs"],
    )
    def test_detects_missing_non_core_table(self, db_engine: object, table: str) -> None:
        """★ 关键：缺**非核心**表时 L3 必须失败（L2 仍会通过）。"""
        with db_engine.connect() as connection:  # type: ignore[attr-defined]
            connection.execute(text(f"DROP TABLE {table}"))
            connection.commit()

        report = evaluate_schema(db_engine)  # type: ignore[arg-type]
        l2 = report.layer(LAYER_CORE_TABLES)
        l3 = report.layer(LAYER_ALL_TABLES)
        assert l2 is not None and l3 is not None
        # 非核心表缺失不影响 L2（保持阶段五兼容语义）
        assert l2.ok is True
        # 但 L3 必须发现
        assert l3.ok is False
        assert table in l3.missing_tables
        # 总体判定必须为不完整
        assert report.ok is False

    def test_reports_extra_tables(self, db_engine: object) -> None:
        """★ 额外表（如预算控制表）被单独报告，不算失败。"""
        with db_engine.connect() as connection:  # type: ignore[attr-defined]
            connection.execute(text("CREATE TABLE budget_state (id TEXT PRIMARY KEY)"))
            connection.commit()
        layer = evaluate_schema(db_engine).layer(LAYER_ALL_TABLES)  # type: ignore[arg-type]
        assert layer is not None
        assert layer.ok is True, "额外表不应导致结构检查失败"
        assert "budget_state" in layer.extra_tables

    def test_detects_missing_column_in_non_core_table(self, db_engine: object) -> None:
        """★ L3 校验**全部**列（不只是关键列）。"""
        _replace_table_with_minimal(db_engine, "concepts")
        layer = evaluate_schema(db_engine).layer(LAYER_ALL_TABLES)  # type: ignore[arg-type]
        assert layer is not None
        assert layer.ok is False
        assert any(table == "concepts" for table, _ in layer.missing_columns)


class TestLayerAiDependencies:
    """L4：AI 依赖独立状态。"""

    def test_not_ready_when_all_missing(self) -> None:
        """全未就绪 → L4 失败。"""
        layer = evaluate_ai_dependencies(
            vector_ready=False, embedding_ready=False, llm_configured=False
        )
        assert layer.ok is False
        assert "vector_store" in layer.detail
        assert "llm" in layer.detail

    def test_ready_when_all_ready(self) -> None:
        """全部就绪 → L4 通过。"""
        layer = evaluate_ai_dependencies(
            vector_ready=True, embedding_ready=True, llm_configured=True
        )
        assert layer.ok is True

    def test_does_not_affect_database_conclusion(self, db_engine: object) -> None:
        """★ 关键：AI 未就绪**不得**让数据库结构判定为失败。"""
        report = evaluate_schema(db_engine)  # type: ignore[arg-type]
        assert report.ok is True

        ai_layer = evaluate_ai_dependencies(
            vector_ready=False, embedding_ready=False, llm_configured=False
        )
        assert ai_layer.ok is False
        # 数据库结论不受影响
        assert report.ok is True

    def test_ai_layer_excluded_from_ok(self, db_engine: object) -> None:
        """`SchemaHealth.ok` 只看数据库层。"""
        report = evaluate_schema(db_engine)  # type: ignore[arg-type]
        names = [layer.name for layer in report.layers]
        assert LAYER_AI_DEPENDENCIES not in names, "evaluate_schema 不应混入 AI 层"

    def test_none_means_not_probed(self) -> None:
        """None（未探测）视为未就绪，不乐观假设。"""
        layer = evaluate_ai_dependencies()
        assert layer.ok is False


class TestLayeredNotMasking:
    """层间不得互相掩盖。"""

    def test_all_layers_present_on_healthy_db(self, db_engine: object) -> None:
        """正常库返回 L1~L3 三层。"""
        report = evaluate_schema(db_engine)  # type: ignore[arg-type]
        names = [layer.name for layer in report.layers]
        assert names == [LAYER_SERVICE_ALIVE, LAYER_CORE_TABLES, LAYER_ALL_TABLES]

    def test_empty_database_fails_l2_and_l3(self, tmp_path: Path) -> None:
        """★ 空库 → L1 通过、L2 与 L3 都失败（不因 L1 通过就报告健康）。"""
        engine = create_engine(f"sqlite:///{tmp_path / 'empty.db'}")
        try:
            report = evaluate_schema(engine)
        finally:
            engine.dispose()

        l1 = report.layer(LAYER_SERVICE_ALIVE)
        l2 = report.layer(LAYER_CORE_TABLES)
        l3 = report.layer(LAYER_ALL_TABLES)
        assert l1 is not None and l1.ok is True
        assert l2 is not None and l2.ok is False
        assert l3 is not None and l3.ok is False
        assert report.ok is False

    def test_report_serializable(self, db_engine: object) -> None:
        """报告可序列化（供日志与后续 API 暴露）。"""
        payload = evaluate_schema(db_engine).as_dict()  # type: ignore[arg-type]
        assert payload["ok"] is True
        assert len(payload["layers"]) == 3
        assert all("name" in layer for layer in payload["layers"])


class TestReadOnly:
    """检查必须是只读的。"""

    def test_does_not_create_tables(self, tmp_path: Path) -> None:
        """★ 空库检查后仍然没有表。"""
        engine = create_engine(f"sqlite:///{tmp_path / 'ro.db'}")
        try:
            evaluate_schema(engine)
            assert inspect(engine).get_table_names() == []
        finally:
            engine.dispose()

    def test_does_not_modify_data(self, db_engine: object) -> None:
        """★ 检查前后行数不变。"""
        from app.core.schema_init import table_row_counts

        before = table_row_counts(db_engine)  # type: ignore[arg-type]
        evaluate_schema(db_engine)  # type: ignore[arg-type]
        evaluate_schema(db_engine)  # type: ignore[arg-type]
        after = table_row_counts(db_engine)  # type: ignore[arg-type]
        assert before == after


class TestIntegrity:
    """孤立记录与跨用户错误关联检测。"""

    def test_clean_database_passes(self, db_engine: object) -> None:
        """空库无孤立记录。"""
        report = check_integrity(db_engine)  # type: ignore[arg-type]
        assert report.checked is True
        assert report.ok is True

    def test_detects_orphan_course(self, db_engine: object) -> None:
        """★ 外键关闭时写入的孤立课程被检出。"""
        from app.core import constants as C

        with db_engine.connect() as connection:  # type: ignore[attr-defined]
            connection.execute(text("PRAGMA foreign_keys=OFF"))
            connection.execute(
                text(
                    "INSERT INTO courses (id, user_id, semester_id, name, created_at, updated_at) "
                    "VALUES ('crs_orphan', :uid, 'no_such_semester', '孤立课程', "
                    "'2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
                ),
                {"uid": C.DEFAULT_USER_ID},
            )
            connection.commit()

        report = check_integrity(db_engine)  # type: ignore[arg-type]
        assert report.orphan_courses == 1
        assert report.ok is False

    def test_detects_dangling_current_version(self, db_engine: object) -> None:
        """★ `current_version_id` 指向不存在的版本被检出。"""
        from app.core import constants as C

        with db_engine.connect() as connection:  # type: ignore[attr-defined]
            connection.execute(text("PRAGMA foreign_keys=OFF"))
            connection.execute(
                text(
                    "INSERT INTO semesters (id, user_id, name, academic_year, term_no, "
                    "created_at, updated_at) VALUES ('sem_x', :uid, '学期X', '2024-2025', 1, "
                    "'2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
                ),
                {"uid": C.DEFAULT_USER_ID},
            )
            connection.execute(
                text(
                    "INSERT INTO courses (id, user_id, semester_id, name, created_at, updated_at) "
                    "VALUES ('crs_x', :uid, 'sem_x', '课程X', '2026-01-01T00:00:00Z', "
                    "'2026-01-01T00:00:00Z')"
                ),
                {"uid": C.DEFAULT_USER_ID},
            )
            connection.execute(
                text(
                    "INSERT INTO documents (id, user_id, course_id, title, current_version_id, "
                    "created_at, updated_at) VALUES ('doc_x', :uid, 'crs_x', '文档X', "
                    "'no_such_version', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
                ),
                {"uid": C.DEFAULT_USER_ID},
            )
            connection.commit()

        report = check_integrity(db_engine)  # type: ignore[arg-type]
        assert report.dangling_current_version == 1
        assert report.ok is False

    def test_detects_cross_user_link(self, db_engine: object) -> None:
        """★ 子表 `user_id` 与父表不一致（跨用户错误关联）被检出。"""
        from app.core import constants as C

        other_user = "11111111-1111-4111-8111-111111111111"
        with db_engine.connect() as connection:  # type: ignore[attr-defined]
            connection.execute(text("PRAGMA foreign_keys=OFF"))
            connection.execute(
                text(
                    "INSERT INTO users (id, username, display_name, is_active, created_at, "
                    "updated_at) VALUES (:oid, 'other', '他人', 1, '2026-01-01T00:00:00Z', "
                    "'2026-01-01T00:00:00Z')"
                ),
                {"oid": other_user},
            )
            connection.execute(
                text(
                    "INSERT INTO semesters (id, user_id, name, academic_year, term_no, "
                    "created_at, updated_at) VALUES ('sem_c', :uid, '学期C', '2024-2025', 1, "
                    "'2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
                ),
                {"uid": C.DEFAULT_USER_ID},
            )
            # 课程 user_id 与学期 user_id 不一致
            connection.execute(
                text(
                    "INSERT INTO courses (id, user_id, semester_id, name, created_at, updated_at) "
                    "VALUES ('crs_c', :oid, 'sem_c', '越权课程', '2026-01-01T00:00:00Z', "
                    "'2026-01-01T00:00:00Z')"
                ),
                {"oid": other_user},
            )
            connection.commit()

        report = check_integrity(db_engine)  # type: ignore[arg-type]
        assert report.cross_user_links >= 1
        assert report.ok is False

    def test_unchecked_on_broken_database(self, tmp_path: Path) -> None:
        """★ 表不存在时 `checked=False`，不谎报"无孤立记录"。"""
        engine = create_engine(f"sqlite:///{tmp_path / 'nodb.db'}")
        try:
            report = check_integrity(engine)
        finally:
            engine.dispose()
        assert report.checked is False
        assert report.ok is False, "未检查不能当作通过"

    def test_serializable(self, db_engine: object) -> None:
        """报告可序列化。"""
        payload = check_integrity(db_engine).as_dict()  # type: ignore[arg-type]
        assert payload["ok"] is True
        assert "orphan_chunks" in payload


class TestModuleSurface:
    """模块公开面（防止无意中扩大 API）。"""

    def test_all_exports_defined(self) -> None:
        """`__all__` 中每个名字都真实存在。"""
        for name in schema_check.__all__:
            assert hasattr(schema_check, name), f"缺少导出: {name}"

    def test_core_tables_is_subset_of_expected(self) -> None:
        """核心表必须是 18 张设计表的子集。"""
        assert set(CORE_TABLES) <= set(EXPECTED_TABLES)

    def test_no_alembic_import(self) -> None:
        """★ 不得引入 Alembic。"""
        source = Path(schema_check.__file__).read_text(encoding="utf-8")
        assert not re.search(r"^\s*(from|import)\s+alembic", source, re.MULTILINE)
