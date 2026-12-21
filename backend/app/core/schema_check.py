"""数据库结构分层检查（诊断用，**不改变** `/health` 的公开响应结构）。

设计依据：队长阶段六第二轮决策二。

★ 为什么单独成模块而不直接改 `/health`：
   决策二明确要求"保持原有公共 API 契约兼容"，且"如果需要新增公开响应字段
   或改变原有字段语义，先输出变更方案，等待批准"。
   因此本模块提供**完整的分层检查能力**，但 `/health` 的响应字段与语义
   保持与阶段五完全一致；是否把本模块结果暴露到 API，由队长批准后决定。

★ 四层检查（由浅入深，互不掩盖）：

| 层 | 名称 | 判定内容 | 失败含义 |
| --- | --- | --- | --- |
| L1 | `service_alive` | 能否建立连接并执行 `SELECT 1` | 数据库不可用（路径错误/文件损坏/无权限） |
| L2 | `core_tables` | 6 张核心表及其关键列 | 业务主干不可用（阶段五 H-01 的既有基准） |
| L3 | `all_tables` | 全部 18 张设计表及其**全部**列 | 局部迁移未跑完 / 模型注册不完整 |
| L4 | `ai_dependencies` | 向量库、Embedding、LLM 的独立状态 | **与数据库判定完全解耦**，不参与 L1~L3 结论 |

★ 为什么 L2 与 L3 都要保留：
   L2 是阶段五既有基准（6 张核心表），改动它会改变 `initialized` 语义。
   L3 才是"18 张表是否齐全"的完整答案。
   两者同时报告，既能保持兼容，又能暴露 L2 通过但 L3 失败的中间状态
   （例如只跑了部分迁移）——这正是最容易被误判为"健康"的场景。

★ 本模块**只读**：不建表、不改表、不插入数据。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import Engine, inspect, text

from app.core.logging import get_logger
from app.models import EXPECTED_TABLES, Base

logger = get_logger(__name__)

#: 层名常量（供测试与日志引用，避免字符串漂移）
LAYER_SERVICE_ALIVE = "service_alive"
LAYER_CORE_TABLES = "core_tables"
LAYER_ALL_TABLES = "all_tables"
LAYER_AI_DEPENDENCIES = "ai_dependencies"

#: 阶段五既有基准：6 张核心表及其关键列（与 `health_service.REQUIRED_TABLES` 同源）
CORE_TABLES: dict[str, set[str]] = {
    "users": {"id", "created_at"},
    "semesters": {"id", "user_id", "name"},
    "courses": {"id", "user_id", "semester_id", "name"},
    "documents": {"id", "user_id", "course_id", "title"},
    "document_versions": {"id", "document_id", "status"},
    # ★ 列名是 `version_id`（03 §3.5 / models/chunk.py / 实际表结构三方一致）
    "chunks": {"id", "version_id", "content"},
}


@dataclass(frozen=True)
class LayerResult:
    """单层检查结果。

    Attributes:
        name: 层名（见 `LAYER_*` 常量）。
        ok: 该层是否通过。
        detail: 面向人的简短说明（不含路径等敏感信息）。
        missing_tables: 该层判定缺失的表。
        missing_columns: 该层判定缺失的列（表名 → 列列表）。
        extra_tables: 存在但不属于 18 张设计表的表（如预算控制表）。
        checked_tables: 该层实际检查的表数量。
    """

    name: str
    ok: bool
    detail: str = ""
    missing_tables: tuple[str, ...] = ()
    missing_columns: tuple[tuple[str, tuple[str, ...]], ...] = ()
    extra_tables: tuple[str, ...] = ()
    checked_tables: int = 0

    def as_dict(self) -> dict[str, Any]:
        """转为可序列化字典（供日志与测试断言）。"""
        return {
            "name": self.name,
            "ok": self.ok,
            "detail": self.detail,
            "missing_tables": list(self.missing_tables),
            "missing_columns": {table: list(cols) for table, cols in self.missing_columns},
            "extra_tables": list(self.extra_tables),
            "checked_tables": self.checked_tables,
        }


@dataclass(frozen=True)
class SchemaHealth:
    """分层检查总报告。

    Attributes:
        layers: 各层结果（按 L1 → L4 顺序）。
        error: 连接级失败原因（L1 失败时非空，且不含敏感路径）。
    """

    layers: tuple[LayerResult, ...] = ()
    error: str | None = None

    @property
    def ok(self) -> bool:
        """数据库结构是否完整（**只**看 L1~L3，不看 AI 依赖）。"""
        return all(layer.ok for layer in self._database_layers)

    @property
    def _database_layers(self) -> tuple[LayerResult, ...]:
        """仅数据库层（排除 L4 AI 依赖）。"""
        return tuple(layer for layer in self.layers if layer.name != LAYER_AI_DEPENDENCIES)

    def layer(self, name: str) -> LayerResult | None:
        """按层名取结果。"""
        for layer in self.layers:
            if layer.name == name:
                return layer
        return None

    def as_dict(self) -> dict[str, Any]:
        """转为可序列化字典。"""
        return {
            "ok": self.ok,
            "error": self.error,
            "layers": [layer.as_dict() for layer in self.layers],
        }


def _expected_columns(table_name: str) -> set[str]:
    """从 ORM 元数据取某表的**全部**列名（L3 基准）。"""
    model_table = Base.metadata.tables.get(table_name)
    if model_table is None:  # pragma: no cover - 注册表与元数据不一致
        return set()
    return {column.name for column in model_table.columns}


def _check_layer(
    name: str,
    expected: dict[str, set[str]],
    *,
    inspector: Any,
    actual_tables: set[str],
    include_extra: bool = False,
) -> LayerResult:
    """通用层检查：逐表核对存在性与列齐全性。

    Args:
        name: 层名。
        expected: 表名 → 必须存在的列。
        inspector: SQLAlchemy Inspector。
        actual_tables: 实际表名集合。
        include_extra: 是否报告 18 张设计表之外的额外表。

    Returns:
        LayerResult。
    """
    missing_tables: list[str] = []
    missing_columns: list[tuple[str, tuple[str, ...]]] = []

    for table_name in sorted(expected):
        if table_name not in actual_tables:
            missing_tables.append(table_name)
            continue
        actual_columns = {column["name"] for column in inspector.get_columns(table_name)}
        lacking = sorted(expected[table_name] - actual_columns)
        if lacking:
            missing_columns.append((table_name, tuple(lacking)))

    extra = sorted(actual_tables - EXPECTED_TABLES) if include_extra else []
    ok = not missing_tables and not missing_columns

    if ok:
        detail = f"{len(expected)} 张表及关键列齐全"
    else:
        parts: list[str] = []
        if missing_tables:
            parts.append(f"缺表 {len(missing_tables)} 张")
        if missing_columns:
            parts.append(f"缺列 {len(missing_columns)} 张表")
        detail = "，".join(parts)

    return LayerResult(
        name=name,
        ok=ok,
        detail=detail,
        missing_tables=tuple(missing_tables),
        missing_columns=tuple(missing_columns),
        extra_tables=tuple(extra),
        checked_tables=len(expected),
    )


def evaluate_schema(engine: Engine) -> SchemaHealth:
    """执行 L1~L3 三层数据库结构检查（**只读**）。

    Args:
        engine: 目标 Engine。

    Returns:
        SchemaHealth。L1 失败时 `error` 非空，且只返回 L1 一层。

    ★ 不执行任何 DDL/DML；连接失败时返回结构化结果而不是抛异常，
      以便健康检查在数据库损坏时仍能给出可诊断的响应。
    """
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
            inspector = inspect(connection)
            actual_tables = set(inspector.get_table_names())

            l1 = LayerResult(
                name=LAYER_SERVICE_ALIVE,
                ok=True,
                detail="连接可用",
                checked_tables=len(actual_tables),
            )
            l2 = _check_layer(
                LAYER_CORE_TABLES,
                CORE_TABLES,
                inspector=inspector,
                actual_tables=actual_tables,
            )
            all_expected = {table: _expected_columns(table) for table in EXPECTED_TABLES}
            l3 = _check_layer(
                LAYER_ALL_TABLES,
                all_expected,
                inspector=inspector,
                actual_tables=actual_tables,
                include_extra=True,
            )
            return SchemaHealth(layers=(l1, l2, l3))
    except Exception as exc:
        # ★ 只记录异常类型，不记录可能含绝对路径的完整消息
        logger.warning("数据库结构检查失败: %s", type(exc).__name__)
        return SchemaHealth(
            layers=(
                LayerResult(
                    name=LAYER_SERVICE_ALIVE,
                    ok=False,
                    detail=f"连接失败（{type(exc).__name__}）",
                ),
            ),
            error=type(exc).__name__,
        )


def evaluate_ai_dependencies(
    *,
    vector_ready: bool | None = None,
    embedding_ready: bool | None = None,
    llm_configured: bool | None = None,
) -> LayerResult:
    """构造 L4「AI 依赖独立状态」层。

    ★ 关键设计：本层结果**不参与** `SchemaHealth.ok` 判定。
      AI 未配置（无 Key、无 Ollama、无向量库）**不**意味着数据库有问题。
      阶段五曾把"AI 未就绪"与"数据库未初始化"混在整体状态里，
      容易让人误判为数据层故障。

    Args:
        vector_ready: 向量库是否就绪（None 表示未探测）。
        embedding_ready: Embedding 是否就绪（None 表示未探测）。
        llm_configured: LLM 是否已配置（None 表示未探测）。

    Returns:
        LayerResult（`ok` 表示"AI 依赖是否全部就绪"，与数据库无关）。
    """
    flags = {
        "vector_store": vector_ready,
        "embedding": embedding_ready,
        "llm": llm_configured,
    }
    not_ready = [name for name, value in flags.items() if value is not True]
    ok = not not_ready
    detail = "AI 依赖全部就绪" if ok else f"AI 依赖未就绪: {', '.join(not_ready)}"
    return LayerResult(
        name=LAYER_AI_DEPENDENCIES,
        ok=ok,
        detail=detail,
        checked_tables=0,
    )


@dataclass
class IntegrityReport:
    """数据完整性检查结果（孤立记录检测）。

    Attributes:
        orphan_courses: 学期不存在的课程数。
        orphan_documents: 课程不存在的资料数。
        orphan_versions: 资料不存在的版本数。
        orphan_chunks: 版本不存在的文本块数。
        orphan_tasks: 版本不存在的任务数。
        dangling_current_version: `current_version_id` 指向不存在版本的资料数。
        cross_user_links: 父子表 `user_id` 不一致的记录数（跨用户错误关联）。
    """

    orphan_courses: int = 0
    orphan_documents: int = 0
    orphan_versions: int = 0
    orphan_chunks: int = 0
    orphan_tasks: int = 0
    dangling_current_version: int = 0
    cross_user_links: int = 0
    checked: bool = True

    @property
    def ok(self) -> bool:
        """是否**已检查且**无孤立记录与跨用户错误关联。

        ★ 关键：`checked=False`（检查未能执行）时**必须**返回 False。
          否则"检查失败"会被当成"没有孤立记录"，这是最危险的一类假阴性——
          数据库损坏或表缺失时反而报告健康。
        """
        if not self.checked:
            return False
        return (
            self.orphan_courses == 0
            and self.orphan_documents == 0
            and self.orphan_versions == 0
            and self.orphan_chunks == 0
            and self.orphan_tasks == 0
            and self.dangling_current_version == 0
            and self.cross_user_links == 0
        )

    def as_dict(self) -> dict[str, Any]:
        """转为可序列化字典。"""
        return {
            "ok": self.ok,
            "orphan_courses": self.orphan_courses,
            "orphan_documents": self.orphan_documents,
            "orphan_versions": self.orphan_versions,
            "orphan_chunks": self.orphan_chunks,
            "orphan_tasks": self.orphan_tasks,
            "dangling_current_version": self.dangling_current_version,
            "cross_user_links": self.cross_user_links,
            "checked": self.checked,
        }


#: 孤立记录检测 SQL（表名 → (统计项, SQL)）。
#: ★ 全部使用 `NOT EXISTS` 而不是 `NOT IN`：后者在子查询含 NULL 时会返回空集，
#:   导致"看起来没有孤立记录"的假阴性。
_ORPHAN_QUERIES: tuple[tuple[str, str], ...] = (
    (
        "orphan_courses",
        """
        SELECT COUNT(*) FROM courses c
        WHERE NOT EXISTS (SELECT 1 FROM semesters s WHERE s.id = c.semester_id)
        """,
    ),
    (
        "orphan_documents",
        """
        SELECT COUNT(*) FROM documents d
        WHERE NOT EXISTS (SELECT 1 FROM courses c WHERE c.id = d.course_id)
        """,
    ),
    (
        "orphan_versions",
        """
        SELECT COUNT(*) FROM document_versions v
        WHERE NOT EXISTS (SELECT 1 FROM documents d WHERE d.id = v.document_id)
        """,
    ),
    (
        "orphan_chunks",
        """
        SELECT COUNT(*) FROM chunks ch
        WHERE NOT EXISTS (
            SELECT 1 FROM document_versions v WHERE v.id = ch.version_id
        )
        """,
    ),
    (
        "orphan_tasks",
        """
        SELECT COUNT(*) FROM processing_tasks t
        WHERE NOT EXISTS (
            SELECT 1 FROM document_versions v WHERE v.id = t.version_id
        )
        """,
    ),
    (
        "dangling_current_version",
        """
        SELECT COUNT(*) FROM documents d
        WHERE d.current_version_id IS NOT NULL
          AND NOT EXISTS (
              SELECT 1 FROM document_versions v WHERE v.id = d.current_version_id
          )
        """,
    ),
)


#: 跨用户错误关联检测（父表与子表的 `user_id` 必须一致）。
_CROSS_USER_QUERIES: tuple[str, ...] = (
    """
    SELECT COUNT(*) FROM courses c
    JOIN semesters s ON s.id = c.semester_id
    WHERE c.user_id <> s.user_id
    """,
    """
    SELECT COUNT(*) FROM documents d
    JOIN courses c ON c.id = d.course_id
    WHERE d.user_id <> c.user_id
    """,
    """
    SELECT COUNT(*) FROM chunks ch
    JOIN document_versions v ON v.id = ch.version_id
    JOIN documents d ON d.id = v.document_id
    WHERE ch.user_id <> d.user_id
    """,
    """
    SELECT COUNT(*) FROM processing_tasks t
    JOIN document_versions v ON v.id = t.version_id
    JOIN documents d ON d.id = v.document_id
    WHERE t.user_id <> d.user_id
    """,
)


def check_integrity(engine: Engine) -> IntegrityReport:
    """检测孤立记录与跨用户错误关联（**只读**）。

    ★ 这是数据库层的"语义"检查，不是"结构"检查：
      表都在、列都全，但数据可能已经因为绕过外键（如 `PRAGMA foreign_keys=OFF`
      的旧库、人工改库、或未来的批量导入）而失去引用完整性。

    Args:
        engine: 目标 Engine。

    Returns:
        IntegrityReport。查询失败时 `checked=False` 且各计数保持 0
        （不谎报"无孤立记录"）。
    """
    counts: dict[str, int] = {}
    try:
        with engine.connect() as connection:
            for key, sql in _ORPHAN_QUERIES:
                counts[key] = int(connection.execute(text(sql)).scalar() or 0)
            cross = 0
            for sql in _CROSS_USER_QUERIES:
                cross += int(connection.execute(text(sql)).scalar() or 0)
            counts["cross_user_links"] = cross
    except Exception as exc:
        logger.warning("完整性检查失败: %s", type(exc).__name__)
        return IntegrityReport(checked=False)

    return IntegrityReport(**counts, checked=True)


__all__ = [
    "CORE_TABLES",
    "LAYER_AI_DEPENDENCIES",
    "LAYER_ALL_TABLES",
    "LAYER_CORE_TABLES",
    "LAYER_SERVICE_ALIVE",
    "IntegrityReport",
    "LayerResult",
    "SchemaHealth",
    "check_integrity",
    "evaluate_ai_dependencies",
    "evaluate_schema",
]
